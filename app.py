"""Flask server + JSON API for the Sterling -80 freezer inventory visualizer."""
import io
import os
import threading
import webbrowser

from flask import Flask, jsonify, render_template, request

import database as db
import excel_importer
import os
import threading
import webbrowser

from flask import Flask, jsonify, render_template, request

import database as db

DEFAULT_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "freezer.db")


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or DEFAULT_DB
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB upload limit
    db.init_db(app.config["DB_PATH"])

    def conn():
        return db.get_conn(app.config["DB_PATH"])

    def not_found(msg="Not found"):
        return jsonify({"error": msg}), 404

    @app.errorhandler(db.ValidationError)
    def handle_validation(err):
        return jsonify({"error": str(err)}), 400

    @app.route("/")
    def index():
        return render_template("index.html")

    # ---- overview / rack / box ------------------------------------------- #
    @app.get("/api/freezer")
    def api_freezer():
        c = conn()
        try:
            return jsonify({"name": "Sterling -80", "racks": db.freezer_summary(c)})
        finally:
            c.close()

    @app.get("/api/rack/<int:shelf>/<int:rack>")
    def api_rack(shelf, rack):
        c = conn()
        try:
            return jsonify(db.get_rack(c, shelf, rack))
        finally:
            c.close()

    @app.get("/api/box/<code>")
    def api_box_get(code):
        c = conn()
        try:
            box = db.get_box(c, code)
            return jsonify(box) if box else not_found(f"Box {code} not found")
        finally:
            c.close()

    @app.post("/api/box")
    def api_box_create():
        data = request.get_json(silent=True) or {}
        c = conn()
        try:
            box = db.create_box(c, data.get("code", ""), data.get("title", ""),
                                data.get("style", "Plastic Box"),
                                data.get("size", 9))
            return jsonify(box), 201
        finally:
            c.close()

    @app.put("/api/box/<code>")
    def api_box_update(code):
        data = request.get_json(silent=True) or {}
        c = conn()
        try:
            box = db.update_box(c, code, data.get("title"), data.get("style"))
            return jsonify(box) if box else not_found(f"Box {code} not found")
        finally:
            c.close()

    @app.delete("/api/box/<code>")
    def api_box_delete(code):
        c = conn()
        try:
            ok = db.delete_box(c, code)
            return jsonify({"deleted": code}) if ok else not_found(f"Box {code} not found")
        finally:
            c.close()

    # ---- vials ----------------------------------------------------------- #
    @app.put("/api/box/<code>/vial/<well>")
    def api_vial_put(code, well):
        data = request.get_json(silent=True) or {}
        c = conn()
        try:
            res = db.upsert_vial(c, code, well, data)
            return jsonify(res) if res else not_found(f"Box {code} not found")
        finally:
            c.close()

    @app.delete("/api/box/<code>/vial/<well>")
    def api_vial_delete(code, well):
        c = conn()
        try:
            res = db.delete_vial(c, code, well)
            if res is None:
                return not_found(f"Box {code} not found")
            return jsonify({"deleted": bool(res), "well": well.upper()})
        finally:
            c.close()

    @app.post("/api/box/<code>/batch")
    def api_batch(code):
        data = request.get_json(silent=True) or {}
        c = conn()
        try:
            if data.get("action") == "clear":
                res = db.batch_clear(c, code, data.get("wells") or [])
            else:
                res = db.batch_fill(c, code, data.get("wells") or [], data)
            return jsonify(res) if res else not_found(f"Box {code} not found")
        finally:
            c.close()

    # ---- search ---------------------------------------------------------- #
    @app.get("/api/search")
    def api_search():
        c = conn()
        try:
            return jsonify(db.search(c, request.args.get("q", "")))
        finally:
            c.close()
    # ---- excel import ---------------------------------------------------- #
    @app.post("/api/import")
    def api_import():
        upload = request.files.get("file")
        if not upload or not upload.filename:
            return jsonify({"error": "Please select an .xlsx file"}), 400
        if not upload.filename.lower().endswith(".xlsx"):
            return jsonify({"error": "Only .xlsx Excel files are supported"}), 400
        mode = (request.form.get("mode") or "replace").strip().lower()
        if mode not in ("replace", "skip", "wipe"):
            return jsonify({"error": "Invalid import mode"}), 400
        c = conn()
        try:
            report = excel_importer.import_excel(c, io.BytesIO(upload.read()), mode=mode)
            return jsonify(report)
        except ValueError as err:
            return jsonify({"error": str(err)}), 400
        finally:
            c.close()
    return app


if __name__ == "__main__":
    application = create_app()
    url = "http://127.0.0.1:5000"
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    application.run(host="127.0.0.1", port=5000, debug=False)