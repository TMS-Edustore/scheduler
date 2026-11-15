"""
Excel export – one sheet per class-arm, plus a master "All Classes" overview.
"""
import os
from openpyxl import Workbook
from openpyxl.styles import (Font, PatternFill, Alignment, Border, Side,
                              GradientFill)
from openpyxl.utils import get_column_letter

# ── Colour palette ──────────────────────────────────────────────────────────
HEADER_BG   = "1F3864"   # dark navy
HEADER_FG   = "FFFFFF"
DAY_BG      = "2E75B6"   # mid blue
DAY_FG      = "FFFFFF"
PERIOD_BG   = "BDD7EE"   # light blue
BREAK_BG    = "F2F2F2"
DOUBLE_BG   = "E2EFDA"   # light green
MORNING_BG  = "FFF2CC"   # pale yellow
AFTERNOON_BG= "FCE4D6"   # pale orange
ALT_ROW     = "DEEAF1"
WHITE       = "FFFFFF"

def _fill(hex_color):
    return PatternFill("solid", start_color=hex_color, fgColor=hex_color)

def _font(bold=False, color="000000", size=10):
    return Font(bold=bold, color=color, size=size, name="Arial")

def _border():
    thin = Side(style="thin", color="BFBFBF")
    return Border(left=thin, right=thin, top=thin, bottom=thin)

def _center():
    return Alignment(horizontal="center", vertical="center", wrap_text=True)

# ──────────────────────────────────────────────────────────────────────────────
def export_timetable_to_excel(timetable: dict, settings: dict) -> str:
    gen      = settings.get("general", {})
    school   = gen.get("school_name", "School")
    days     = gen.get("days", ["Monday","Tuesday","Wednesday","Thursday","Friday"])
    cutoff   = gen.get("morning_cutoff_period", 4)

    per      = settings.get("periods", {})
    n        = per.get("count", 8)
    labels   = per.get("labels", [f"Period {i}" for i in range(1, n+1)])
    brk_after= set(per.get("break_after", []))

    # Build full period row sequence (including break markers)
    period_seq = []     # list of (period_number | None, label)
    for i in range(1, n+1):
        period_seq.append((i, labels[i-1]))
        if i in brk_after:
            period_seq.append((None, "BREAK"))

    teacher_lookup = {t["id"]: t["name"] for t in settings.get("teachers", [])}

    wb = Workbook()
    wb.remove(wb.active)   # remove default sheet

    class_arms = sorted(timetable.keys())

    for ca in class_arms:
        ws = wb.create_sheet(title=ca)
        _write_class_sheet(ws, ca, timetable[ca], days, period_seq, cutoff,
                           school, teacher_lookup)

    # Master overview sheet
    _write_master_sheet(wb, timetable, days, period_seq, cutoff, teacher_lookup)

    # Teacher view sheet
    _write_teacher_sheet(wb, timetable, days, period_seq, teacher_lookup)

    os.makedirs("outputs", exist_ok=True)
    out = "outputs/timetable.xlsx"
    wb.save(out)
    return out


# ── Per class-arm sheet ───────────────────────────────────────────────────────
def _write_class_sheet(ws, ca, data, days, period_seq, cutoff, school, teacher_lookup):
    # Title
    ws.merge_cells("A1", )
    title_cell = ws.cell(1, 1, f"{school}  –  Timetable for {ca}")
    title_cell.font      = _font(bold=True, color=HEADER_FG, size=13)
    title_cell.fill      = _fill(HEADER_BG)
    title_cell.alignment = _center()
    ws.merge_cells(start_row=1, start_column=1,
                   end_row=1,   end_column=len(days)+1)
    ws.row_dimensions[1].height = 28

    # Header row: Period | Day1 | Day2 ...
    hr = 2
    ws.cell(hr, 1, "Period").font      = _font(bold=True, color=DAY_FG)
    ws.cell(hr, 1).fill               = _fill(DAY_BG)
    ws.cell(hr, 1).alignment          = _center()
    ws.cell(hr, 1).border             = _border()
    ws.column_dimensions["A"].width   = 14

    for col, day in enumerate(days, start=2):
        c = ws.cell(hr, col, day)
        c.font = _font(bold=True, color=DAY_FG)
        c.fill = _fill(DAY_BG)
        c.alignment = _center()
        c.border = _border()
        ws.column_dimensions[get_column_letter(col)].width = 22

    ws.row_dimensions[hr].height = 20

    # Data rows
    for period_num, period_label in period_seq:
        row = ws.max_row + 1

        if period_num is None:
            # Break row
            ws.cell(row, 1, "BREAK").font      = _font(bold=True, color="595959")
            ws.cell(row, 1).fill               = _fill(BREAK_BG)
            ws.cell(row, 1).alignment          = _center()
            ws.cell(row, 1).border             = _border()
            ws.merge_cells(start_row=row, start_column=1,
                           end_row=row, end_column=len(days)+1)
            ws.row_dimensions[row].height = 14
            continue

        ws.row_dimensions[row].height = 38

        is_morning = period_num <= cutoff
        row_bg     = MORNING_BG if is_morning else AFTERNOON_BG

        # Period label cell
        lbl = ws.cell(row, 1, period_label)
        lbl.font      = _font(bold=True, size=9)
        lbl.fill      = _fill(PERIOD_BG)
        lbl.alignment = _center()
        lbl.border    = _border()

        for col, day in enumerate(days, start=2):
            entry = data.get(day, {}).get(period_num)
            if entry:
                if entry.get("continuation"):
                    text = "↕ (cont.)"
                    bg   = DOUBLE_BG
                elif entry.get("double"):
                    subj = entry["subject"]
                    tname= teacher_lookup.get(entry["teacher_id"], entry["teacher_id"])
                    text = f"{subj}\n{tname}\n[Double ↕]"
                    bg   = DOUBLE_BG
                else:
                    subj = entry["subject"]
                    tname= teacher_lookup.get(entry["teacher_id"], entry["teacher_id"])
                    text = f"{subj}\n{tname}"
                    bg   = row_bg
            else:
                text = ""
                bg   = WHITE

            c = ws.cell(row, col, text)
            c.font      = _font(size=9)
            c.fill      = _fill(bg)
            c.alignment = _center()
            c.border    = _border()

    ws.freeze_panes = "B3"


# ── Master sheet (all class-arms side by side) ────────────────────────────────
def _write_master_sheet(wb, timetable, days, period_seq, cutoff, teacher_lookup):
    ws = wb.create_sheet(title="All Classes")
    class_arms = sorted(timetable.keys())

    # Build header: Day | Period | CA1 | CA2 | ...
    hr = 1
    headers = ["Day", "Period"] + class_arms
    for col, h in enumerate(headers, 1):
        c = ws.cell(hr, col, h)
        c.font      = _font(bold=True, color=HEADER_FG)
        c.fill      = _fill(HEADER_BG)
        c.alignment = _center()
        c.border    = _border()
        ws.column_dimensions[get_column_letter(col)].width = 20 if col > 2 else 14

    row = 2
    for day in days:
        first_day_row = row
        for period_num, period_label in period_seq:
            if period_num is None:
                row += 1
                continue
            ws.cell(row, 2, period_label).font      = _font(size=9)
            ws.cell(row, 2).fill      = _fill(PERIOD_BG)
            ws.cell(row, 2).alignment = _center()
            ws.cell(row, 2).border    = _border()

            for col, ca in enumerate(class_arms, start=3):
                entry = timetable.get(ca, {}).get(day, {}).get(period_num)
                if entry and not entry.get("continuation"):
                    subj = entry["subject"]
                    tname= teacher_lookup.get(entry["teacher_id"], entry["teacher_id"])
                    text = f"{subj} / {tname}"
                else:
                    text = "↕" if entry and entry.get("continuation") else ""
                c = ws.cell(row, col, text)
                c.font      = _font(size=8)
                c.alignment = _center()
                c.border    = _border()
                is_morning  = period_num <= cutoff
                c.fill      = _fill(MORNING_BG if is_morning else AFTERNOON_BG)
            row += 1

        # Merge the day cell
        ws.merge_cells(start_row=first_day_row, start_column=1,
                       end_row=row-1,           end_column=1)
        dc = ws.cell(first_day_row, 1, day)
        dc.font      = _font(bold=True, color=DAY_FG)
        dc.fill      = _fill(DAY_BG)
        dc.alignment = _center()
        dc.border    = _border()

    ws.freeze_panes = "C2"


# ── Teacher view ──────────────────────────────────────────────────────────────
def _write_teacher_sheet(wb, timetable, days, period_seq, teacher_lookup):
    ws = wb.create_sheet(title="Teacher View")

    # Invert timetable: teacher_id → day → period → [class_arm, subject]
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
            for period_num, period_label in period_seq:
                if period_num is None:
                    continue
                entry = tv.get(tid, {}).get(day, {}).get(period_num)
                if not entry:
                    continue
                data = [tname, day, period_label,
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
