"""SQLite access, schema creation and maintenance commands."""
import os
import secrets
import sqlite3
import tempfile
import zipfile
from datetime import date, datetime

import click
from flask import current_app, g
from werkzeug.security import check_password_hash, generate_password_hash


# --------------------------------------------------------------------------- #
# Connection helpers
# --------------------------------------------------------------------------- #
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], detect_types=sqlite3.PARSE_DECLTYPES, timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA busy_timeout = 15000")
        g.db.execute("PRAGMA synchronous = NORMAL")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    cur.close()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def scalar(sql, args=(), default=0):
    row = get_db().execute(sql, args).fetchone()
    if row is None or row[0] is None:
        return default
    return row[0]


# --------------------------------------------------------------------------- #
# Numbering
# --------------------------------------------------------------------------- #
def assign_receipt_no(db, payment_id):
    no = f"RCPT-{date.today().year}-{payment_id:05d}"
    db.execute("UPDATE payments SET receipt_no = ? WHERE id = ?", (no, payment_id))
    return no


def _next_number(db, table, column, prefix, width):
    n = db.execute(f"SELECT COALESCE(MAX(id), 0) + 1 FROM {table}").fetchone()[0]
    while True:
        candidate = f"{prefix}-{date.today().year}-{n:0{width}d}"
        if not db.execute(f"SELECT 1 FROM {table} WHERE {column} = ?", (candidate,)).fetchone():
            return candidate
        n += 1


def next_invoice_no(db):
    return _next_number(db, "invoices", "invoice_no", "INV", 4)


def next_cert_no(db):
    return _next_number(db, "certificates", "cert_no", "FIT-CERT", 4)


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
def init_db():
    path = current_app.config["DATABASE"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    db = get_db()
    db.execute("PRAGMA journal_mode = WAL")  # lets several web workers read while one writes
    with current_app.open_resource("schema.sql") as f:
        db.executescript(f.read().decode("utf8"))
    db.commit()


def create_admin(username="admin", password=None, full_name="Portal Administrator"):
    """Create the admin account, or reset its password if it exists. Returns the password used."""
    password = password or secrets.token_urlsafe(9)
    db = get_db()
    row = db.execute("SELECT id FROM users WHERE lower(username) = lower(?)", (username,)).fetchone()
    if row:
        db.execute("UPDATE users SET password_hash = ?, role = 'admin', is_active = 1 WHERE id = ?",
                   (generate_password_hash(password), row["id"]))
    else:
        db.execute("INSERT INTO users (username, password_hash, role, full_name) VALUES (?,?,?,?)",
                   (username, generate_password_hash(password), "admin", full_name))
    db.commit()
    return password


def ensure_db(app):
    """First run: create an empty database with one admin account.
    Later runs: add any new tables, keeping existing data."""
    with app.app_context():
        if not os.path.exists(app.config["DATABASE"]):
            init_db()
            given = app.config["ADMIN_PASSWORD"]
            password = create_admin(password=given or None)
            app.logger.warning("Created a new database at %s with admin account 'admin'.", app.config["DATABASE"])
            if not given:
                app.logger.warning("Generated admin password (shown once, change it after signing in): %s", password)
        else:
            init_db()  # every statement is CREATE ... IF NOT EXISTS, so this only adds what's missing


def backup(app, keep=14):
    """Zip a consistent copy of the database plus all uploads into the backups folder."""
    folder = app.config["BACKUP_FOLDER"]
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = os.path.join(folder, f"fit-backup-{stamp}.zip")
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = os.path.join(tmp, "fit_portal.db")
        src = sqlite3.connect(app.config["DATABASE"], timeout=30)
        dst = sqlite3.connect(snapshot)
        with dst:
            src.backup(dst)  # safe while the portal is running
        src.close()
        dst.close()
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snapshot, "fit_portal.db")
            uploads = app.config["UPLOAD_FOLDER"]
            for root, _dirs, files in os.walk(uploads):
                for name in files:
                    if name == ".gitkeep":
                        continue
                    full = os.path.join(root, name)
                    z.write(full, os.path.join("uploads", os.path.relpath(full, uploads)))
    old = sorted(f for f in os.listdir(folder) if f.startswith("fit-backup-") and f.endswith(".zip"))
    for name in old[:-keep] if keep > 0 else []:
        os.remove(os.path.join(folder, name))
    return target


def register(app):
    app.teardown_appcontext(close_db)

    @app.cli.command("init-db")
    @click.option("--empty", is_flag=True, hidden=True)  # older spelling; the database is always created empty
    @click.confirmation_option(prompt="This deletes ALL portal data and starts again. Continue?")
    def init_db_command(empty):
        """Delete the database and create it again with one admin account."""
        path = app.config["DATABASE"]
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(path + suffix):
                os.remove(path + suffix)
        init_db()
        password = create_admin(password=app.config["ADMIN_PASSWORD"] or None)
        click.echo(f"Created an empty database. Sign in as admin / {password} and change the password.")

    @app.cli.command("create-admin")
    @click.option("--username", default="admin", show_default=True)
    @click.option("--password", default=None, help="Leave out to generate a strong random password.")
    def create_admin_command(username, password):
        """Create an admin account, or reset its password."""
        if password and len(password) < app.config["MIN_PASSWORD"]:
            raise click.BadParameter(f"Use at least {app.config['MIN_PASSWORD']} characters.")
        used = create_admin(username, password)
        click.echo(f"Admin '{username}' is ready. Password: {used}")

    @app.cli.command("backup")
    @click.option("--keep", default=14, show_default=True, help="How many backup files to keep.")
    def backup_command(keep):
        """Back up the database and uploads to a zip file."""
        path = backup(app, keep)
        click.echo(f"Backup written to {path} ({os.path.getsize(path) / 1048576:.1f} MB)")

    @app.cli.command("check")
    def check_command():
        """Show whether the portal is ready for production."""
        c = app.config
        ok, warn = "  OK  ", "  !!  "
        lines = []

        def line(good, text):
            lines.append((ok if good else warn) + text)

        line(c["PRODUCTION"], f"Mode: {c['ENV']}" + ("" if c["PRODUCTION"] else "  (set FIT_ENV=production on the server)"))
        line(True, f"Database: {c['DATABASE']}")
        for label, folder in (("Uploads", c["UPLOAD_FOLDER"]), ("Backups", c["BACKUP_FOLDER"])):
            os.makedirs(folder, exist_ok=True)
            line(os.access(folder, os.W_OK), f"{label} folder writable: {folder}")
        line(True, f"Secret key: from {c['SECRET_KEY_SOURCE']}")
        line(c["HTTPS"], "Secure cookies (HTTPS): " + ("on" if c["HTTPS"] else "off — fine locally, turn on for a public site"))
        weak = [r["username"] for r in get_db().execute("SELECT username, password_hash FROM users WHERE role='admin' AND is_active=1")
                if check_password_hash(r["password_hash"], "admin123")]
        line(not weak, "Admin passwords: " + (f"{', '.join(weak)} still use the old default password admin123 — change it" if weak else "no default passwords"))
        line(bool(c["BASE_URL"]) or not c["PRODUCTION"], f"Public address (FIT_BASE_URL): {c['BASE_URL'] or 'not set — certificate links use the address in the browser'}")
        line(True, f"Server time: {datetime.now().strftime('%d %b %Y %H:%M')} ({os.environ.get('TZ', 'system')})")
        click.echo("\n".join(lines))
        click.echo("\nAll good." if not any(l.startswith(warn) for l in lines) else "\nFix the lines marked !! before going live.")
