"""
Excel export – one sheet per class-arm, plus master and teacher views.
Supports two timing modes:
  - duration : computes bell times from start time + period/break durations
  - bell     : reads exact start/end times directly from settings
"""
import os
from datetime import datetime, timedelta
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# ── Colour palette ────────────────────────────────────────────────────────────
HEADER_BG    = "1F3864"
HEADER_FG    = "FFFFFF"
DAY_BG       = "2E75B6"
DAY_FG       = "FFFFFF"
PERIOD_BG    = "BDD7EE"
BREAK_BG     = "F2F2F2"
BREAK_FG     = "595959"
DOUBLE_BG    = "E2EFDA"
MORNING_BG   = "FFF2CC"
AFTERNOON_BG = "FCE4D6"
ALT_ROW      = "DEEAF1"
WHITE        = "FFFFFF"


def _fill(hex_color):
    return PatternFill("solid", fgColor=hex_color)

def _font(bold=False, color="000000", size=10):
    return Font(bold=bold, color=color, size=size, name="Arial")

def _border():
    thin = Side(style="thin", color="BFBFBF")
    return Border(left=thin, right=thin, top=thin, bottom=thin)

def _center():
    return Alignment(horizontal="center", vertical="center", wrap_text=True)

def _parse_time(t: str) -> datetime:
    return datetime.strptime(t.strip(), "%H:%M")

def _fmt_time(t: datetime) -> str:
    return t.strftime("%H:%M")


# ── Build period sequence ─────────────────────────────────────────────────────
# Returns a list of dicts, one per row in the timetable:
#   period rows : { "type": "period", "number": int, "label": str }
#   break rows  : { "type": "break",  "label": str }
def _build_period_seq(settings: dict) -> list:
    per    = settings.get("periods", {})
    n      = per.get("count", 8)
    labels = per.get("labels", [f"Period {i}" for i in range(1, n + 1)])
    mode   = per.get("timing_mode", "duration")

    if mode == "duration":
        cfg    = per.get("duration_config", {})
        breaks = {b["after_period"]: b for b in cfg.get("breaks", [])}
        seq    = []
        for i in range(1, n + 1):
            seq.append({"type": "period", "number": i, "label": labels[i - 1]})
            if i in breaks:
                seq.append({"type": "break", "label": breaks[i]["label"],
                             "duration_mins": breaks[i]["duration_mins"]})
        return seq

    # bell mode — derive sequence from the first day that has a full bell_config
    # (all days share the same period count and break positions; only times differ)
    days = settings.get("general", {}).get("days", [])
    bell = per.get("bell_config", {})
    for day in days:
        schedule = bell.get(day)
        if schedule:
            seq = []
            for entry in schedule:
                if entry["type"] == "period":
                    num = entry["number"]
                    seq.append({"type": "period", "number": num,
                                "label": labels[num - 1] if num - 1 < len(labels) else f"Period {num}"})
                else:
                    seq.append({"type": "break", "label": entry.get("label", "Break")})
            return seq

    # fallback: no bell_config entries — treat as duration mode with no breaks
    return [{"type": "period", "number": i, "label": labels[i - 1]} for i in range(1, n + 1)]


# ── Compute times per day ─────────────────────────────────────────────────────
# Returns { day: { period_number: "HH:MM–HH:MM" } }
# Also returns { day: { "break_label": "HH:MM–HH:MM" } } for break display
def _compute_times(settings: dict, period_seq: list) -> tuple[dict, dict]:
    per  = settings.get("periods", {})
    mode = per.get("timing_mode", "duration")
    days = settings.get("general", {}).get("days", [])

    period_times = {day: {} for day in days}
    break_times  = {day: {} for day in days}

    if mode == "bell":
        bell = per.get("bell_config", {})
        for day in days:
            schedule = bell.get(day)
            if not schedule:
                # fall back to duration for this day
                _fill_duration_times(day, per, period_seq, period_times, break_times)
                continue
            for entry in schedule:
                if entry["type"] == "period":
                    period_times[day][entry["number"]] = f"{entry['start']}–{entry['end']}"
                else:
                    lbl = entry.get("label", "Break")
                    break_times[day][lbl] = f"{entry['start']}–{entry['end']}"
        return period_times, break_times

    # duration mode
    for day in days:
        _fill_duration_times(day, per, period_seq, period_times, break_times)

    return period_times, break_times


def _fill_duration_times(day, per, period_seq, period_times, break_times):
    cfg      = per.get("duration_config", {})
    override = cfg.get("day_overrides", {}).get(day, {})
    start    = _parse_time(override.get("start_time",
                            cfg.get("default_start_time", "08:00")))
    dur      = int(override.get("period_duration_mins",
                                cfg.get("period_duration_mins", 40)))
    cursor   = start

    for item in period_seq:
        if item["type"] == "break":
            brk_dur = int(item.get("duration_mins", 15))
            end     = cursor + timedelta(minutes=brk_dur)
            break_times[day][item["label"]] = f"{_fmt_time(cursor)}–{_fmt_time(end)}"
            cursor  = end
        else:
            end = cursor + timedelta(minutes=dur)
            period_times[day][item["number"]] = f"{_fmt_time(cursor)}–{_fmt_time(end)}"
            cursor = end


# ── Main export entry point ───────────────────────────────────────────────────
def export_timetable_to_excel(timetable: dict, settings: dict) -> str:
    gen    = settings.get("general", {})
    school = gen.get("school_name", "School")
    days   = gen.get("days", ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
    cutoff = gen.get("morning_cutoff_period", 4)

    period_seq = _build_period_seq(settings)
    period_times, break_times = _compute_times(settings, period_seq)
    teacher_lookup = {t["id"]: t["name"] for t in settings.get("teachers", [])}

    wb = Workbook()
    wb.remove(wb.active)

    for ca in sorted(timetable.keys()):
        ws = wb.create_sheet(title=ca)
        _write_class_sheet(ws, ca, timetable[ca], days, period_seq,
                           period_times, break_times, cutoff, school, teacher_lookup)

    _write_master_sheet(wb, timetable, days, period_seq,
                        period_times, break_times, cutoff, teacher_lookup)
    _write_teacher_sheet(wb, timetable, days, period_seq, teacher_lookup)

    os.makedirs("outputs", exist_ok=True)
    out = "outputs/timetable.xlsx"
    wb.save(out)
    return out


# ── Per class-arm sheet ───────────────────────────────────────────────────────
def _write_class_sheet(ws, ca, data, days, period_seq,
                        period_times, break_times, cutoff, school, teacher_lookup):
    # Title
    title_cell = ws.cell(1, 1, f"{school}  –  Timetable for {ca}")
    title_cell.font      = _font(bold=True, color=HEADER_FG, size=13)
    title_cell.fill      = _fill(HEADER_BG)
    title_cell.alignment = _center()
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(days) + 1)
    ws.row_dimensions[1].height = 28

    # Header: Period | Mon | Tue | ...
    hr = 2
    ws.cell(hr, 1, "Period").font      = _font(bold=True, color=DAY_FG)
    ws.cell(hr, 1).fill               = _fill(DAY_BG)
    ws.cell(hr, 1).alignment          = _center()
    ws.cell(hr, 1).border             = _border()
    ws.column_dimensions["A"].width   = 18

    for col, day in enumerate(days, start=2):
        c = ws.cell(hr, col, day)
        c.font = _font(bold=True, color=DAY_FG)
        c.fill = _fill(DAY_BG)
        c.alignment = _center()
        c.border = _border()
        ws.column_dimensions[get_column_letter(col)].width = 24

    ws.row_dimensions[hr].height = 20

    # Data rows
    for item in period_seq:
        row = ws.max_row + 1

        if item["type"] == "break":
            # Show break name and time range (may differ per day, show range or first day)
            break_label = item["label"]
            # collect unique time strings across days
            times_across_days = list({break_times[d].get(break_label, "") for d in days} - {""})
            time_str = times_across_days[0] if len(times_across_days) == 1 else ""
            display  = f"{break_label}  {time_str}".strip() if time_str else break_label

            ws.cell(row, 1, display).font      = _font(bold=True, color=BREAK_FG)
            ws.cell(row, 1).fill               = _fill(BREAK_BG)
            ws.cell(row, 1).alignment          = _center()
            ws.cell(row, 1).border             = _border()
            ws.merge_cells(start_row=row, start_column=1,
                           end_row=row, end_column=len(days) + 1)
            ws.row_dimensions[row].height = 16
            continue

        period_num   = item["number"]
        period_label = item["label"]
        is_morning   = period_num <= cutoff
        row_bg       = MORNING_BG if is_morning else AFTERNOON_BG
        ws.row_dimensions[row].height = 44

        # Period label cell — show period name; time shown per-day in content cells
        # If all days share the same time, show it here too
        times_across_days = list({period_times[d].get(period_num, "") for d in days} - {""})
        same_time = times_across_days[0] if len(times_across_days) == 1 else ""
        lbl_text  = f"{period_label}\n{same_time}".strip() if same_time else period_label

        lbl = ws.cell(row, 1, lbl_text)
        lbl.font      = _font(bold=True, size=9)
        lbl.fill      = _fill(PERIOD_BG)
        lbl.alignment = _center()
        lbl.border    = _border()

        for col, day in enumerate(days, start=2):
            time_str = period_times[day].get(period_num, "")
            # Only show per-day time if days differ from each other
            show_time = time_str if not same_time else ""
            entry = data.get(day, {}).get(period_num)

            if entry:
                if entry.get("continuation"):
                    text = "↕"
                    bg   = DOUBLE_BG
                elif entry.get("double"):
                    subj  = entry["subject"]
                    tname = teacher_lookup.get(entry["teacher_id"], entry["teacher_id"])
                    text  = f"{subj}\n{tname}\n[Double ↕]"
                    if show_time:
                        text += f"\n{show_time}"
                    bg = DOUBLE_BG
                else:
                    subj  = entry["subject"]
                    tname = teacher_lookup.get(entry["teacher_id"], entry["teacher_id"])
                    text  = f"{subj}\n{tname}"
                    if show_time:
                        text += f"\n{show_time}"
                    bg = row_bg
            else:
                text = show_time
                bg   = WHITE

            c = ws.cell(row, col, text)
            c.font      = _font(size=9)
            c.fill      = _fill(bg)
            c.alignment = _center()
            c.border    = _border()

    ws.freeze_panes = "B3"


# ── Master sheet ──────────────────────────────────────────────────────────────
def _write_master_sheet(wb, timetable, days, period_seq,
                         period_times, break_times, cutoff, teacher_lookup):
    ws         = wb.create_sheet(title="All Classes")
    class_arms = sorted(timetable.keys())
    headers    = ["Day", "Period", "Time"] + class_arms

    for col, h in enumerate(headers, 1):
        c = ws.cell(1, col, h)
        c.font      = _font(bold=True, color=HEADER_FG)
        c.fill      = _fill(HEADER_BG)
        c.alignment = _center()
        c.border    = _border()
        ws.column_dimensions[get_column_letter(col)].width = 20 if col > 3 else 14

    row = 2
    for day in days:
        first_day_row = row
        for item in period_seq:
            if item["type"] == "break":
                row += 1
                continue

            period_num = item["number"]
            time_str   = period_times[day].get(period_num, "")
            is_morning = period_num <= cutoff

            ws.cell(row, 2, item["label"]).fill      = _fill(PERIOD_BG)
            ws.cell(row, 2).font      = _font(size=9)
            ws.cell(row, 2).alignment = _center()
            ws.cell(row, 2).border    = _border()

            ws.cell(row, 3, time_str).font      = _font(size=9)
            ws.cell(row, 3).fill      = _fill(PERIOD_BG)
            ws.cell(row, 3).alignment = _center()
            ws.cell(row, 3).border    = _border()

            for col, ca in enumerate(class_arms, start=4):
                entry = timetable.get(ca, {}).get(day, {}).get(period_num)
                if entry and not entry.get("continuation"):
                    subj  = entry["subject"]
                    tname = teacher_lookup.get(entry["teacher_id"], entry["teacher_id"])
                    text  = f"{subj} / {tname}"
                else:
                    text = "↕" if entry and entry.get("continuation") else ""
                c = ws.cell(row, col, text)
                c.font      = _font(size=8)
                c.alignment = _center()
                c.border    = _border()
                c.fill      = _fill(MORNING_BG if is_morning else AFTERNOON_BG)
            row += 1

        ws.merge_cells(start_row=first_day_row, start_column=1,
                       end_row=row - 1,         end_column=1)
        dc = ws.cell(first_day_row, 1, day)
        dc.font      = _font(bold=True, color=DAY_FG)
        dc.fill      = _fill(DAY_BG)
        dc.alignment = _center()
        dc.border    = _border()

    ws.freeze_panes = "D2"


# ── Teacher view ──────────────────────────────────────────────────────────────
def _write_teacher_sheet(wb, timetable, days, period_seq, teacher_lookup):
    ws = wb.create_sheet(title="Teacher View")

    tv = {}
    for ca, day_data in timetable.items():
        for day, period_data in day_data.items():
            for period, entry in period_data.items():
                if entry.get("continuation"):
                    continue
                tid = entry["teacher_id"]
                tv.setdefault(tid, {}).setdefault(day, {})[period] = {
                    "class_arm": ca,
                    "subject":   entry["subject"],
                    "double":    entry.get("double", False),
                }

    headers = ["Teacher", "Day", "Period", "Class", "Subject", "Note"]
    for col, h in enumerate(headers, 1):
        c = ws.cell(1, col, h)
        c.font      = _font(bold=True, color=HEADER_FG)
        c.fill      = _fill(HEADER_BG)
        c.alignment = _center()
        c.border    = _border()
        ws.column_dimensions[get_column_letter(col)].width = 16

    row = 2
    for tid in sorted(tv.keys()):
        tname = teacher_lookup.get(tid, tid)
        for day in days:
            for item in period_seq:
                if item["type"] == "break":
                    continue
                period_num = item["number"]
                entry = tv.get(tid, {}).get(day, {}).get(period_num)
                if not entry:
                    continue
                data = [tname, day, item["label"],
                        entry["class_arm"], entry["subject"],
                        "Double" if entry["double"] else ""]
                for col, val in enumerate(data, 1):
                    c = ws.cell(row, col, val)
                    c.font      = _font(size=9)
                    c.alignment = _center()
                    c.border    = _border()
                    c.fill      = _fill(ALT_ROW if row % 2 == 0 else WHITE)
                row += 1

    ws.freeze_panes = "A2"
