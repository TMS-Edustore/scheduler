# Class Timetable Generator

Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process

A Flask app that takes a CSV/Excel list of classes, subjects, teachers, and
rooms, and generates a clash-free weekly timetable as a downloadable Excel
workbook (one grid sheet per class, plus a flat master schedule).

## Project structure

```
timetable_app/
  app.py             Flask routes (upload form, generate, download)
  scheduler.py        Feasibility checks + the scheduling algorithm
  excel_export.py     Builds the formatted .xlsx workbook
  data_parser.py       Parses & validates the uploaded CSV/XLSX
  templates/           index.html (upload form), result.html (download page)
  static/style.css
  sample_data/sample_classes.csv
  requirements.txt
```

## Run it locally

```bash
cd timetable_app
python3 -m venv venv
source venv/bin/activate          # venv\Scripts\activate on Windows
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000, upload `sample_data/sample_classes.csv` (or use
the "Download a sample CSV" link on the page), pick your working days and
periods/day, and click Generate. You'll get a summary page with a link to
download `timetable.xlsx`.

## Input file format

The uploaded `.csv` or `.xlsx` needs a header row with these columns
(case-insensitive, a few common aliases like "class"/"section" or
"instructor" are also accepted):

| column | required | meaning |
|---|---|---|
| `class_section` | yes | e.g. `10A` |
| `subject` | yes | e.g. `Mathematics` |
| `teacher` | yes | e.g. `Mr. Sharma` |
| `periods_per_week` | yes | how many sessions of this subject that class needs per week |
| `room` | no | e.g. `Lab 1` — leave blank if you don't track rooms |

Each row is one (class, subject, teacher) combination. The same teacher or
room can appear in multiple rows (e.g. teaching the same subject to two
different classes) — that's exactly the case the clash-avoidance logic is
built for.

## How clash avoidance works

The generator places every individual session into a (day, period) slot
while guaranteeing a class, a teacher, and a room are never double-booked
at the same time. It's a randomized greedy search with multiple attempts
(see `scheduler.py`) — fast and reliable for typical school-sized inputs
(tens of classes, hundreds of weekly sessions).

Two safety nets:
- **Feasibility check before generating**: if a class, teacher, or room is
  asked to do more periods/week than there are slots in the week, you get
  a clear error immediately instead of a silently broken timetable.
- **Unscheduled report after generating**: if the search still can't fit
  every session in (very tight constraints), those sessions are listed on
  an "Unscheduled" sheet in the workbook with the reason, instead of being
  dropped or causing a clash.

If you hit unscheduled sessions a lot, the usual fixes are: add more
periods/day or working days, reduce `periods_per_week` for the busiest
subjects, or split an overloaded teacher's load across two teachers.

## Next step: deploying to Firebase Functions

You asked to get this working locally first, which it now is. When you're
ready to deploy, the main things to plan for:

- **Generated files are ephemeral on Cloud Functions.** Right now the app
  writes the .xlsx to a local temp folder and serves it from a `/download/<id>`
  route. On Functions, that temp file can disappear between invocations
  (each request may hit a different instance). For production you'd want
  to either return the file directly in the same request/response (no
  second download step), or upload it to Cloud Storage and redirect to a
  signed URL.
- **Firebase Functions' Python support and exact setup steps (runtime
  version, `firebase.json` config, the WSGI adapter for Flask) are worth
  double-checking against the current docs at deploy time**, since the
  tooling evolves. Happy to walk through that step-by-step when you're ready.

For now, this app runs entirely standalone — no Firebase dependency yet.
