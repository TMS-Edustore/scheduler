"""
Benchmark: Original (greedy) vs v2 (heuristic + backtracking) vs v3 (OR-Tools)
────────────────────────────────────────────────────────────────────────────
Builds a deliberately CONTESTED scenario — shared teachers across multiple
class-arms, several teachers with real unavailability, and a pile of
double-period / morning-only subjects all fighting over the same scarce
morning slots — then runs all three schedulers on the identical input and
reports how many periods each one actually managed to place.

A loose, uncontested scenario would make all three look identical (there's
enough room for everyone), which wouldn't prove anything. Contention is the
whole point here.
"""

import time
import random
import statistics

from original_scheduler import TimetableScheduler
from scheduler_v2 import TimetableSchedulerV2
from scheduler_v3_ortools import ORToolsTimetableScheduler


def _all_unavailable_except(valid_periods, days, free_slots):
    """Build an unavailable dict that blocks every (day,period) EXCEPT the
    ones listed in free_slots = {day: [periods]}. Used to carve out a
    teacher whose only usable slots are a tiny, specific set — the
    situation that genuinely stresses an ordering/backtracking algorithm."""
    unavail = {}
    for day in days:
        free_here = set(free_slots.get(day, []))
        unavail[day] = [p for p in valid_periods if p not in free_here]
    return unavail


def _one_hard_class(class_arm, days, valid_periods, teacher_id_start):
    """
    Builds one class-arm's worth of subjects, deliberately feasible (total
    demand stays under capacity in both the morning and afternoon pools)
    but structured with two distinct traps:

      ICT       — an "Any"-preference subject (lowest priority under the
                  original's sort key) whose teacher is only free in 4
                  exact slots out of 35. The original processes the
                  flexible Morning/Afternoon subjects FIRST regardless of
                  this, so they can — and empirically do — eat into ICT's
                  narrow window before ICT even gets a turn. A difficulty
                  heuristic that looks at unavailability fixes this with no
                  backtracking needed, since it just reorders.

      CRS/Music — two "Any"-preference subjects whose narrow domains
                  OVERLAP each other (Mon3/Wed3 are valid for both). A
                  feasible split exists, but if the one processed first
                  greedily claims both shared cells, the second is left
                  with too little room. Reordering alone doesn't fix this
                  — it requires noticing the dead end and retrying with a
                  different choice for the first one, i.e. real
                  backtracking.

    Maths/English/Civic/Govt are ordinary, fully-available subjects whose
    only role is to consume most (not all) of the morning/afternoon pools,
    creating the contention that makes the traps above bite.
    """
    t = teacher_id_start
    teachers = []
    assignments = []

    def add(name, subject, ppw, double, pref, unavailable=None):
        nonlocal t
        teachers.append({"id": t, "name": name, "unavailable": unavailable or {}})
        assignments.append({
            "class_arm": class_arm, "teacher_id": t, "subject": subject,
            "periods_per_week": ppw, "double_period": double, "time_preference": pref,
        })
        t += 1

    add(f"Mr. Maths-{class_arm}",   "Maths",   6, False, "Morning")
    add(f"Mrs. English-{class_arm}", "English", 6, False, "Morning")
    add(f"Mr. Civic-{class_arm}",   "Civic",   6, False, "Afternoon")
    add(f"Mrs. Govt-{class_arm}",   "Govt",    6, False, "Afternoon")

    ict_unavail = _all_unavailable_except(valid_periods, days, {"Thursday": [6, 7], "Friday": [1, 2]})
    add(f"Mr. ICT-{class_arm}", "ICT", 4, False, "Any", unavailable=ict_unavail)

    crs_unavail = _all_unavailable_except(valid_periods, days, {"Monday": [3], "Wednesday": [3, 4]})
    add(f"Mr. CRS-{class_arm}", "CRS", 2, False, "Any", unavailable=crs_unavail)

    music_unavail = _all_unavailable_except(valid_periods, days, {"Monday": [3, 4], "Wednesday": [3]})
    add(f"Mrs. Music-{class_arm}", "Music", 2, False, "Any", unavailable=music_unavail)

    return teachers, assignments, t


def build_scenario():
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    settings = {
        "general": {"days": days, "morning_cutoff_period": 4},
        "periods": {"count": 8, "break_after": [4]},  # period 5 is break -> valid: 1,2,3,4,6,7,8
        "teachers": [],
    }
    valid_periods = [p for p in range(1, 9) if p != 5]

    all_teachers, all_assignments = [], []
    next_id = 1
    for ca in ["JSS1A", "JSS1B"]:
        teachers, assignments, next_id = _one_hard_class(ca, days, valid_periods, next_id)
        all_teachers.extend(teachers)
        all_assignments.extend(assignments)

    settings["teachers"] = all_teachers
    return settings, all_assignments


def score(timetable, unscheduled, assignments):
    needed_total = sum(a["periods_per_week"] for a in assignments)
    placed_total = needed_total - sum(u["needed"] - u["placed"] for u in unscheduled)
    fully_scheduled = sum(1 for a in assignments
                           if not any(u["assignment"] is a for u in unscheduled))
    return placed_total, needed_total, fully_scheduled, len(assignments)


def run_original(settings, assignments, seed):
    random.seed(seed)
    sched = TimetableScheduler(settings, assignments)
    t0 = time.perf_counter()
    tt, unscheduled = sched.generate()
    return tt, unscheduled, time.perf_counter() - t0


def run_v2(settings, assignments, seed, max_backtrack_steps=4000):
    sched = TimetableSchedulerV2(settings, assignments, seed=seed,
                                  max_backtrack_steps=max_backtrack_steps)
    t0 = time.perf_counter()
    tt, unscheduled = sched.generate()
    return tt, unscheduled, time.perf_counter() - t0


def run_v3(settings, assignments, time_limit):
    sched = ORToolsTimetableScheduler(settings, assignments, time_limit_seconds=time_limit)
    t0 = time.perf_counter()
    tt, unscheduled = sched.generate()
    return tt, unscheduled, time.perf_counter() - t0


def main():
    settings, assignments = build_scenario()
    needed_total = sum(a["periods_per_week"] for a in assignments)
    n = len(assignments)
    print(f"Scenario: {n} assignments, {needed_total} periods/week needed in total")
    print("(deliberately feasible — a perfect 64/64 arrangement exists — but built so a")
    print(" naive priority order and a no-backtracking greedy pass both reliably miss it)\n")

    n_trials = 20

    def run_set(label, fn):
        placed_list, full_list, time_list = [], [], []
        for seed in range(n_trials):
            tt, unsch, dt = fn(seed)
            placed, needed, full, total = score(tt, unsch, assignments)
            placed_list.append(placed); full_list.append(full); time_list.append(dt)
        incomplete_trials = sum(1 for f in full_list if f < n)
        print(f"\n{label}")
        print(f"  avg {statistics.mean(placed_list):.1f}/{needed_total} periods placed   "
              f"avg {statistics.mean(full_list):.1f}/{n} assignments fully scheduled   "
              f"{incomplete_trials}/{n_trials} trials had a shortfall   "
              f"avg {statistics.mean(time_list)*1000:.1f} ms")

    run_set("Original (greedy, no heuristic order, no backtracking)",
            lambda s: run_original(settings, assignments, s))
    run_set("Level 2 only (heuristic order, no backtracking)",
            lambda s: run_v2(settings, assignments, s, max_backtrack_steps=0))
    run_set("Level 1+2 (heuristic order + bounded backtracking)",
            lambda s: run_v2(settings, assignments, s))

    tt, unsch, dt = run_v3(settings, assignments, time_limit=15)
    placed, needed, full, total = score(tt, unsch, assignments)
    print(f"\nLevel 3 (OR-Tools CP-SAT, single run)")
    print(f"  {placed}/{needed} periods placed   {full}/{total} assignments fully scheduled   "
          f"{'0' if full == total else '1'}/1 trials had a shortfall   {dt*1000:.1f} ms")


if __name__ == "__main__":
    main()
