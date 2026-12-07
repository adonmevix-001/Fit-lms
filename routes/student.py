import calendar
import os
from datetime import date, datetime, timedelta

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from database import execute, get_db, query, scalar
from helpers import back_or, f_float, f_int, f_str, role_required, valid_date
from media import media_for
from services import attendance_by_subject, fee_rows, overall_attendance, results_by_exam

bp = Blueprint("student", __name__, url_prefix="/student")

PAY_METHODS = ["UPI", "Debit / Credit Card", "Net Banking", "Bank Transfer", "Cheque"]


def _subject_or_404(subject_id):
    sub = query("""SELECT sub.*, e.name AS teacher FROM subjects sub
                   LEFT JOIN employees e ON e.id = sub.staff_id
                   WHERE sub.id = ? AND sub.class_name = ?""", (subject_id, g.student["class_name"]), one=True)
    if sub is None:
        abort(404)
    return sub


def _assignments(subject_id=None):
    args = [g.student["id"], g.student["class_name"]]
    extra = ""
    if subject_id:
        extra = "AND a.subject_id = ?"
        args.append(subject_id)
    rows = query(
        f"""SELECT a.*, sub.name AS subject, sub.code,
                   sm.id AS sub_id, sm.answer, sm.file_name, sm.submitted_at, sm.marks, sm.feedback
            FROM assignments a
            JOIN subjects sub ON sub.id = a.subject_id
            LEFT JOIN submissions sm ON sm.assignment_id = a.id AND sm.student_id = ?
            WHERE sub.class_name = ? {extra}
            ORDER BY a.due_date DESC""",
        args,
    )
    today = date.today().isoformat()
    out = []
    for r in rows:
        d = dict(r)
        if d["marks"] is not None:
            d["state"] = "Graded"
        elif d["sub_id"]:
            d["state"] = "Submitted"
        elif d["due_date"] < today:
            d["state"] = "Overdue"
        else:
            d["state"] = "Pending"
        out.append(d)
    return out


@bp.route("/")
@role_required("student")
def dashboard():
    sid, cls = g.student["id"], g.student["class_name"]
    fees = fee_rows(sid)
    due_total = sum(f["balance"] for f in fees)
    paid_total = sum(f["paid"] for f in fees)
    upcoming = [a for a in _assignments() if a["state"] == "Pending"][:4]
    topics = query("""SELECT t.*, sub.name AS subject, e.name AS teacher FROM class_topics t
                      JOIN subjects sub ON sub.id = t.subject_id
                      LEFT JOIN employees e ON e.id = t.staff_id
                      WHERE sub.class_name = ? AND t.date = ? ORDER BY t.created_at""",
                   (cls, date.today().isoformat()))
    exams = results_by_exam(sid)
    next_fee = next((f for f in fees if f["balance"] > 0), None)
    return render_template("student/dashboard.html", attendance=overall_attendance(sid), due_total=due_total,
                           media=media_for(t["id"] for t in topics),
                           paid_total=paid_total, upcoming=upcoming, topics=topics, exams=exams,
                           next_fee=next_fee, by_subject=attendance_by_subject(sid),
                           cert_count=scalar("SELECT COUNT(*) FROM certificates WHERE student_id = ?", (sid,)))


@bp.route("/attendance")
@role_required("student")
def attendance():
    sid = g.student["id"]
    month = request.args.get("month") or date.today().strftime("%Y-%m")
    try:
        first = datetime.strptime(month + "-01", "%Y-%m-%d").date()
    except ValueError:
        first = date.today().replace(day=1)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    records = query("""SELECT a.*, sub.name AS subject FROM attendance a
                       JOIN subjects sub ON sub.id = a.subject_id
                       WHERE a.student_id = ? AND a.date BETWEEN ? AND ?
                       ORDER BY a.date DESC, sub.name""", (sid, first.isoformat(), last.isoformat()))
    # day-level status for the calendar
    days = {}
    for r in records:
        cur = days.get(r["date"])
        rank = {"Absent": 3, "Late": 2, "Present": 1}
        if cur is None or rank[r["status"]] > rank[cur]:
            days[r["date"]] = r["status"]
    weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(first.year, first.month)
    prev_m = (first - timedelta(days=1)).strftime("%Y-%m")
    next_m = (last + timedelta(days=1)).strftime("%Y-%m")
    return render_template("student/attendance.html", by_subject=attendance_by_subject(sid),
                           overall=overall_attendance(sid), records=records, days=days, weeks=weeks,
                           first=first, prev_m=prev_m, next_m=next_m)


@bp.route("/subjects")
@role_required("student")
def subjects():
    rows = query("""SELECT sub.*, e.name AS teacher,
                           (SELECT COUNT(*) FROM syllabus s WHERE s.subject_id = sub.id) AS units,
                           (SELECT COUNT(*) FROM syllabus s WHERE s.subject_id = sub.id AND s.status = 'Completed') AS done,
                           (SELECT COUNT(*) FROM assignments a WHERE a.subject_id = sub.id) AS assignments
                    FROM subjects sub LEFT JOIN employees e ON e.id = sub.staff_id
                    WHERE sub.class_name = ? ORDER BY sub.name""", (g.student["class_name"],))
    return render_template("student/subjects.html", subjects=rows)


@bp.route("/subjects/<int:subject_id>")
@role_required("student")
def subject_detail(subject_id):
    sub = _subject_or_404(subject_id)
    units = query("SELECT * FROM syllabus WHERE subject_id = ? ORDER BY unit_no", (subject_id,))
    topics = query("SELECT * FROM class_topics WHERE subject_id = ? ORDER BY date DESC, id DESC LIMIT 8", (subject_id,))
    tab = request.args.get("tab", "syllabus")
    return render_template("student/subject_detail.html", sub=sub, units=units, topics=topics,
                           media=media_for(t["id"] for t in topics),
                           assignments=_assignments(subject_id), tab=tab)


@bp.route("/assignments")
@role_required("student")
def assignments():
    return render_template("student/assignments.html", assignments=_assignments())


@bp.route("/assignments/<int:assignment_id>/submit", methods=["POST"])
@role_required("student")
def submit_assignment(assignment_id):
    a = query("""SELECT a.* FROM assignments a JOIN subjects sub ON sub.id = a.subject_id
                 WHERE a.id = ? AND sub.class_name = ?""", (assignment_id, g.student["class_name"]), one=True)
    if a is None:
        abort(404)
    existing = query("SELECT * FROM submissions WHERE assignment_id = ? AND student_id = ?",
                     (assignment_id, g.student["id"]), one=True)
    if existing and existing["marks"] is not None:
        flash("This assignment has already been graded and can't be changed.", "error")
        return redirect(back_or(url_for(".assignments")))

    answer = f_str("answer")
    upload = request.files.get("file")
    file_name = existing["file_name"] if existing else None
    if upload and upload.filename:
        ext = upload.filename.rsplit(".", 1)[-1].lower() if "." in upload.filename else ""
        if ext not in current_app.config["ALLOWED_UPLOADS"]:
            flash("That file type isn't allowed. Use PDF, Word, PowerPoint, ZIP, images or code files.", "error")
            return redirect(back_or(url_for(".assignments")))
        upload.stream.seek(0, os.SEEK_END)
        too_big = upload.stream.tell() > current_app.config["ASSIGNMENT_MAX_MB"] * 1024 * 1024
        upload.stream.seek(0)
        if too_big:
            flash(f"Assignment files must be {current_app.config['ASSIGNMENT_MAX_MB']} MB or smaller.", "error")
            return redirect(back_or(url_for(".assignments")))
        file_name = f"a{assignment_id}_s{g.student['id']}_{secure_filename(upload.filename)}"
        upload.save(os.path.join(current_app.config["UPLOAD_FOLDER"], file_name))
    if not answer and not file_name:
        flash("Write an answer or attach a file before submitting.", "error")
        return redirect(back_or(url_for(".assignments")))

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if existing:
        execute("UPDATE submissions SET answer = ?, file_name = ?, submitted_at = ? WHERE id = ?",
                (answer, file_name, now, existing["id"]))
        flash("Submission updated.", "success")
    else:
        execute("INSERT INTO submissions (assignment_id, student_id, answer, file_name, submitted_at) VALUES (?,?,?,?,?)",
                (assignment_id, g.student["id"], answer, file_name, now))
        flash("Assignment submitted." + (" It was submitted after the due date." if a["due_date"] < date.today().isoformat() else ""), "success")
    return redirect(back_or(url_for(".assignments")))


@bp.route("/today")
@role_required("student")
def today():
    day = valid_date(request.args.get("date")) or date.today().isoformat()
    d = date.fromisoformat(day)
    topics = query("""SELECT t.*, sub.name AS subject, sub.code, e.name AS teacher FROM class_topics t
                      JOIN subjects sub ON sub.id = t.subject_id
                      LEFT JOIN employees e ON e.id = t.staff_id
                      WHERE sub.class_name = ? AND t.date = ? ORDER BY t.created_at DESC, t.id DESC""",
                   (g.student["class_name"], day))
    recent = query("""SELECT t.date, COUNT(*) AS n FROM class_topics t JOIN subjects sub ON sub.id = t.subject_id
                      WHERE sub.class_name = ? AND t.date <= ? GROUP BY t.date ORDER BY t.date DESC LIMIT 7""",
                   (g.student["class_name"], date.today().isoformat()))
    return render_template("student/today.html", topics=topics, day=d, recent=recent, media=media_for(t["id"] for t in topics),
                           prev_day=(d - timedelta(days=1)).isoformat(), next_day=(d + timedelta(days=1)).isoformat())


@bp.route("/results")
@role_required("student")
def results():
    return render_template("student/results.html", exams=results_by_exam(g.student["id"]))


@bp.route("/fees")
@role_required("student")
def fees():
    rows = fee_rows(g.student["id"])
    receipts = query("""SELECT p.*, f.title AS fee_title FROM payments p LEFT JOIN fees f ON f.id = p.fee_id
                        WHERE p.student_id = ? AND p.status = 'Verified' ORDER BY p.paid_on DESC, p.id DESC""",
                     (g.student["id"],))
    tab = request.args.get("tab", "pending")
    return render_template("student/fees.html", fees=rows, receipts=receipts, tab=tab,
                           total=sum(f["amount"] for f in rows), paid=sum(f["paid"] for f in rows),
                           balance=sum(f["balance"] for f in rows))


@bp.route("/payments", methods=["GET", "POST"])
@role_required("student")
def payments():
    rows = fee_rows(g.student["id"])
    payable = [f for f in rows if f["balance"] - f["pending_amt"] > 0]
    if request.method == "POST":
        fee_id = f_int("fee_id")
        fee = next((f for f in payable if f["id"] == fee_id), None)
        amount = round(f_float("amount"), 2)
        method = f_str("method")
        ref = f_str("reference")
        paid_on = valid_date(f_str("paid_on")) or date.today().isoformat()
        if fee is None:
            flash("Choose a fee that still has a balance.", "error")
        elif amount <= 0 or amount > fee["balance"] - fee["pending_amt"] + 0.001:
            flash(f"Enter an amount between ₹1 and the remaining balance.", "error")
        elif method not in PAY_METHODS:
            flash("Choose a payment method.", "error")
        elif not ref:
            flash("Enter the transaction / UTR / cheque number so the office can verify it.", "error")
        elif paid_on > date.today().isoformat():
            flash("The payment date can't be in the future.", "error")
        else:
            execute("""INSERT INTO payments (student_id, fee_id, amount, method, reference, paid_on, status, note)
                       VALUES (?,?,?,?,?,?, 'Pending', ?)""",
                    (g.student["id"], fee_id, amount, method, ref, paid_on, f_str("note")))
            flash("Payment submitted. Your receipt will be ready once the accounts office verifies it.", "success")
            return redirect(url_for(".payments"))
    history = query("""SELECT p.*, f.title AS fee_title FROM payments p LEFT JOIN fees f ON f.id = p.fee_id
                       WHERE p.student_id = ? ORDER BY p.created_at DESC, p.id DESC""", (g.student["id"],))
    return render_template("student/payments.html", payable=payable, history=history, methods=PAY_METHODS,
                           selected=request.args.get("fee", type=int))


@bp.route("/certificates")
@role_required("student")
def certificates():
    rows = query("""SELECT c.*, e.name AS issuer FROM certificates c LEFT JOIN employees e ON e.id = c.issued_by
                    WHERE c.student_id = ? ORDER BY c.issue_date DESC""", (g.student["id"],))
    return render_template("student/certificates.html", certs=rows)
