"""
Timetable Scheduler v3 — OR-Tools CP-SAT Optimization
───────────────────────────────────────────────────────
This is the "true optimization engine" version. Instead of placing
assignments one at a time and hoping things fit, it builds the ENTIRE
week as one constraint satisfaction + optimization problem and asks
Google's CP-SAT solver (a constraint-programming SAT solver, well suited
to this kind of combinatorial scheduling — more practical here than raw
linear programming because the variables are inherently boolean/discrete)
to find the best arrangement across all class-arms simultaneously.

Decision variables
  For every assignment and every (day, period) slot that is structurally
  legal for it (respects time preference, teacher unavailability, and —
  for doubles — having a valid consecutive partner), there's one boolean
  variable x[assignment, day, period] = 1 if that assignment starts there.

Hard constraints (always enforced, same as the original 7 rules)
  - A teacher can occupy at most one (day, period) at a time — accounting
    for double periods occupying two consecutive periods.
  - A class-arm can occupy at most one (day, period) at a time, same rule.
  - Each assignment is placed AT MOST periods_per_week times (not forced
    to exactly that many — see objective below for why).
  - Morning/Afternoon/Any, double-period consecutiveness, teacher
    unavailability, and break periods are all enforced by only generating
    legal variables in the first place — illegal slots simply don't exist
    as variables, so the solver can never choose them.

Objective (the "Level 3" wishlist, combined into one weighted sum so the
solver optimizes all of them at once, with maximizing scheduled periods
given the dominant weight so it's never traded away for the softer goals)
  1. Maximize total scheduled periods       (dominant term)
  2. Minimize idle gaps in teachers' days    (a free period sandwiched
                                               between two teaching periods)
  3. Minimize the same subject/class stacking more than once per day

Why "at most" instead of "exactly" periods_per_week: forcing exact counts
can make the whole model INFEASIBLE the moment the timetable is even
slightly over-subscribed, which would give you nothing at all. Maximizing
scheduled periods as a soft objective means you always get the best
achievable timetable, with a precise report of any shortfall.
"""

from collections import defaultdict
from ortools.sat.python import cp_model


class ORToolsTimetableScheduler:

    def __init__(self, settings: dict, assignments: list,
                 time_limit_seconds: float = 30.0,
                 num_workers: int = 8,
                 w_schedule: int = 1000,
                 w_gap: int = 2,
                 w_balance: int = 5):
        self.settings = settings
        self.assignments = assignments
        self.time_limit_seconds = time_limit_seconds
        self.num_workers = num_workers
        self.w_schedule = w_schedule
        self.w_gap = w_gap
        self.w_balance = w_balance

        gen = settings.get("general", {})
        self.days = gen.get("days", ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
        self.cutoff = gen.get("morning_cutoff_period", 4)

        per = settings.get("periods", {})
        self.num_periods = per.get("count", 8)
        self.break_after = set(per.get("break_after", []))

        self.break_slots = set()
        for b in self.break_after:
            if b < self.num_periods:
                self.break_slots.add(b + 1)

        self.valid_periods = [p for p in range(1, self.num_periods + 1) if p not in self.break_slots]
        self.morning_slots = [p for p in self.valid_periods if p <= self.cutoff]
        self.afternoon_slots = [p for p in self.valid_periods if p > self.cutoff]

        self.teacher_unavail = {}
        self.teacher_names = {}
        for t in settings.get("teachers", []):
            self.teacher_unavail[t["id"]] = t.get("unavailable", {})
            self.teacher_names[t["id"]] = t.get("name", str(t["id"]))

    # ──────────────────────────────────────────────────────────────────────
    def _domain_for(self, asgn):
        """All (day, period) starts that are structurally legal for this
        assignment, ignoring what other assignments choose (that's the
        solver's job via the clash constraints below)."""
        time_pref = asgn["time_preference"]
        if time_pref == "Morning":
            periods = self.morning_slots
        elif time_pref == "Afternoon":
            periods = self.afternoon_slots
        else:
            periods = self.valid_periods

        unavail = self.teacher_unavail.get(asgn["teacher_id"], {})
        is_double = asgn["double_period"]

        domain = []
        for day in self.days:
            day_unavail = set(unavail.get(day, []))
            for period in periods:
                if period in day_unavail:
                    continue
                if is_double:
                    nxt = period + 1
                    if nxt in self.break_slots or nxt > self.num_periods:
                        continue
                    if nxt in day_unavail:
                        continue
                domain.append((day, period))
        return domain

    # ──────────────────────────────────────────────────────────────────────
    def generate(self):
        model = cp_model.CpModel()
        n = len(self.assignments)

        domains = [self._domain_for(a) for a in self.assignments]
        x = {}  # (idx, day, period) -> BoolVar
        for idx, asgn in enumerate(self.assignments):
            for (day, period) in domains[idx]:
                x[(idx, day, period)] = model.NewBoolVar(f"x_{idx}_{day}_{period}")

        # --- cap each assignment at periods_per_week (soft-maximized, not forced) ---
        placed_count = []
        for idx, asgn in enumerate(self.assignments):
            terms = [x[(idx, day, period)] for (day, period) in domains[idx]]
            cnt = model.NewIntVar(0, asgn["periods_per_week"], f"placed_{idx}")
            if terms:
                model.Add(cnt == sum(terms))
                model.Add(sum(terms) <= asgn["periods_per_week"])
            else:
                model.Add(cnt == 0)
            placed_count.append(cnt)

        # --- occupancy map: which (idx, is_continuation) variables touch each
        # (resource_type, resource_id, day, period) ---
        teacher_touch = defaultdict(list)   # (teacher_id, day, period) -> [BoolVar,...]
        class_touch = defaultdict(list)     # (class_arm, day, period) -> [BoolVar,...]

        for idx, asgn in enumerate(self.assignments):
            teacher_id, ca = asgn["teacher_id"], asgn["class_arm"]
            is_double = asgn["double_period"]
            for (day, period) in domains[idx]:
                var = x[(idx, day, period)]
                teacher_touch[(teacher_id, day, period)].append(var)
                class_touch[(ca, day, period)].append(var)
                if is_double:
                    nxt = period + 1
                    teacher_touch[(teacher_id, day, nxt)].append(var)
                    class_touch[(ca, day, nxt)].append(var)

        for key, varlist in teacher_touch.items():
            if len(varlist) > 1:
                model.Add(sum(varlist) <= 1)
        for key, varlist in class_touch.items():
            if len(varlist) > 1:
                model.Add(sum(varlist) <= 1)

        # --- objective term 1: maximize total scheduled periods (weighted by
        # how many real periods each placement represents: 2 for a double) ---
        schedule_terms = []
        for idx, asgn in enumerate(self.assignments):
            weight = 2 if asgn["double_period"] else 1
            for (day, period) in domains[idx]:
                schedule_terms.append(weight * x[(idx, day, period)])

        # --- objective term 2: minimize idle gaps per teacher per day ---
        gap_terms = []
        teacher_ids = sorted(set(a["teacher_id"] for a in self.assignments))
        for teacher_id in teacher_ids:
            for day in self.days:
                occ_vars = []
                for period in self.valid_periods:
                    touch = teacher_touch.get((teacher_id, day, period), [])
                    if not touch:
                        occ_vars.append(None)
                        continue
                    occ = model.NewBoolVar(f"occ_t{teacher_id}_{day}_{period}")
                    model.Add(occ == sum(touch))
                    occ_vars.append(occ)

                for i, period in enumerate(self.valid_periods):
                    occ = occ_vars[i]
                    if occ is None:
                        continue
                    earlier = [v for v in occ_vars[:i] if v is not None]
                    later = [v for v in occ_vars[i + 1:] if v is not None]
                    if not earlier or not later:
                        continue  # can't be a "gap" at the start/end of the day
                    before = model.NewBoolVar(f"before_t{teacher_id}_{day}_{period}")
                    after = model.NewBoolVar(f"after_t{teacher_id}_{day}_{period}")
                    model.AddMaxEquality(before, earlier)
                    model.AddMaxEquality(after, later)
                    gap = model.NewBoolVar(f"gap_t{teacher_id}_{day}_{period}")
                    model.Add(gap >= before + after - occ - 1)
                    gap_terms.append(gap)

        # --- objective term 3: penalize the same subject landing more than
        # once per day for the same class-arm ---
        balance_terms = []
        for idx, asgn in enumerate(self.assignments):
            if asgn["periods_per_week"] <= 1:
                continue
            for day in self.days:
                day_vars = [x[(idx, day, period)] for (d, period) in domains[idx] if d == day]
                if len(day_vars) <= 1:
                    continue
                excess = model.NewIntVar(0, len(day_vars), f"excess_{idx}_{day}")
                model.Add(excess >= sum(day_vars) - 1)
                balance_terms.append(excess)

        model.Maximize(
            self.w_schedule * sum(schedule_terms)
            - self.w_gap * sum(gap_terms)
            - self.w_balance * sum(balance_terms)
        )

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = self.time_limit_seconds
        solver.parameters.num_search_workers = self.num_workers
        status = solver.Solve(model)

        return self._extract_result(solver, status, x, domains, placed_count)

    # ──────────────────────────────────────────────────────────────────────
    def _extract_result(self, solver, status, x, domains, placed_count):
        timetable = defaultdict(lambda: defaultdict(dict))
        unscheduled = []

        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            status_name = solver.StatusName(status)
            for asgn in self.assignments:
                unscheduled.append({
                    "assignment": asgn,
                    "placed": 0,
                    "needed": asgn["periods_per_week"],
                    "reason": f"Solver returned {status_name} — no feasible arrangement was "
                              f"found at all within the time budget. Try raising "
                              f"time_limit_seconds or check for assignments with empty domains "
                              f"(e.g. a teacher unavailable every single matching slot).",
                })
            return {}, unscheduled

        for idx, asgn in enumerate(self.assignments):
            ca, teacher_id, subject = asgn["class_arm"], asgn["teacher_id"], asgn["subject"]
            is_double = asgn["double_period"]
            teacher_name = self.teacher_names.get(teacher_id, str(teacher_id))
            placed = 0
            for (day, period) in domains[idx]:
                if solver.Value(x[(idx, day, period)]) == 1:
                    placed += 1
                    timetable[ca][day][period] = {
                        "subject": subject, "teacher_id": teacher_id,
                        "teacher_name": teacher_name, "double": is_double,
                        "continuation": False,
                    }
                    if is_double:
                        nxt = period + 1
                        timetable[ca][day][nxt] = {
                            "subject": subject, "teacher_id": teacher_id,
                            "teacher_name": teacher_name, "double": is_double,
                            "continuation": True,
                        }

            ppw = asgn["periods_per_week"]
            if placed < ppw:
                unscheduled.append({
                    "assignment": asgn,
                    "placed": placed,
                    "needed": ppw,
                    "reason": f"Could only place {placed}/{ppw} periods for "
                              f"{subject} ({ca}) — the solver determined this was the best "
                              f"achievable trade-off across the WHOLE timetable simultaneously; "
                              f"placing more here would have required removing periods from "
                              f"other assignments elsewhere (status={solver.StatusName(status)}).",
                })

        return dict(timetable), unscheduled
