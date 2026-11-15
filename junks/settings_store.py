import json, os

DEFAULT_SETTINGS = {
    "general": {
        "school_name": "My School",
        "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        "morning_cutoff_period": 4   # periods 1..N where N <= this are "morning"
    },
    "periods": {
        "count": 8,
        "labels": ["Period 1","Period 2","Period 3","Period 4","Period 5","Period 6","Period 7","Period 8"],
        "break_after": [2, 4]        # period numbers after which there's a break (no lesson)
    },
    "classes": [
        # { "level": "JSS1", "arms": ["A","B","C"] },
    ],
    "subjects": [
        # { "name": "Mathematics", "double_period": false, "time_preference": "Any" }
    ],
    "teachers": [
        # { "id": "T01", "name": "Mr Ade", "unavailable": { "Monday": [1,2] } }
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
