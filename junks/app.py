from flask import Flask, render_template, request, jsonify, send_file, redirect, url_for, flash
import json, os
from settings_store import SettingsStore
from csv_parser import parse_assignments_csv
from scheduler import TimetableScheduler
from excel_export import export_timetable_to_excel

app = Flask(__name__)
app.secret_key = "timetable-secret-key-2024"

store = SettingsStore("data/settings.json")

# ─── Settings routes ───────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/settings")
def settings():
    return render_template("settings.html", settings=store.get_all())

@app.route("/api/settings", methods=["GET"])
def get_settings():
    return jsonify(store.get_all())

@app.route("/api/settings/general", methods=["POST"])
def save_general():
    data = request.json
    store.update("general", data)
    return jsonify({"ok": True})

@app.route("/api/settings/classes", methods=["POST"])
def save_classes():
    store.update("classes", request.json)
    return jsonify({"ok": True})

@app.route("/api/settings/periods", methods=["POST"])
def save_periods():
    store.update("periods", request.json)
    return jsonify({"ok": True})

@app.route("/api/settings/subjects", methods=["POST"])
def save_subjects():
    store.update("subjects", request.json)
    return jsonify({"ok": True})

@app.route("/api/settings/teachers", methods=["POST"])
def save_teachers():
    store.update("teachers", request.json)
    return jsonify({"ok": True})

# ─── CSV upload & generate ─────────────────────────────────────────────────────

# @app.route("/generate", methods=["GET", "POST"])
# def generate():
#     if request.method == "GET":
#         return render_template("generate.html", settings=store.get_all())
#     # POST: file upload
#     if "csv_file" not in request.files:
#         return jsonify({"ok": False, "error": "No file uploaded"}), 400

#     f = request.files["csv_file"]
#     if f.filename == "":
#         return jsonify({"ok": False, "error": "Empty filename"}), 400

#     filepath = os.path.join("uploads", f.filename)
#     f.save(filepath)

#     try:
#         assignments, parse_errors = parse_assignments_csv(filepath, store.get_all())
#         if parse_errors:
#             return jsonify({"ok": False, "error": "CSV errors", "details": parse_errors})

#         scheduler = TimetableScheduler(store.get_all(), assignments)
#         timetable, clashes = scheduler.generate()

#         if clashes:
#             return jsonify({"ok": False, "error": "Unresolvable clashes", "details": clashes})

#         out_path = export_timetable_to_excel(timetable, store.get_all())
#         return jsonify({"ok": True, "file": out_path, "preview": timetable})

#     except Exception as e:
#         import traceback
#         return jsonify({"ok": False, "error": str(e), "trace": traceback.format_exc()})

@app.route("/generate", methods=["GET", "POST"])
def generate():
    if request.method == "GET":
        return render_template("generate.html", settings=store.get_all())

    if "csv_file" not in request.files:
        return jsonify({"ok": False, "error": "No file uploaded"}), 400

    f = request.files["csv_file"]
    if f.filename == "":
        return jsonify({"ok": False, "error": "Empty filename"}), 400

    try:
        # ← moved inside try so save errors are caught too
        os.makedirs("uploads", exist_ok=True)
        filepath = os.path.join("uploads", f.filename)
        f.save(filepath)

        assignments, parse_errors = parse_assignments_csv(filepath, store.get_all())
        if parse_errors:
            return jsonify({"ok": False, "error": "CSV errors", "details": parse_errors})

        scheduler = TimetableScheduler(store.get_all(), assignments)
        timetable, clashes = scheduler.generate()

        if clashes:
            return jsonify({"ok": False, "error": "Unresolvable clashes", "details": clashes})

        os.makedirs("outputs", exist_ok=True)
        out_path = export_timetable_to_excel(timetable, store.get_all())
        return jsonify({"ok": True, "file": out_path, "preview": timetable})

    except Exception as e:
        import traceback
        return jsonify({"ok": False, "error": str(e), "trace": traceback.format_exc()})
    
@app.route("/download/<path:filename>")
def download(filename):
    return send_file(filename, as_attachment=True)

if __name__ == "__main__":
    app.run(debug=True, port=5001)
