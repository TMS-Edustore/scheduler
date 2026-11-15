"""
Expected CSV columns (case-insensitive, flexible order):
  teacher_id | teacher_name | subject | class | arm | periods_per_week | double_period | time_preference

  - class: JSS1 / JSS2 / SS1 etc.
  - arm: A / B / C  (or leave blank if the teacher teaches ALL arms of that class)
  - periods_per_week: integer  (default 1 if omitted)
  - double_period: yes/no/true/false  (overrides subject default if given)
  - time_preference: Morning / Afternoon / Any  (overrides subject default)
"""

import csv, re

BOOL_TRUE  = {"yes", "true", "1", "y"}
BOOL_FALSE = {"no", "false", "0", "n"}

def _norm(s: str) -> str:
    return s.strip().lower().replace(" ", "_")

def parse_assignments_csv(filepath: str, settings: dict):
    known_classes   = {c["level"].upper(): c for c in settings.get("classes", [])}
    known_subjects  = {s["name"].upper(): s for s in settings.get("subjects", [])}
    teacher_lookup  = {t["id"].upper(): t for t in settings.get("teachers", [])}
    teacher_by_name = {t["name"].upper(): t for t in settings.get("teachers", [])}

    assignments = []
    errors      = []

    with open(filepath, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = [_norm(h) for h in reader.fieldnames or []]

        for row_num, raw_row in enumerate(reader, start=2):
            row = {_norm(k): v.strip() for k, v in raw_row.items() if k}

            def get(*keys):
                for k in keys:
                    if k in row and row[k]:
                        return row[k]
                return ""

            # ── Resolve teacher ──────────────────────────────────────────────
            tid   = get("teacher_id").upper()
            tname = get("teacher_name", "teacher").upper()
            teacher = teacher_lookup.get(tid) or teacher_by_name.get(tname)
            if not teacher:
                errors.append(f"Row {row_num}: Unknown teacher '{tid or tname}'")
                continue

            # ── Resolve subject ──────────────────────────────────────────────
            subj_name = get("subject").upper()
            subj_meta = known_subjects.get(subj_name)
            if not subj_meta:
                # Accept it anyway; use defaults
                subj_meta = {"name": get("subject"), "double_period": False, "time_preference": "Any"}

            # ── Resolve class + arms ─────────────────────────────────────────
            cls_name = re.sub(r"\s+", "", get("class", "level").upper())   # "JSS 1" → "JSS1"
            cls_meta = known_classes.get(cls_name)
            if not cls_meta:
                errors.append(f"Row {row_num}: Unknown class '{cls_name}'")
                continue

            arm_raw = get("arm", "section")
            if arm_raw:
                arms = [a.strip().upper() for a in arm_raw.split(",")]
            else:
                arms = cls_meta.get("arms", [])          # all arms

            # ── Other fields ─────────────────────────────────────────────────
            try:
                periods_per_week = int(get("periods_per_week", "periods") or 1)
            except ValueError:
                periods_per_week = 1

            dp_raw = get("double_period", "double").lower()
            if dp_raw in BOOL_TRUE:
                double = True
            elif dp_raw in BOOL_FALSE:
                double = False
            else:
                double = subj_meta.get("double_period", False)

            tp_raw = get("time_preference", "preference", "time").capitalize()
            time_pref = tp_raw if tp_raw in ("Morning", "Afternoon", "Any") else subj_meta.get("time_preference", "Any")

            for arm in arms:
                if arm not in [a.upper() for a in cls_meta.get("arms", [])]:
                    errors.append(f"Row {row_num}: Arm '{arm}' not defined for {cls_name}")
                    continue
                assignments.append({
                    "teacher_id":       teacher["id"],
                    "teacher_name":     teacher["name"],
                    "subject":          subj_meta["name"],
                    "class":            cls_name,
                    "arm":              arm,
                    "class_arm":        f"{cls_name}{arm}",
                    "periods_per_week": periods_per_week,
                    "double_period":    double,
                    "time_preference":  time_pref,
                })

    return assignments, errors
