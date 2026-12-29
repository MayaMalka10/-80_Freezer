"""Flask server + JSON API for the Sterling -80 freezer inventory visualizer."""
from functools import wraps
import io
import os
import threading
import webbrowser

from flask import Flask, jsonify, redirect, render_template, request, send_file, session, url_for

import database as db
import excel_importer

DEFAULT_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "freezer.db")


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or DEFAULT_DB
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB upload limit
    app.secret_key = os.environ.get("SECRET_KEY", "dev-local-secret-change-in-prod")
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    db.init_db(app.config["DB_PATH"])

    c_init = db.get_conn(app.config["DB_PATH"])
    try:
        db.ensure_default_admin(
            c_init,
            username=os.environ.get("ADMIN_USERNAME", "admin"),
            password=os.environ.get("ADMIN_PASSWORD", "admin123"),
        )
    finally:
        c_init.close()

    def conn():
        return db.get_conn(app.config["DB_PATH"])

    def not_found(msg="Not found"):
        return jsonify({"error": msg}), 404

    def current_user():
        uid = session.get("user_id")
        if not uid:
            return None
        c = conn()
        try:
            return db.get_user_by_id(c, uid)
        finally:
            c.close()

    def require_role(*allowed_roles):
        def decorator(fn):
            @wraps(fn)
            def wrapper(*args, **kwargs):
                user = current_user()
                if not user:
                    return jsonify({"error": "Authentication required"}), 401
                if user["role"] not in allowed_roles:
                    return jsonify({"error": "Permission denied"}), 403
                return fn(*args, **kwargs)
            return wrapper
        return decorator

    @app.before_request
    def check_auth():
        public_endpoints = {"login", "register", "static"}
        if request.endpoint in public_endpoints or request.endpoint is None:
            return None
        if not current_user():
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required"}), 401
            return redirect(url_for("login"))

    @app.errorhandler(db.ValidationError)
    def handle_validation(err):
        return jsonify({"error": str(err)}), 400

    # ---- pages & auth ---------------------------------------------------- #
    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            c = conn()
            try:
                user = db.authenticate_user(c, username, password)
            finally:
                c.close()
            if user:
                session["user_id"] = user["id"]
                return redirect(url_for("index"))
            return render_template("login.html", mode="login", error="Invalid username or password")
        return render_template("login.html", mode="login")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            c = conn()
            try:
                # New self-registered users always start as read-only 'viewer'
                user = db.create_user(c, username, password, role="viewer")
                session["user_id"] = user["id"]
                return redirect(url_for("index"))
            except db.ValidationError as err:
                return render_template("login.html", mode="register", error=str(err))
            finally:
                c.close()
        return render_template("login.html", mode="register")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/api/me")
    def api_me():
        return jsonify(current_user())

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
    @require_role("editor", "admin")
    def api_box_create():
        data = request.get_json(silent=True) or {}
        c = conn()
        try:
            box = db.create_box(
                c,
                data.get("code", ""),
                data.get("title", ""),
                data.get("style", "Plastic Box"),
                data.get("size", 9),
            )
            return jsonify(box), 201
        finally:
            c.close()

    @app.put("/api/box/<code>")
    @require_role("editor", "admin")
    def api_box_update(code):
        data = request.get_json(silent=True) or {}
        c = conn()
        try:
            box = db.update_box(c, code, data.get("title"), data.get("style"))
            return jsonify(box) if box else not_found(f"Box {code} not found")
        finally:
            c.close()

    @app.delete("/api/box/<code>")
    @require_role("editor", "admin")
    def api_box_delete(code):
        c = conn()
        try:
            ok = db.delete_box(c, code)
            return jsonify({"deleted": code}) if ok else not_found(f"Box {code} not found")
        finally:
            c.close()
    @app.post("/api/box/<code>/move")
    @require_role("editor", "admin")
    def api_box_move(code):
        data = request.get_json(silent=True) or {}
        new_code = (data.get("new_code") or "").strip()
        if not new_code:
            return jsonify({"error": "Target coordinate is required (e.g. 4-2-B3)"}), 400
        c = conn()
        try:
            box = db.move_box(c, code, new_code)
            return jsonify(box) if box else not_found(f"Box {code} not found")
        finally:
            c.close()
    # ---- vials ----------------------------------------------------------- #
    @app.put("/api/box/<code>/vial/<well>")
    @require_role("editor", "admin")
    def api_vial_put(code, well):
        data = request.get_json(silent=True) or {}
        c = conn()
        try:
            res = db.upsert_vial(c, code, well, data)
            return jsonify(res) if res else not_found(f"Box {code} not found")
        finally:
            c.close()

    @app.delete("/api/box/<code>/vial/<well>")
    @require_role("editor", "admin")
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
    @require_role("editor", "admin")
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
    @require_role("editor", "admin")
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
    # ---- excel export ---------------------------------------------------- #
    @app.get("/api/export")
    def api_export():
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill

        wb = Workbook()
        # Summary sheet
        ws_sum = wb.active
        ws_sum.title = "Summary"
        ws_sum.append(["Box Code", "Shelf", "Rack", "Drawer", "Depth", "Title", "Style", "Size", "Vials Count"])
        header_fill = PatternFill(start_color="E2F0D9", end_color="E2F0D9", fill_type="solid")
        for cell in ws_sum[1]:
            cell.font = Font(bold=True)
            cell.fill = header_fill

        # All vials flat sheet
        ws_all = wb.create_sheet("All Vials")
        ws_all.append(["Box Code", "Box Title", "Well", "Sample / Cell Line", "Freeze Date", "Media", "Person"])
        for cell in ws_all[1]:
            cell.font = Font(bold=True)
            cell.fill = header_fill

        c = conn()
        try:
            racks = db.freezer_summary(c)
            for r in racks:
                if r["boxes"] == 0:
                    continue
                rack_data = db.get_rack(c, r["shelf"], r["rack"])
                for b_meta in rack_data["boxes"]:
                    box = db.get_box(c, b_meta["code"])
                    if not box:
                        continue
                    ws_sum.append([
                        box["code"], box["shelf"], box["rack"], box["rack_shelf"],
                        box["depth"], box["title"], box["style"],
                        f"{box['size']}x{box['size']}", box["vial_count"],
                    ])
                    for well in sorted(box["vials"].keys(), key=lambda w: (w[0], int(w[1:]))):
                        v = box["vials"][well]
                        ws_all.append([
                            box["code"], box["title"], well,
                            v["name"], v["freeze_date"], v["media"], v["person"],
                        ])
        finally:
            c.close()

        for ws in (ws_sum, ws_all):
            for col in ws.columns:
                max_len = max((len(str(cell.value or "")) for cell in col), default=10)
                ws.column_dimensions[col[0].column_letter].width = min(max_len + 3, 42)

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(
            buf,
            as_attachment=True,
            download_name="sterling_80_freezer_inventory.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    # ---- admin user management ------------------------------------------- #
    @app.get("/api/users")
    @require_role("admin")
    def api_users_list():
        c = conn()
        try:
            return jsonify(db.list_users(c))
        finally:
            c.close()

    @app.put("/api/users/<int:user_id>/role")
    @require_role("admin")
    def api_users_role(user_id):
        data = request.get_json(silent=True) or {}
        me = current_user()
        if me["id"] == user_id and data.get("role") != "admin":
            return jsonify({"error": "Cannot remove your own admin role"}), 400
        c = conn()
        try:
            updated = db.update_user_role(c, user_id, data.get("role", ""))
            return jsonify(updated) if updated else not_found("User not found")
        finally:
            c.close()

    @app.put("/api/users/<int:user_id>/password")
    @require_role("admin")
    def api_users_password(user_id):
        data = request.get_json(silent=True) or {}
        c = conn()
        try:
            ok = db.reset_user_password(c, user_id, data.get("password", ""))
            return jsonify({"reset": True}) if ok else not_found("User not found")
        finally:
            c.close()

    @app.delete("/api/users/<int:user_id>")
    @require_role("admin")
    def api_users_delete(user_id):
        me = current_user()
        if me["id"] == user_id:
            return jsonify({"error": "Cannot delete your own account"}), 400
        c = conn()
        try:
            ok = db.delete_user(c, user_id)
            return jsonify({"deleted": user_id}) if ok else not_found("User not found")
        finally:
            c.close()

    return app


if __name__ == "__main__":
    application = create_app()
    url = "http://127.0.0.1:5000"
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    application.run(host="127.0.0.1", port=5000, debug=False)