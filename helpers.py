"""Authentication, CSRF protection, template filters and icons."""
import secrets
from urllib.parse import urlparse
from datetime import date, datetime
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for
from markupsafe import Markup

from database import query


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
def load_user():
    g.user = g.student = g.employee = None
    uid = session.get("uid")
    if not uid:
        return
    user = query("SELECT * FROM users WHERE id = ? AND is_active = 1", (uid,), one=True)
    if user is None:
        session.clear()
        return
    g.user = user
    if user["role"] == "student":
        g.student = query("SELECT * FROM students WHERE user_id = ?", (uid,), one=True)
    elif user["role"] == "staff":
        g.employee = query("SELECT * FROM employees WHERE user_id = ?", (uid,), one=True)


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please sign in to continue.", "info")
                return redirect(url_for("auth.login", role=role, next=request.path))
            if g.user["role"] != role:
                abort(403)
            if role == "student" and g.student is None:
                abort(403)
            if role == "staff" and g.employee is None:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def home_for(role):
    return url_for(f"{role}.dashboard")


# --------------------------------------------------------------------------- #
# CSRF
# --------------------------------------------------------------------------- #
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def csrf_field():
    return Markup(f'<input type="hidden" name="csrf_token" value="{csrf_token()}">')


def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRFToken", "")
        if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
            abort(400, description="Your form expired. Please go back, reload the page and try again.")


# --------------------------------------------------------------------------- #
# Form helpers
# --------------------------------------------------------------------------- #
def back_or(default):
    """Path of the page the user came from, if it is on this site; otherwise the default."""
    ref = request.referrer
    if ref:
        parts = urlparse(ref)
        if parts.netloc == request.host and parts.path.startswith("/"):
            return parts.path + (f"?{parts.query}" if parts.query else "")
    return default


def f_str(name, default=""):
    return (request.form.get(name) or default).strip()


def f_float(name, default=0.0):
    try:
        return float(request.form.get(name, default) or default)
    except (TypeError, ValueError):
        return default


def f_int(name, default=None):
    try:
        return int(request.form.get(name, default))
    except (TypeError, ValueError):
        return default


def valid_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Grades & money
# --------------------------------------------------------------------------- #
def grade_for(pct):
    if pct is None:
        return "–"
    for cut, g_ in ((90, "A+"), (80, "A"), (70, "B+"), (60, "B"), (50, "C"), (40, "D")):
        if pct >= cut:
            return g_
    return "F"


def fmt_inr(value, decimals=2):
    try:
        value = float(value or 0)
    except (TypeError, ValueError):
        value = 0.0
    neg = value < 0
    s = f"{abs(value):.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    out = f"₹{whole}" + (f".{frac}" if decimals else "")
    return f"-{out}" if neg else out


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _words(n):
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return _ONES[n // 100] + " Hundred" + (" " + _words(n % 100) if n % 100 else "")
    for size, label in ((10 ** 7, "Crore"), (10 ** 5, "Lakh"), (1000, "Thousand")):
        if n >= size:
            return _words(n // size) + f" {label}" + (" " + _words(n % size) if n % size else "")
    return ""


def amount_in_words(value):
    value = round(float(value or 0), 2)
    rupees = int(value)
    paise = int(round((value - rupees) * 100))
    text = "Rupees " + (_words(rupees) if rupees else "Zero")
    if paise:
        text += f" and {_words(paise)} Paise"
    return text + " Only"


def fmt_date(value, fmt="%d %b %Y"):
    if not value:
        return "–"
    if isinstance(value, (date, datetime)):
        return value.strftime(fmt)
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value)[:19], pattern).strftime(fmt)
        except ValueError:
            continue
    return str(value)


# --------------------------------------------------------------------------- #
# Icons (Lucide-style, inline SVG so the portal works offline)
# --------------------------------------------------------------------------- #
_ICONS = {
    "home": '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 22V12h6v10"/>',
    "calendar": '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/><path d="m9 16 2 2 4-4"/>',
    "book": '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
    "clipboard": '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 14 2 2 4-4"/>',
    "bulb": '<path d="M9 18h6M10 22h4"/><path d="M15.09 14c.18-.98.65-1.74 1.41-2.5A4.65 4.65 0 0 0 18 8 6 6 0 0 0 6 8c0 1 .23 2.23 1.5 3.5A4.61 4.61 0 0 1 8.91 14"/>',
    "chart": '<path d="M18 20V10M12 20V4M6 20v-6"/>',
    "wallet": '<path d="M21 12V7H5a2 2 0 0 1 0-4h14v4"/><path d="M3 5v14a2 2 0 0 0 2 2h16v-5"/><path d="M18 12a2 2 0 0 0 0 4h4v-4Z"/>',
    "card": '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20"/>',
    "award": '<circle cx="12" cy="8" r="6"/><path d="M15.48 12.89 17 22l-5-3-5 3 1.52-9.11"/>',
    "users": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
    "user": '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    "cap": '<path d="M22 10 12 5 2 10l10 5 10-5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/>',
    "briefcase": '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
    "receipt": '<path d="M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z"/><path d="M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8M12 17.5v-11"/>',
    "file": '<path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><path d="M14 2v6h6M16 13H8M16 17H8M10 9H8"/>',
    "logout": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5M21 12H9"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "x": '<path d="M18 6 6 18M6 6l12 12"/>',
    "printer": '<path d="M6 9V2h12v7"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/>',
    "clock": '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    "key": '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6M15.5 7.5l3 3L22 7l-3-3"/>',
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "trash": '<path d="M3 6h18M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
    "edit": '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    "upload": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5M12 3v12"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5M12 15V3"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "layers": '<path d="m12 2 10 5-10 5L2 7l10-5z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
    "trend": '<path d="m23 6-9.5 9.5-5-5L1 18"/><path d="M17 6h6v6"/>',
    "alert": '<circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/>',
    "eye": '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
    "inbox": '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
    "rupee": '<path d="M6 3h12M6 8h12M6 13l8.5 8M6 13h3"/><path d="M9 13c6.67 0 6.67-10 0-10"/>',
    "back": '<path d="M19 12H5M12 19l-7-7 7-7"/>',
    "bolt": '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.09-3.09a2 2 0 0 0-2.82 0L6 21"/>',
    "video": '<path d="m22 8-6 4 6 4V8Z"/><rect x="2" y="6" width="14" height="12" rx="2"/>',
    "shield-check": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    "chev": '<path d="m6 9 6 6 6-6"/>',
    "lock": '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
}


def icon(name, cls="ico", size=18):
    body = _ICONS.get(name, _ICONS["alert"])
    return Markup(
        f'<svg class="{cls}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{body}</svg>'
    )


# --------------------------------------------------------------------------- #
# Navigation per role: (endpoint, label, icon, endpoints that keep it active)
# --------------------------------------------------------------------------- #
NAV = {
    "student": [
        ("student.dashboard", "Dashboard", "home", []),
        ("student.attendance", "Attendance", "calendar", []),
        ("student.subjects", "Subjects", "book", ["student.subject_detail"]),
        ("student.assignments", "Assignments", "clipboard", []),
        ("student.today", "Today's Topics", "bulb", []),
        ("student.results", "Results", "chart", []),
        ("student.fees", "Fees", "wallet", []),
        ("student.payments", "Payments", "card", []),
        ("student.certificates", "Certificates", "award", []),
    ],
    "staff": [
        ("staff.dashboard", "Dashboard", "home", []),
        ("staff.subjects", "Manage Subjects", "layers", ["staff.subject_detail"]),
        ("staff.attendance", "Attendance", "calendar", []),
        ("staff.topics", "Today's Teaching", "bulb", []),
        ("staff.certificates", "Certificates", "award", []),
    ],
    "admin": [
        ("admin.dashboard", "Dashboard", "home", []),
        ("admin.payments", "Payments ERP", "rupee", ["admin.fees"]),
        ("admin.invoices", "Invoices", "file", ["admin.invoice_new", "admin.invoice_view"]),
        ("admin.employees", "Employees", "briefcase", ["admin.employee_form"]),
        ("admin.students", "Students", "cap", ["admin.student_form"]),
        ("admin.results", "Results", "chart", []),
        ("admin.attendance", "Attendance", "calendar", []),
    ],
}

ROLE_LABEL = {"student": "Student", "staff": "Staff", "admin": "Administrator"}


def nav_counts():
    """Small badges in the sidebar for things waiting on the signed-in user."""
    from database import scalar
    if not getattr(g, "user", None):
        return {}
    role = g.user["role"]
    if role == "admin":
        return {"admin.payments": scalar("SELECT COUNT(*) FROM payments WHERE status = 'Pending'")}
    if role == "staff" and g.employee:
        return {"staff.subjects": scalar(
            """SELECT COUNT(*) FROM submissions sm JOIN assignments a ON a.id = sm.assignment_id
               JOIN subjects s ON s.id = a.subject_id WHERE s.staff_id = ? AND sm.marks IS NULL""", (g.employee["id"],))}
    if role == "student" and g.student:
        return {"student.assignments": scalar(
            """SELECT COUNT(*) FROM assignments a JOIN subjects s ON s.id = a.subject_id
               WHERE s.class_name = ? AND a.due_date >= date('now', 'localtime')
                 AND NOT EXISTS (SELECT 1 FROM submissions sm WHERE sm.assignment_id = a.id AND sm.student_id = ?)""",
            (g.student["class_name"], g.student["id"]))}
    return {}
