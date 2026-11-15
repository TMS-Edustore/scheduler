import json, os

DEFAULT_SETTINGS = {
    "general": {
        "school_name": "My School",
        "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        "morning_cutoff_period": 4
    },
    "periods": {
        "count": 8,
        "labels": [
            "Period 1", "Period 2", "Period 3", "Period 4",
            "Period 5", "Period 6", "Period 7", "Period 8"
        ],

        # ── Timing mode ───────────────────────────────────────────────────
        # "duration" : system computes bell times from a start time + durations
        # "bell"     : you supply exact start/end times for each period and break
        "timing_mode": "duration",

        # ── Duration mode config ──────────────────────────────────────────
        # Used when timing_mode == "duration"
        "duration_config": {
            "default_start_time":   "08:00",  # HH:MM – used for any day not in day_overrides
            "period_duration_mins": 40,        # default period length in minutes
            "day_overrides": {
                # Override start time and/or period duration for specific days.
                # Omit a day entirely to use the defaults above.
                # Example:
                # "Monday":    { "start_time": "07:20" },
                # "Friday":    { "start_time": "08:00", "period_duration_mins": 30 },
                # "Wednesday": { "start_time": "08:00", "period_duration_mins": 40 }
            },
            "breaks": [
                # after_period : which teaching period this break follows
                # label        : whatever your school calls it
                # duration_mins: how long the break lasts (advances the clock)
                { "after_period": 2, "label": "Short Break", "duration_mins": 15 },
                { "after_period": 4, "label": "Long Break",  "duration_mins": 30 }
            ]
        },

        # ── Bell mode config ──────────────────────────────────────────────
        # Used when timing_mode == "bell"
        # Supply a full schedule for each day. Each entry is either a period
        # or a break. Days not listed here fall back to duration_config.
        "bell_config": {
            # "Monday": [
            #     { "type": "period", "number": 1, "start": "07:20", "end": "08:00" },
            #     { "type": "period", "number": 2, "start": "08:00", "end": "08:40" },
            #     { "type": "break",  "label": "Short Break", "start": "08:40", "end": "08:55" },
            #     { "type": "period", "number": 3, "start": "08:55", "end": "09:35" },
            #     { "type": "period", "number": 4, "start": "09:35", "end": "10:15" },
            #     { "type": "break",  "label": "Long Break",  "start": "10:15", "end": "10:45" },
            #     { "type": "period", "number": 5, "start": "10:45", "end": "11:25" },
            #     { "type": "period", "number": 6, "start": "11:25", "end": "12:05" },
            #     { "type": "period", "number": 7, "start": "12:05", "end": "12:45" },
            #     { "type": "period", "number": 8, "start": "12:45", "end": "13:25" }
            # ]
        }
    },
    "classes": [
        # { "level": "JSS1", "arms": ["A", "B", "C"] }
    ],
    "subjects": [
        # { "name": "Mathematics", "double_period": false, "time_preference": "Any" }
    ],
    "teachers": [
        # { "id": "T01", "name": "Mr Ade", "unavailable": { "Monday": [1, 2] } }
    ]
}


class SettingsStore:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.exists(path):
            self._write(DEFAULT_SETTINGS)

    def get_all(self) -> dict:
        with open(self.path) as f:
            return json.load(f)

    def update(self, key: str, value):
        data = self.get_all()
        data[key] = value
        self._write(data)

    def _write(self, data: dict):
        with open(self.path, "w") as f:
            json.dump(data, f, indent=2)

    # ── Helpers for the scheduler (needs break_after as a plain list) ─────
    def get_break_after(self) -> list:
        """Returns which period numbers are followed by a break."""
        per = self.get_all().get("periods", {})
        mode = per.get("timing_mode", "duration")

        if mode == "bell":
            # Derive from bell_config: a break entry follows a period entry
            days = self.get_all().get("general", {}).get("days", [])
            break_after = set()
            for day in days:
                schedule = per.get("bell_config", {}).get(day, [])
                last_period = None
                for entry in schedule:
                    if entry["type"] == "period":
                        last_period = entry["number"]
                    elif entry["type"] == "break" and last_period is not None:
                        break_after.add(last_period)
            return sorted(break_after)

        # duration mode
        cfg = per.get("duration_config", {})
        breaks = cfg.get("breaks", per.get("breaks", []))  # also support old flat format
        return [b["after_period"] for b in breaks]
