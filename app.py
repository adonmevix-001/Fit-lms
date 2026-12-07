"""FIT Portal – Flask application for students, staff and administrators.

Local:       python app.py                          (empty database with one admin on first run)
Production:  gunicorn -c gunicorn.conf.py wsgi:app  (see DEPLOY.md)
Maintenance: flask --app app check | backup | create-admin | init-db
"""
import logging
import os
from datetime import date

from flask import Flask, g, jsonify, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

import database
import helpers
from config import Config


def create_app(config_object=Config):
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_object)
    for folder in (app.config["UPLOAD_FOLDER"], os.path.dirname(app.config["DATABASE"])):
        os.makedirs(folder, exist_ok=True)

    if app.config["BEHIND_PROXY"]:
        # Trust one proxy (nginx, Caddy or Render) for the client IP, https and host name.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=app.config["PROXY_HOPS"], x_proto=1, x_host=1, x_prefix=1)

    if not app.debug:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        app.logger.setLevel(logging.INFO)

    database.register(app)

    from routes.auth import bp as auth_bp
    from routes.student import bp as student_bp
    from routes.staff import bp as staff_bp
    from routes.admin import bp as admin_bp
    from routes.documents import bp as docs_bp

    for bp in (auth_bp, student_bp, staff_bp, admin_bp, docs_bp):
        app.register_blueprint(bp)

    app.before_request(helpers.load_user)
    app.before_request(helpers.csrf_protect)

    app.add_template_filter(helpers.fmt_inr, "inr")
    app.add_template_filter(lambda v: helpers.fmt_inr(v, 0), "inr0")
    app.add_template_filter(helpers.fmt_date, "d")
    app.add_template_filter(lambda v: helpers.fmt_date(v, "%d %b %Y, %I:%M %p"), "dt")
    app.add_template_filter(helpers.amount_in_words, "words")
    app.add_template_filter(helpers.grade_for, "grade")

    def static_url(filename):
        """Static file link with a version number, so browsers fetch updated CSS/JS after a deploy."""
        try:
            version = int(os.path.getmtime(os.path.join(app.static_folder, filename)))
        except OSError:
            version = 0
        return url_for("static", filename=filename, v=version)

    # globals are visible inside imported macros too
    app.jinja_env.globals.update(icon=helpers.icon, csrf_field=helpers.csrf_field, csrf_token=helpers.csrf_token,
                                 static_url=static_url)

    @app.context_processor
    def inject():
        role = g.user["role"] if getattr(g, "user", None) else None
        return {
            "institute": app.config["INSTITUTE"],
            "today": date.today(),
            "base_url": (app.config["BASE_URL"] or request.host_url.rstrip("/")) + "/",
            "min_password": app.config["MIN_PASSWORD"],
            "nav": helpers.NAV.get(role, []),
            "role_label": helpers.ROLE_LABEL.get(role, ""),
            "nav_counts": helpers.nav_counts() if role else {},
        }

    @app.after_request
    def security_headers(resp):
        h = resp.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "SAMEORIGIN")
        h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.is_secure:
            h.setdefault("Strict-Transport-Security", "max-age=31536000")
        # Signed-in pages hold personal data: don't let shared lab computers show them from cache after sign-out.
        if getattr(g, "user", None) and resp.mimetype == "text/html":
            h["Cache-Control"] = "no-store"
        return resp

    @app.route("/")
    def index():
        if g.user:
            return redirect(helpers.home_for(g.user["role"]))
        return redirect(url_for("auth.login"))

    @app.route("/healthz")
    def healthz():
        database.scalar("SELECT 1")
        return jsonify(status="ok")

    def error_page(code, title, message):
        return render_template("error.html", code=code, title=title, message=message), code

    @app.errorhandler(400)
    def bad_request(e):
        return error_page(400, "Request could not be processed", getattr(e, "description", ""))

    @app.errorhandler(403)
    def forbidden(_e):
        return error_page(403, "Access denied", "Your account does not have access to this page.")

    @app.errorhandler(404)
    def not_found(_e):
        return error_page(404, "Page not found", "The page you were looking for does not exist or was removed.")

    @app.errorhandler(413)
    def too_large(_e):
        return error_page(413, "Upload too large",
                          f"One upload can be at most {app.config['MAX_UPLOAD_MB']} MB in total. "
                          "Try fewer or shorter videos at a time.")

    @app.errorhandler(500)
    def server_error(_e):
        return error_page(500, "Something went wrong",
                          "The error has been logged. Please try again, or contact the office if it keeps happening.")

    database.ensure_db(app)
    _startup_warnings(app)
    return app


def _startup_warnings(app):
    c = app.config
    if not c["PRODUCTION"]:
        return
    if not c["HTTPS"]:
        app.logger.warning("FIT_HTTPS is off: login cookies are not marked secure.")


app = create_app()

if __name__ == "__main__":
    # Development server only. Use gunicorn (Linux/macOS) or waitress (Windows) in production — see DEPLOY.md.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", host="127.0.0.1", port=int(os.environ.get("PORT", 5000)))
