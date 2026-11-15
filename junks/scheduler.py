"""
Timetable Scheduler
────────────────────
Builds a clash-free timetable for all class-arms across the week.

Clash rules enforced:
  1. A teacher cannot be in two places at the same time (same day + period).
  2. A class-arm cannot have two subjects at the same time.
  3. Double periods must occupy consecutive periods (no break in between).
  4. Morning-only subjects must land in periods <= morning_cutoff_period.
  5. Afternoon-only subjects must land in periods >  morning_cutoff_period.
  6. Teacher unavailability slots are respected.
  7. Break periods are never used.
"""

from collections import defaultdict
import random

class TimetableScheduler:
    def __init__(self, settings: dict, assignments: list):
        self.settings    = settings
        self.assignments = assignments

        gen = settings.get("general", {})
        self.days        = gen.get("days", ["Monday","Tuesday","Wednesday","Thursday","Friday"])
        self.cutoff      = gen.get("morning_cutoff_period", 4)

        per = settings.get("periods", {})
        self.num_periods  = per.get("count", 8)
        self.break_after  = set(per.get("break_after", []))   # periods AFTER which break sits
        self.labels       = per.get("labels", [f"Period {i}" for i in range(1, self.num_periods+1)])

        # teaching slots = all periods NOT immediately after a break marker
        # break_after=[2,4] means slot 3 and slot 5 are skipped  →  1,2,_,4,_,6,7,8
        self.break_slots = set()                               # (period indices that ARE breaks)
        for b in self.break_after:
            if b < self.num_periods:
                self.break_slots.add(b + 1)                   # 1-indexed

        self.valid_periods = [p for p in range(1, self.num_periods+1) if p not in self.break_slots]
        self.morning_slots = [p for p in self.valid_periods if p <= self.cutoff]
        self.afternoon_slots = [p for p in self.valid_periods if p > self.cutoff]

        # teacher unavailability: { teacher_id: { day: [period, ...] } }
        self.teacher_unavail = {}
        for t in settings.get("teachers", []):
            self.teacher_unavail[t["id"]] = t.get("unavailable", {})

    # ──────────────────────────────────────────────────────────────────────────
    def generate(self):
        """
        Returns (timetable, clashes_list).

        timetable: {
          class_arm: {
            day: {
              period: { subject, teacher_id, teacher_name, double }
            }
          }
        }
        """
        # occupied[(teacher_id, day, period)] = class_arm  (teacher clash guard)
        teacher_busy   = {}
        # class_busy[(class_arm, day, period)] = subject
        class_busy     = {}

        timetable      = defaultdict(lambda: defaultdict(dict))
        unscheduled    = []

        # Sort: double periods first, then morning/afternoon, then any
        def priority(a):
            return (0 if a["double_period"] else 1,
                    0 if a["time_preference"] != "Any" else 1)

        sorted_assignments = sorted(self.assignments, key=priority)

        for asgn in sorted_assignments:
            ca          = asgn["class_arm"]
            teacher_id  = asgn["teacher_id"]
            subject     = asgn["subject"]
            ppw         = asgn["periods_per_week"]
            is_double   = asgn["double_period"]
            time_pref   = asgn["time_preference"]

            # How many slots to place
            slots_needed = ppw                      # each "slot" is already 1 period (or we do 2 for double)
            placed       = 0

            # Candidate pool
            candidates = self._build_candidates(ca, teacher_id, time_pref, is_double,
                                                 teacher_busy, class_busy)

            random.shuffle(candidates)

            for (day, period) in candidates:
                if placed >= slots_needed:
                    break

                if is_double:
                    # need period and period+1 both free
                    next_p = period + 1
                    if next_p in self.break_slots or next_p > self.num_periods:
                        continue
                    if self._slot_taken(teacher_busy, class_busy, ca, teacher_id, day, next_p):
                        continue
                    # mark both
                    self._mark(teacher_busy, class_busy, ca, teacher_id, day, period,
                               subject, is_double=True, timetable=timetable)
                    self._mark(teacher_busy, class_busy, ca, teacher_id, day, next_p,
                               subject, is_double=True, timetable=timetable, continuation=True)
                    placed += 1
                else:
                    self._mark(teacher_busy, class_busy, ca, teacher_id, day, period,
                               subject, is_double=False, timetable=timetable)
                    placed += 1

            if placed < slots_needed:
                unscheduled.append({
                    "assignment": asgn,
                    "placed": placed,
                    "needed": slots_needed,
                    "reason": f"Could only place {placed}/{slots_needed} periods for "
                              f"{subject} ({ca}) – teacher or class fully booked."
                })

        return dict(timetable), unscheduled

    # ──────────────────────────────────────────────────────────────────────────
    def _build_candidates(self, ca, teacher_id, time_pref, is_double, teacher_busy, class_busy):
        """All (day, period) combos not already taken."""
        if time_pref == "Morning":
            periods = self.morning_slots
        elif time_pref == "Afternoon":
            periods = self.afternoon_slots
        else:
            periods = self.valid_periods

        unavail = self.teacher_unavail.get(teacher_id, {})

        result = []
        for day in self.days:
            day_unavail = unavail.get(day, [])
            for period in periods:
                if period in day_unavail:
                    continue
                if self._slot_taken(teacher_busy, class_busy, ca, teacher_id, day, period):
                    continue
                result.append((day, period))
        return result

    def _slot_taken(self, teacher_busy, class_busy, ca, teacher_id, day, period):
        return (teacher_id, day, period) in teacher_busy or (ca, day, period) in class_busy

    def _mark(self, teacher_busy, class_busy, ca, teacher_id, day, period,
              subject, is_double, timetable, continuation=False):
        teacher_busy[(teacher_id, day, period)] = ca
        class_busy[(ca, day, period)]           = subject
        timetable[ca][day][period] = {
            "subject":      subject,
            "teacher_id":   teacher_id,
            "double":       is_double,
            "continuation": continuation,
        }
