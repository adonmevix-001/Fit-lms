from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database import execute, query, scalar
from helpers import f_str, home_for, login_required

bp = Blueprint("auth", __name__)

ROLES = ("student", "staff", "admin")


def _safe_next(target):
    return target if target and target.startswith("/") and not target.startswith("//") else None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(home_for(g.user["role"]))

    role = request.values.get("role", "student")
    if role not in ROLES:
        role = "student"

    if request.method == "POST":
        username = f_str("username")
        password = request.form.get("password", "")
        cfg = current_app.config
        key = f"{request.remote_addr}|{username.lower()}"
        recent = scalar("SELECT COUNT(*) FROM login_attempts WHERE key = ? AND at > datetime('now', 'localtime', ?)",
                        (key, f"-{cfg['LOGIN_LOCK_MINUTES']} minutes"))
        if recent >= cfg["LOGIN_MAX_ATTEMPTS"]:
            current_app.logger.warning("Sign-in locked for %s after repeated failures", key)
            flash(f"Too many wrong attempts. Please wait {cfg['LOGIN_LOCK_MINUTES']} minutes and try again.", "error")
            return render_template("login.html", role=role, next=request.values.get("next", "")), 429
        user = query("SELECT * FROM users WHERE lower(username) = lower(?)", (username,), one=True)
        if user is None or not check_password_hash(user["password_hash"], password):
            execute("INSERT INTO login_attempts (key) VALUES (?)", (key,))
            execute("DELETE FROM login_attempts WHERE at < datetime('now', 'localtime', '-1 day')")
            left = cfg["LOGIN_MAX_ATTEMPTS"] - recent - 1
            flash("Incorrect username or password." + (f" {left} attempt{'s' if left != 1 else ''} left before a short lock." if left <= 2 else ""), "error")
        elif not user["is_active"]:
            flash("This account is disabled. Please contact the office.", "error")
        elif user["role"] != role:
            label = {"student": "Student", "staff": "Staff", "admin": "Admin"}[user["role"]]
            flash(f"This is a {label} account. Choose the {label} tab to sign in.", "error")
        else:
            execute("DELETE FROM login_attempts WHERE key = ?", (key,))
            session.clear()
            session["uid"] = user["id"]
            session.permanent = True
            current_app.logger.info("Sign-in: %s (%s) from %s", user["username"], user["role"], request.remote_addr)
            return redirect(_safe_next(request.form.get("next")) or home_for(user["role"]))

    return render_template("login.html", role=role, next=request.values.get("next", ""))


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@bp.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current = request.form.get("current", "")
        new = request.form.get("new", "")
        confirm = request.form.get("confirm", "")
        if not check_password_hash(g.user["password_hash"], current):
            flash("Your current password is incorrect.", "error")
        elif len(new) < current_app.config["MIN_PASSWORD"]:
            flash(f"Choose a new password with at least {current_app.config['MIN_PASSWORD']} characters.", "error")
        elif new == current:
            flash("The new password must be different from the current one.", "error")
        elif new != confirm:
            flash("The new passwords do not match.", "error")
        else:
            execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), g.user["id"]))
            flash("Password updated.", "success")
            return redirect(home_for(g.user["role"]))
    return render_template("password.html")
