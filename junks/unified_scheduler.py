"""
Unified Timetable Scheduler
───────────────────────────
One entry point that combines Level 1+2 (heuristic + backtracking) and
Level 3 (OR-Tools) behind a single class, so the rest of your app only
ever needs to import ONE thing — same constructor shape, same
generate() -> (timetable, unscheduled) contract as the original scheduler.

    engine="heuristic"   Level 1+2 only. Fast (milliseconds), no extra
                          dependency.
    engine="ortools"     Level 3 only. Raises ImportError immediately if
                          OR-Tools isn't installed, rather than silently
                          giving you something else.
    engine="auto"        (default) Runs the heuristic pass first — it's
                          essentially free — then tries OR-Tools if it's
                          installed, and uses whichever result actually
                          placed more periods. OR-Tools is preferred when
                          available because it also optimizes things the
                          heuristic pass has no concept of at all (teacher
                          idle gaps, spreading subjects across the week).
                          If OR-Tools isn't installed, this quietly falls
                          back to the heuristic result instead of crashing
                          your app — check scheduler.last_run_info if you
                          want to know which engine actually ran.

This file deliberately does NOT duplicate the placement logic — it's a
thin composition layer over scheduler_v2.py and scheduler_v3_ortools.py,
so improvements to either engine apply here automatically.
"""

from scheduler_v2 import TimetableSchedulerV2

try:
    from scheduler_v3_ortools import ORToolsTimetableScheduler
    _ORTOOLS_AVAILABLE = True
except ImportError:
    _ORTOOLS_AVAILABLE = False


class TimetableScheduler:

    def __init__(self, settings: dict, assignments: list, engine: str = "auto",
                 # Level 1+2 (heuristic + backtracking) tuning
                 max_attempts_per_assignment: int = 25,
                 max_backtrack_steps: int = 4000,
                 seed: int | None = None,
                 # Level 3 (OR-Tools) tuning
                 ortools_time_limit: float = 20.0,
                 ortools_num_workers: int = 8,
                 w_schedule: int = 1000,
                 w_gap: int = 2,
                 w_balance: int = 5):

        if engine not in ("auto", "heuristic", "ortools"):
            raise ValueError("engine must be one of 'auto', 'heuristic', 'ortools'")
        if engine == "ortools" and not _ORTOOLS_AVAILABLE:
            raise ImportError(
                "engine='ortools' was requested but OR-Tools isn't installed. "
                "Run: pip install ortools — or use engine='heuristic'/'auto' instead."
            )

        self.settings = settings
        self.assignments = assignments
        self.engine = engine

        self._heuristic_kwargs = dict(
            max_attempts_per_assignment=max_attempts_per_assignment,
            max_backtrack_steps=max_backtrack_steps,
            seed=seed,
        )
        self._ortools_kwargs = dict(
            time_limit_seconds=ortools_time_limit,
            num_workers=ortools_num_workers,
            w_schedule=w_schedule, w_gap=w_gap, w_balance=w_balance,
        )

        self.last_run_info = {}   # populated after generate(); inspect for diagnostics

    # ──────────────────────────────────────────────────────────────────────
    def generate(self):
        heuristic = TimetableSchedulerV2(self.settings, self.assignments, **self._heuristic_kwargs)
        h_timetable, h_unscheduled = heuristic.generate()

        if self.engine == "heuristic":
            self.last_run_info = {"engine_used": "heuristic", "ortools_available": _ORTOOLS_AVAILABLE}
            return h_timetable, h_unscheduled

        if not _ORTOOLS_AVAILABLE:
            # engine == "ortools" already raised in __init__, so we only get
            # here for engine == "auto" — fall back quietly.
            self.last_run_info = {
                "engine_used": "heuristic", "ortools_available": False,
                "note": "engine='auto' wanted to try OR-Tools but it isn't installed — "
                        "used the heuristic+backtracking result instead. "
                        "Run: pip install ortools to enable it.",
            }
            return h_timetable, h_unscheduled

        ortools_sched = ORToolsTimetableScheduler(self.settings, self.assignments, **self._ortools_kwargs)
        o_timetable, o_unscheduled = ortools_sched.generate()

        h_placed = self._total_placed(h_unscheduled)
        o_placed = self._total_placed(o_unscheduled)

        if o_placed >= h_placed:
            self.last_run_info = {
                "engine_used": "ortools",
                "heuristic_periods_placed": h_placed,
                "ortools_periods_placed": o_placed,
            }
            return o_timetable, o_unscheduled

        # Defensive fallback: OR-Tools searches a strict superset of what the
        # heuristic pass considers, so it should never place fewer periods —
        # but a tight ortools_time_limit could in theory cut the search short
        # before it matches the heuristic's (lucky) result. Don't hand back
        # something worse just because OR-Tools ran.
        self.last_run_info = {
            "engine_used": "heuristic",
            "heuristic_periods_placed": h_placed,
            "ortools_periods_placed": o_placed,
            "note": "OR-Tools' time-limited run placed fewer periods than the heuristic pass, "
                    "so the heuristic result was used instead. Try raising ortools_time_limit.",
        }
        return h_timetable, h_unscheduled

    def _total_placed(self, unscheduled):
        needed = sum(a["periods_per_week"] for a in self.assignments)
        shortfall = sum(u["needed"] - u["placed"] for u in unscheduled)
        return needed - shortfall
