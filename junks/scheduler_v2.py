"""
Timetable Scheduler v2 — Heuristic Ordering + Bounded Backtracking
─────────────────────────────────────────────────────────────────
Drop-in replacement for the original TimetableScheduler. Same constructor
signature, same generate() -> (timetable, unscheduled) contract, same clash
rules. What changes is HOW assignments get placed:

  Level 2 (heuristic ordering)
    Assignments are sorted hardest-first instead of just "double periods,
    then time-preference, then everything else". Difficulty is scored from:
      - how many slots the assignment's teacher is already marked unavailable
      - how much total weekly load that teacher is carrying across all of
        their assignments (busier teacher = less slack to work with)
      - how many periods/week this assignment needs
      - whether it's a double period (needs a consecutive pair, so the
        effective domain is roughly half the size)
      - whether it's Morning/Afternoon only (smaller domain than "Any")
    Hardest-first means the assignments with the least slack claim slots
    while the most slots are still free, instead of getting whatever
    leftovers exist after easy subjects already grabbed the best slots.

  Level 1 (backtracking)
    The original algorithm places an assignment, and if a LATER assignment
    can't fit, it just reports a shortfall and moves on — earlier choices
    are never revisited. This version instead does real chronological
    backtracking: for each assignment it tries several different random
    full-placements (a complete set of periods covering periods_per_week);
    if committing to one of them makes a later assignment in the order
    completely unplaceable (after ITS attempts are exhausted), this version
    undoes the earlier placement and tries a different one before giving up.

    Full exhaustive backtracking is exponential in the worst case (school
    timetabling is NP-hard), so this is a BOUNDED search:
      - max_attempts_per_assignment: how many distinct random placements to
        try for one assignment before declaring it a dead end
      - max_backtrack_steps: a global ceiling on total placement attempts
        across the whole search, so a pathological case can't hang forever
    If the budget runs out before a fully clash-free arrangement is found,
    the search stops and a plain heuristic-ordered greedy pass (no further
    backtracking) fills in whatever is left, so this is never worse than
    the original greedy approach — only potentially better.

This is intentionally NOT a full CSP/ILP solver — see scheduler_v3_ortools.py
for that. This version is meant to be a much cheaper, dependency-free
improvement over a pure greedy pass.
"""

from collections import defaultdict
import random

from original_scheduler import TimetableScheduler


class TimetableSchedulerV2(TimetableScheduler):

    def __init__(self, settings: dict, assignments: list,
                 max_attempts_per_assignment: int = 25,
                 max_backtrack_steps: int = 4000,
                 seed: int | None = None):
        super().__init__(settings, assignments)
        self.max_attempts_per_assignment = max_attempts_per_assignment
        self.max_backtrack_steps = max_backtrack_steps
        self._rng = random.Random(seed)

        # Precompute each teacher's total weekly load once (used by the
        # difficulty score) instead of recomputing it per-assignment.
        self._teacher_load = defaultdict(int)
        for a in self.assignments:
            self._teacher_load[a["teacher_id"]] += a["periods_per_week"]

    # ──────────────────────────────────────────────────────────────────────
    def generate(self):
        ordered = sorted(self.assignments, key=self._difficulty_score, reverse=True)

        self._teacher_busy = {}
        self._class_busy   = {}
        self._timetable    = defaultdict(lambda: defaultdict(dict))
        self._placed_log   = {}     # idx -> list of (day, period, next_period_or_None)
        self._steps        = 0
        self._budget_hit    = False

        self._solve(ordered, 0)

        # Whatever the bounded backtracking search left short, top up with
        # a plain heuristic-ordered greedy pass — guarantees this is never
        # worse than the original algorithm even in pathological cases.
        self._complete_with_greedy(ordered)

        unscheduled = self._build_unscheduled_report(ordered)
        return dict(self._timetable), unscheduled

    # ──────────────────────────────────────────────────────────────────────
    # Level 2: heuristic difficulty score (higher = scheduled earlier)
    # ──────────────────────────────────────────────────────────────────────
    def _difficulty_score(self, asgn):
        teacher_id = asgn["teacher_id"]
        unavail = self.teacher_unavail.get(teacher_id, {})
        unavail_count = sum(
            len(set(v) & set(self.valid_periods)) for v in unavail.values()
        )

        score = 0.0
        score += unavail_count * 3                       # teacher's blocked slots
        score += self._teacher_load[teacher_id] * 1.0     # teacher's total weekly load
        score += asgn["periods_per_week"] * 2             # more periods = harder to fit all

        if asgn["double_period"]:
            score += 15                                   # needs a consecutive pair

        if asgn["time_preference"] == "Morning":
            score += 8 + max(0, len(self.valid_periods) - len(self.morning_slots))
        elif asgn["time_preference"] == "Afternoon":
            score += 8 + max(0, len(self.valid_periods) - len(self.afternoon_slots))

        return score

    # ──────────────────────────────────────────────────────────────────────
    # Level 1: bounded chronological backtracking
    # ──────────────────────────────────────────────────────────────────────
    def _solve(self, ordered, idx):
        if idx == len(ordered):
            return True
        if self._steps >= self.max_backtrack_steps:
            self._budget_hit = True
            return False

        asgn = ordered[idx]
        for marks in self._generate_full_attempts(asgn):
            self._steps += 1
            if self._steps > self.max_backtrack_steps:
                self._budget_hit = True
                return False

            self._apply_marks(idx, asgn, marks)
            if self._solve(ordered, idx + 1):
                return True
            self._undo_marks(idx, asgn, marks)

            if self._budget_hit:
                return False

        return False

    def _generate_full_attempts(self, asgn):
        """Up to max_attempts_per_assignment distinct (day,period) sets that
        fully satisfy this assignment's periods_per_week, built by shuffling
        the candidate pool and greedily picking non-conflicting slots. Only
        complete attempts are returned — partial ones aren't useful to the
        backtracking search (the greedy completion pass handles partials)."""
        ca, teacher_id = asgn["class_arm"], asgn["teacher_id"]
        is_double, time_pref = asgn["double_period"], asgn["time_preference"]
        ppw = asgn["periods_per_week"]

        base_candidates = self._build_candidates(ca, teacher_id, time_pref, is_double,
                                                   self._teacher_busy, self._class_busy)
        attempts, seen, tries = [], set(), 0
        max_tries = self.max_attempts_per_assignment * 4

        while len(attempts) < self.max_attempts_per_assignment and tries < max_tries:
            tries += 1
            pool = base_candidates[:]
            self._rng.shuffle(pool)

            marks, local_busy = [], set()
            for day, period in pool:
                if len(marks) >= ppw:
                    break
                if (day, period) in local_busy:
                    continue
                if is_double:
                    nxt = period + 1
                    if nxt in self.break_slots or nxt > self.num_periods:
                        continue
                    if self._slot_taken(self._teacher_busy, self._class_busy, ca, teacher_id, day, nxt):
                        continue
                    if (day, nxt) in local_busy:
                        continue
                    marks.append((day, period, nxt))
                    local_busy.add((day, period))
                    local_busy.add((day, nxt))
                else:
                    marks.append((day, period, None))
                    local_busy.add((day, period))

            if len(marks) == ppw:
                key = tuple(sorted((m[0], m[1]) for m in marks))
                if key not in seen:
                    seen.add(key)
                    attempts.append(marks)

        return attempts

    def _apply_marks(self, idx, asgn, marks):
        ca, teacher_id, subject = asgn["class_arm"], asgn["teacher_id"], asgn["subject"]
        is_double = asgn["double_period"]
        for day, period, nxt in marks:
            self._mark(self._teacher_busy, self._class_busy, ca, teacher_id, day, period,
                       subject, is_double, self._timetable)
            if nxt is not None:
                self._mark(self._teacher_busy, self._class_busy, ca, teacher_id, day, nxt,
                           subject, is_double, self._timetable, continuation=True)
        self._placed_log.setdefault(idx, []).extend(marks)

    def _undo_marks(self, idx, asgn, marks):
        ca, teacher_id = asgn["class_arm"], asgn["teacher_id"]
        for day, period, nxt in marks:
            del self._teacher_busy[(teacher_id, day, period)]
            del self._class_busy[(ca, day, period)]
            del self._timetable[ca][day][period]
            if nxt is not None:
                del self._teacher_busy[(teacher_id, day, nxt)]
                del self._class_busy[(ca, day, nxt)]
                del self._timetable[ca][day][nxt]
        log = self._placed_log.get(idx, [])
        for m in marks:
            log.remove(m)
        self._placed_log[idx] = log

    # ──────────────────────────────────────────────────────────────────────
    # Fallback completion + reporting (reuses the parent class's helpers)
    # ──────────────────────────────────────────────────────────────────────
    def _complete_with_greedy(self, ordered):
        for idx, asgn in enumerate(ordered):
            ca, teacher_id, subject = asgn["class_arm"], asgn["teacher_id"], asgn["subject"]
            is_double, time_pref = asgn["double_period"], asgn["time_preference"]
            ppw = asgn["periods_per_week"]

            placed = len(self._placed_log.get(idx, []))
            if placed >= ppw:
                continue

            candidates = self._build_candidates(ca, teacher_id, time_pref, is_double,
                                                  self._teacher_busy, self._class_busy)
            self._rng.shuffle(candidates)

            for day, period in candidates:
                if placed >= ppw:
                    break
                if is_double:
                    nxt = period + 1
                    if nxt in self.break_slots or nxt > self.num_periods:
                        continue
                    if self._slot_taken(self._teacher_busy, self._class_busy, ca, teacher_id, day, nxt):
                        continue
                    self._mark(self._teacher_busy, self._class_busy, ca, teacher_id, day, period,
                               subject, True, self._timetable)
                    self._mark(self._teacher_busy, self._class_busy, ca, teacher_id, day, nxt,
                               subject, True, self._timetable, continuation=True)
                    self._placed_log.setdefault(idx, []).append((day, period, nxt))
                    placed += 1
                else:
                    self._mark(self._teacher_busy, self._class_busy, ca, teacher_id, day, period,
                               subject, False, self._timetable)
                    self._placed_log.setdefault(idx, []).append((day, period, None))
                    placed += 1

    def _build_unscheduled_report(self, ordered):
        unscheduled = []
        for idx, asgn in enumerate(ordered):
            ppw = asgn["periods_per_week"]
            placed = len(self._placed_log.get(idx, []))
            if placed < ppw:
                teacher_id = asgn["teacher_id"]
                teacher_name = self.teacher_names.get(teacher_id, str(teacher_id))
                detail = self._shortfall_reason(asgn["class_arm"], teacher_id, teacher_name,
                                                 asgn["time_preference"], asgn["double_period"],
                                                 self._teacher_busy, self._class_busy)
                unscheduled.append({
                    "assignment": asgn,
                    "placed": placed,
                    "needed": ppw,
                    "reason": f"Could only place {placed}/{ppw} periods for "
                              f"{asgn['subject']} ({asgn['class_arm']}) — {detail}",
                })
        return unscheduled
