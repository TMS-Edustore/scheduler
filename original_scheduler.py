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
  8. An assignment may not be placed more than once per day (at most one
     single period, or one double period pair, per day per assignment).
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
        self.break_after  = set(per.get("break_after", []))
        self.labels       = per.get("labels", [f"Period {i}" for i in range(1, self.num_periods+1)])

        self.break_slots = set()
        for b in self.break_after:
            if b < self.num_periods:
                self.break_slots.add(b + 1)

        self.valid_periods   = [p for p in range(1, self.num_periods+1) if p not in self.break_slots]
        self.morning_slots   = [p for p in self.valid_periods if p <= self.cutoff]
        self.afternoon_slots = [p for p in self.valid_periods if p > self.cutoff]

        self.teacher_unavail = {}
        self.teacher_names   = {}
        for t in settings.get("teachers", []):
            self.teacher_unavail[t["id"]] = t.get("unavailable", {})
            self.teacher_names[t["id"]]   = t.get("name", str(t["id"]))

    # ──────────────────────────────────────────────────────────────────────────
    def generate(self):
        teacher_busy = {}
        class_busy   = {}
        timetable    = defaultdict(lambda: defaultdict(dict))
        unscheduled  = []

        def priority(a):
            return (0 if a["double_period"] else 1,
                    0 if a["time_preference"] != "Any" else 1)

        sorted_assignments = sorted(self.assignments, key=priority)

        # Track how many times each assignment has been placed on each day.
        # Key: (class_arm, teacher_id, subject, day) — at most 1 per day.
        day_placed = defaultdict(int)

        for asgn in sorted_assignments:
            ca         = asgn["class_arm"]
            teacher_id = asgn["teacher_id"]
            subject    = asgn["subject"]
            ppw        = asgn["periods_per_week"]
            is_double  = asgn["double_period"]
            time_pref  = asgn["time_preference"]

            slots_needed = ppw
            placed       = 0

            candidates = self._build_candidates(ca, teacher_id, time_pref, is_double,
                                                 teacher_busy, class_busy)
            random.shuffle(candidates)

            for (day, period) in candidates:
                if placed >= slots_needed:
                    break

                # Rule 8: at most one placement per day for this assignment.
                day_key = (ca, teacher_id, subject, day)
                if day_placed[day_key] >= 1:
                    continue

                if is_double:
                    next_p = period + 1
                    if next_p in self.break_slots or next_p > self.num_periods:
                        continue
                    if self._slot_taken(teacher_busy, class_busy, ca, teacher_id, day, next_p):
                        continue
                    self._mark(teacher_busy, class_busy, ca, teacher_id, day, period,
                               subject, is_double=True, timetable=timetable)
                    self._mark(teacher_busy, class_busy, ca, teacher_id, day, next_p,
                               subject, is_double=True, timetable=timetable, continuation=True)
                    placed += 1
                    day_placed[day_key] += 1
                else:
                    self._mark(teacher_busy, class_busy, ca, teacher_id, day, period,
                               subject, is_double=False, timetable=timetable)
                    placed += 1
                    day_placed[day_key] += 1

            if placed < slots_needed:
                teacher_name = self.teacher_names.get(teacher_id, str(teacher_id))
                detail = self._shortfall_reason(ca, teacher_id, teacher_name, time_pref,
                                                 is_double, teacher_busy, class_busy)
                unscheduled.append({
                    "assignment": asgn,
                    "placed": placed,
                    "needed": slots_needed,
                    "reason": f"Could only place {placed}/{slots_needed} periods for "
                              f"{subject} ({ca}) — {detail}",
                })

        return dict(timetable), unscheduled

    # ──────────────────────────────────────────────────────────────────────────
    def _build_candidates(self, ca, teacher_id, time_pref, is_double, teacher_busy, class_busy):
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
            "teacher_name": self.teacher_names.get(teacher_id, str(teacher_id)),
            "double":       is_double,
            "continuation": continuation,
        }

    # ──────────────────────────────────────────────────────────────────────────
    def _shortfall_reason(self, ca, teacher_id, teacher_name, time_pref,
                           is_double, teacher_busy, class_busy):
        if time_pref == "Morning":
            periods = self.morning_slots
        elif time_pref == "Afternoon":
            periods = self.afternoon_slots
        else:
            periods = self.valid_periods

        unavail = self.teacher_unavail.get(teacher_id, {})

        total = teacher_unavailable = teacher_busy_n = class_busy_n = 0
        both_busy = no_partner = free = 0

        for day in self.days:
            day_unavail = unavail.get(day, [])
            for period in periods:
                total += 1

                if period in day_unavail:
                    teacher_unavailable += 1
                    continue

                t_taken = (teacher_id, day, period) in teacher_busy
                c_taken = (ca, day, period) in class_busy

                if t_taken and c_taken:
                    both_busy += 1
                    continue
                if t_taken:
                    teacher_busy_n += 1
                    continue
                if c_taken:
                    class_busy_n += 1
                    continue

                if is_double:
                    next_p = period + 1
                    if next_p in self.break_slots or next_p > self.num_periods:
                        no_partner += 1
                        continue
                    if (teacher_id, day, next_p) in teacher_busy or (ca, day, next_p) in class_busy:
                        no_partner += 1
                        continue

                free += 1

        pref_label = "" if time_pref == "Any" else f"{time_pref.lower()} "

        parts = []
        if teacher_busy_n:
            parts.append(f"teacher {teacher_name} already teaching elsewhere in {teacher_busy_n} slot(s)")
        if class_busy_n:
            parts.append(f"{ca} already has another subject in {class_busy_n} slot(s)")
        if both_busy:
            parts.append(f"both teacher and class already occupied in {both_busy} slot(s)")
        if teacher_unavailable:
            parts.append(f"teacher {teacher_name} marked unavailable in {teacher_unavailable} slot(s)")
        if is_double and no_partner:
            parts.append(f"no free consecutive period for the double in {no_partner} slot(s)")

        if not parts:
            return (f"{free} matching {pref_label}slot(s) were technically free but unused — "
                     "this looks like a scheduling logic issue rather than a real clash.")

        return f"out of {total} {pref_label}slot(s) across the week — " + "; ".join(parts) + "."
