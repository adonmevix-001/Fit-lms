from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from database import execute, get_db, next_cert_no, query, scalar
from helpers import f_float, f_int, f_str, role_required, valid_date
from media import ACCEPT as MEDIA_ACCEPT, delete_media_files, media_for, save_topic_media
from services import class_names

bp = Blueprint("staff", __name__, url_prefix="/staff")

UNIT_STATUSES = ["Upcoming", "In Progress", "Completed"]
CERT_TITLES = ["Certificate of Completion", "Certificate of Achievement", "Certificate of Excellence",
               "Certificate of Participation", "Certificate of Merit"]


def _my_subject(subject_id):
    sub = query("SELECT * FROM subjects WHERE id = ? AND staff_id = ?", (subject_id, g.employee["id"]), one=True)
    if sub is None:
        abort(404)
    return sub


def _my_subjects():
    return query("""SELECT sub.*,
                           (SELECT COUNT(*) FROM students st WHERE st.class_name = sub.class_name) AS students,
                           (SELECT COUNT(*) FROM syllabus s WHERE s.subject_id = sub.id) AS units,
                           (SELECT COUNT(*) FROM syllabus s WHERE s.subject_id = sub.id AND s.status = 'Completed') AS done,
                           (SELECT COUNT(*) FROM assignments a WHERE a.subject_id = sub.id) AS assignments
                    FROM subjects sub WHERE sub.staff_id = ? ORDER BY length(sub.class_name), sub.class_name, sub.name""", (g.employee["id"],))


def _go(url):
    """Normal redirect, or JSON for the upload-progress script (flash messages survive either way)."""
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify(redirect=url)
    return redirect(url)


def _back(subject_id, tab):
    return redirect(url_for(".subject_detail", subject_id=subject_id, tab=tab))


@bp.route("/")
@role_required("staff")
def dashboard():
    emp = g.employee["id"]
    today = date.today().isoformat()
    subjects = _my_subjects()
    taught = query("""SELECT t.*, sub.name AS subject, sub.class_name FROM class_topics t
                      JOIN subjects sub ON sub.id = t.subject_id
                      WHERE sub.staff_id = ? AND t.date = ? ORDER BY t.created_at""", (emp, today))
    marked = {r["subject_id"] for r in query("""SELECT DISTINCT a.subject_id FROM attendance a
                                                JOIN subjects sub ON sub.id = a.subject_id
                                                WHERE sub.staff_id = ? AND a.date = ?""", (emp, today))}
    to_grade = scalar("""SELECT COUNT(*) FROM submissions sm JOIN assignments a ON a.id = sm.assignment_id
                         JOIN subjects sub ON sub.id = a.subject_id
                         WHERE sub.staff_id = ? AND sm.marks IS NULL""", (emp,))
    certs = scalar("SELECT COUNT(*) FROM certificates WHERE issued_by = ?", (emp,))
    return render_template("staff/dashboard.html", subjects=subjects, taught=taught, marked=marked,
                           to_grade=to_grade, certs=certs)


# ----------------------------------------------------------------- subjects
@bp.route("/subjects", methods=["GET", "POST"])
@role_required("staff")
def subjects():
    if request.method == "POST":
        code, name, cls = f_str("code").upper(), f_str("name"), f_str("class_name")
        if not (code and name and cls):
            flash("Code, name and class are required.", "error")
        elif query("SELECT 1 FROM subjects WHERE code = ? AND class_name = ?", (code, cls), one=True):
            flash(f"{code} already exists for {cls}.", "error")
        else:
            sid = execute("INSERT INTO subjects (code, name, class_name, staff_id, description) VALUES (?,?,?,?,?)",
                          (code, name, cls, g.employee["id"], f_str("description")))
            flash(f"Subject {name} added. Add its syllabus units next.", "success")
            return redirect(url_for(".subject_detail", subject_id=sid))
    return render_template("staff/subjects.html", subjects=_my_subjects(), classes=class_names())


@bp.route("/subjects/<int:subject_id>")
@role_required("staff")
def subject_detail(subject_id):
    sub = _my_subject(subject_id)
    units = query("SELECT * FROM syllabus WHERE subject_id = ? ORDER BY unit_no", (subject_id,))
    assignments = query("""SELECT a.*,
                                  (SELECT COUNT(*) FROM submissions sm WHERE sm.assignment_id = a.id) AS submitted,
                                  (SELECT COUNT(*) FROM submissions sm WHERE sm.assignment_id = a.id AND sm.marks IS NULL) AS ungraded
                           FROM assignments a WHERE a.subject_id = ? ORDER BY a.due_date DESC""", (subject_id,))
    submissions = query("""SELECT sm.*, a.title, a.max_marks, st.roll_no, u.full_name
                           FROM submissions sm JOIN assignments a ON a.id = sm.assignment_id
                           JOIN students st ON st.id = sm.student_id JOIN users u ON u.id = st.user_id
                           WHERE a.subject_id = ? ORDER BY (sm.marks IS NOT NULL), sm.submitted_at DESC""", (subject_id,))
    roster = query("""SELECT st.*, u.full_name,
                             (SELECT COUNT(*) FROM attendance a WHERE a.student_id = st.id AND a.subject_id = ?) AS total,
                             (SELECT COUNT(*) FROM attendance a WHERE a.student_id = st.id AND a.subject_id = ? AND a.status != 'Absent') AS attended
                      FROM students st JOIN users u ON u.id = st.user_id
                      WHERE st.class_name = ? ORDER BY st.roll_no""", (subject_id, subject_id, sub["class_name"]))
    return render_template("staff/subject_detail.html", sub=sub, units=units, assignments=assignments,
                           submissions=submissions, roster=roster, tab=request.args.get("tab", "syllabus"),
                           statuses=UNIT_STATUSES, classes=class_names(),
                           default_due=(date.today() + timedelta(days=7)).isoformat())


@bp.route("/subjects/<int:subject_id>/edit", methods=["POST"])
@role_required("staff")
def subject_edit(subject_id):
    _my_subject(subject_id)
    name = f_str("name")
    if not name:
        flash("Subject name can't be empty.", "error")
    else:
        execute("UPDATE subjects SET name = ?, description = ? WHERE id = ?", (name, f_str("description"), subject_id))
        flash("Subject updated.", "success")
    return _back(subject_id, "settings")


@bp.route("/subjects/<int:subject_id>/delete", methods=["POST"])
@role_required("staff")
def subject_delete(subject_id):
    sub = _my_subject(subject_id)
    used = scalar("SELECT (SELECT COUNT(*) FROM attendance WHERE subject_id = ?) + (SELECT COUNT(*) FROM results WHERE subject_id = ?)",
                  (subject_id, subject_id))
    if used:
        flash("This subject already has attendance or results, so it can't be deleted.", "error")
        return _back(subject_id, "settings")
    files = query("""SELECT m.* FROM topic_media m JOIN class_topics t ON t.id = m.topic_id
                     WHERE t.subject_id = ?""", (subject_id,))
    execute("DELETE FROM subjects WHERE id = ?", (subject_id,))
    delete_media_files(files)
    flash(f"{sub['name']} deleted.", "success")
    return redirect(url_for(".subjects"))


@bp.route("/subjects/<int:subject_id>/syllabus", methods=["POST"])
@role_required("staff")
def syllabus_add(subject_id):
    _my_subject(subject_id)
    title = f_str("title")
    if not title:
        flash("Give the unit a title.", "error")
    else:
        n = f_int("unit_no") or scalar("SELECT COALESCE(MAX(unit_no), 0) + 1 FROM syllabus WHERE subject_id = ?", (subject_id,))
        status = f_str("status") if f_str("status") in UNIT_STATUSES else "Upcoming"
        execute("INSERT INTO syllabus (subject_id, unit_no, title, topics, status) VALUES (?,?,?,?,?)",
                (subject_id, n, title, f_str("topics"), status))
        flash("Syllabus unit added.", "success")
    return _back(subject_id, "syllabus")


def _my_unit(unit_id):
    unit = query("""SELECT s.* FROM syllabus s JOIN subjects sub ON sub.id = s.subject_id
                    WHERE s.id = ? AND sub.staff_id = ?""", (unit_id, g.employee["id"]), one=True)
    if unit is None:
        abort(404)
    return unit


@bp.route("/syllabus/<int:unit_id>/update", methods=["POST"])
@role_required("staff")
def syllabus_update(unit_id):
    unit = _my_unit(unit_id)
    status = f_str("status")
    if status not in UNIT_STATUSES:
        status = unit["status"]
    execute("UPDATE syllabus SET unit_no = ?, title = ?, topics = ?, status = ? WHERE id = ?",
            (f_int("unit_no") or unit["unit_no"], f_str("title") or unit["title"],
             request.form.get("topics", unit["topics"]).strip(), status, unit_id))
    flash("Unit updated.", "success")
    return _back(unit["subject_id"], "syllabus")


@bp.route("/syllabus/<int:unit_id>/delete", methods=["POST"])
@role_required("staff")
def syllabus_delete(unit_id):
    unit = _my_unit(unit_id)
    execute("DELETE FROM syllabus WHERE id = ?", (unit_id,))
    flash("Unit removed.", "success")
    return _back(unit["subject_id"], "syllabus")


@bp.route("/subjects/<int:subject_id>/assignments", methods=["POST"])
@role_required("staff")
def assignment_add(subject_id):
    _my_subject(subject_id)
    title, due = f_str("title"), valid_date(f_str("due_date"))
    if not title or not due:
        flash("Assignments need a title and a due date.", "error")
    else:
        execute("INSERT INTO assignments (subject_id, title, description, due_date, max_marks) VALUES (?,?,?,?,?)",
                (subject_id, title, f_str("description"), due, max(f_int("max_marks", 10) or 10, 1)))
        flash("Assignment published to students.", "success")
    return _back(subject_id, "assignments")


@bp.route("/assignments/<int:assignment_id>/delete", methods=["POST"])
@role_required("staff")
def assignment_delete(assignment_id):
    a = query("""SELECT a.* FROM assignments a JOIN subjects sub ON sub.id = a.subject_id
                 WHERE a.id = ? AND sub.staff_id = ?""", (assignment_id, g.employee["id"]), one=True)
    if a is None:
        abort(404)
    execute("DELETE FROM assignments WHERE id = ?", (assignment_id,))
    flash("Assignment deleted.", "success")
    return _back(a["subject_id"], "assignments")


@bp.route("/submissions/<int:submission_id>/grade", methods=["POST"])
@role_required("staff")
def grade_submission(submission_id):
    sm = query("""SELECT sm.*, a.max_marks, a.subject_id FROM submissions sm
                  JOIN assignments a ON a.id = sm.assignment_id JOIN subjects sub ON sub.id = a.subject_id
                  WHERE sm.id = ? AND sub.staff_id = ?""", (submission_id, g.employee["id"]), one=True)
    if sm is None:
        abort(404)
    marks = f_float("marks", -1)
    if marks < 0 or marks > sm["max_marks"]:
        flash(f"Marks must be between 0 and {sm['max_marks']}.", "error")
    else:
        execute("UPDATE submissions SET marks = ?, feedback = ? WHERE id = ?", (marks, f_str("feedback"), submission_id))
        flash("Marks saved.", "success")
    return _back(sm["subject_id"], "submissions")


# ----------------------------------------------------------------- attendance
@bp.route("/attendance", methods=["GET", "POST"])
@role_required("staff")
def attendance():
    subjects = _my_subjects()
    subject_id = request.values.get("subject", type=int) or (subjects[0]["id"] if subjects else None)
    day = valid_date(request.values.get("date")) or date.today().isoformat()
    sub = _my_subject(subject_id) if subject_id else None

    if request.method == "POST" and sub:
        if day > date.today().isoformat():
            flash("You can't mark attendance for a future date.", "error")
        else:
            db = get_db()
            students = query("SELECT id FROM students WHERE class_name = ?", (sub["class_name"],))
            for st in students:
                status = request.form.get(f"s{st['id']}")
                if status in ("Present", "Absent", "Late"):
                    db.execute("""INSERT INTO attendance (student_id, subject_id, date, status, marked_by)
                                  VALUES (?,?,?,?,?)
                                  ON CONFLICT(student_id, subject_id, date)
                                  DO UPDATE SET status = excluded.status, marked_by = excluded.marked_by""",
                               (st["id"], sub["id"], day, status, g.user["id"]))
            db.commit()
            flash(f"Attendance saved for {sub['name']} on {date.fromisoformat(day).strftime('%d %b %Y')}.", "success")
            return redirect(url_for(".attendance", subject=sub["id"], date=day))

    roster, history = [], []
    if sub:
        roster = query("""SELECT st.id, st.roll_no, u.full_name, a.status FROM students st
                          JOIN users u ON u.id = st.user_id
                          LEFT JOIN attendance a ON a.student_id = st.id AND a.subject_id = ? AND a.date = ?
                          WHERE st.class_name = ? ORDER BY st.roll_no""", (sub["id"], day, sub["class_name"]))
        history = query("""SELECT date, COUNT(*) AS total, SUM(status = 'Present') AS present,
                                  SUM(status = 'Late') AS late, SUM(status = 'Absent') AS absent
                           FROM attendance WHERE subject_id = ? GROUP BY date ORDER BY date DESC LIMIT 12""", (sub["id"],))
    return render_template("staff/attendance.html", subjects=subjects, sub=sub, day=day, roster=roster,
                           history=history, already=any(r["status"] for r in roster))


# ----------------------------------------------------------------- today's teaching
@bp.route("/topics", methods=["GET", "POST"])
@role_required("staff")
def topics():
    subjects = _my_subjects()
    if request.method == "POST":
        subject_id = f_int("subject_id")
        day = valid_date(f_str("date")) or date.today().isoformat()
        topic = f_str("topic")
        if not subject_id or not topic:
            flash("Pick a subject and enter the topic taught.", "error")
        else:
            _my_subject(subject_id)
            topic_id = execute("INSERT INTO class_topics (subject_id, date, topic, details, homework, staff_id) VALUES (?,?,?,?,?,?)",
                               (subject_id, day, topic, f_str("details"), f_str("homework"), g.employee["id"]))
            unit_id = f_int("unit_id")
            if unit_id:
                unit = query("SELECT * FROM syllabus WHERE id = ? AND subject_id = ?", (unit_id, subject_id), one=True)
                if unit and unit["status"] == "Upcoming":
                    execute("UPDATE syllabus SET status = 'In Progress' WHERE id = ?", (unit_id,))
            saved, problems = save_topic_media(topic_id, request.files.getlist("media"))
            extra = f" with {saved} photo/video file{'s' if saved != 1 else ''}" if saved else ""
            flash(f"Today's teaching{extra} is now visible to students.", "success")
            for p in problems:
                flash(p, "error")
            return _go(url_for(".topics"))
    logs = query("""SELECT t.*, sub.name AS subject, sub.class_name FROM class_topics t
                    JOIN subjects sub ON sub.id = t.subject_id
                    WHERE sub.staff_id = ? ORDER BY t.date DESC, t.id DESC LIMIT 30""", (g.employee["id"],))
    units = query("""SELECT s.id, s.subject_id, s.unit_no, s.title FROM syllabus s JOIN subjects sub ON sub.id = s.subject_id
                     WHERE sub.staff_id = ? ORDER BY s.subject_id, s.unit_no""", (g.employee["id"],))
    return render_template("staff/topics.html", subjects=subjects, logs=logs, units=units,
                           media=media_for(t["id"] for t in logs), accept=MEDIA_ACCEPT)


def _my_topic(topic_id):
    t = query("""SELECT t.* FROM class_topics t JOIN subjects sub ON sub.id = t.subject_id
                 WHERE t.id = ? AND sub.staff_id = ?""", (topic_id, g.employee["id"]), one=True)
    if t is None:
        abort(404)
    return t


@bp.route("/topics/<int:topic_id>/media", methods=["POST"])
@role_required("staff")
def topic_media_add(topic_id):
    _my_topic(topic_id)
    saved, problems = save_topic_media(topic_id, request.files.getlist("media"))
    if saved:
        flash(f"Added {saved} file{'s' if saved != 1 else ''}. Students can see them now.", "success")
    elif not problems:
        flash("Choose at least one photo or video.", "error")
    for p in problems:
        flash(p, "error")
    return _go(url_for(".topics") + f"#topic-{topic_id}")


@bp.route("/media/<int:media_id>/delete", methods=["POST"])
@role_required("staff")
def media_delete(media_id):
    m = query("""SELECT m.* FROM topic_media m JOIN class_topics t ON t.id = m.topic_id
                 JOIN subjects sub ON sub.id = t.subject_id WHERE m.id = ? AND sub.staff_id = ?""",
              (media_id, g.employee["id"]), one=True)
    if m is None:
        abort(404)
    execute("DELETE FROM topic_media WHERE id = ?", (media_id,))
    delete_media_files([m])
    flash(f"Removed {m['original_name'] or 'the file'}.", "success")
    return redirect(url_for(".topics") + f"#topic-{m['topic_id']}")


@bp.route("/topics/<int:topic_id>/delete", methods=["POST"])
@role_required("staff")
def topic_delete(topic_id):
    _my_topic(topic_id)
    files = query("SELECT * FROM topic_media WHERE topic_id = ?", (topic_id,))
    execute("DELETE FROM class_topics WHERE id = ?", (topic_id,))
    delete_media_files(files)
    flash("Entry removed.", "success")
    return redirect(url_for(".topics"))


# ----------------------------------------------------------------- certificates
@bp.route("/certificates", methods=["GET", "POST"])
@role_required("staff")
def certificates():
    if request.method == "POST":
        student_id = f_int("student_id")
        title, course = f_str("title"), f_str("course")
        issue = valid_date(f_str("issue_date")) or date.today().isoformat()
        if not query("SELECT 1 FROM students WHERE id = ?", (student_id,), one=True):
            flash("Choose a student.", "error")
        elif not title or not course:
            flash("Certificate title and course are required.", "error")
        else:
            db = get_db()
            no = next_cert_no(db)
            db.execute("""INSERT INTO certificates (cert_no, student_id, title, course, grade, description, issue_date, issued_by)
                          VALUES (?,?,?,?,?,?,?,?)""",
                       (no, student_id, title, course, f_str("grade"), f_str("description"), issue, g.employee["id"]))
            db.commit()
            cid = scalar("SELECT id FROM certificates WHERE cert_no = ?", (no,))
            flash(f"Certificate {no} generated. The student can now download it.", "success")
            return redirect(url_for("documents.certificate", cert_id=cid))

    my_classes = [r["class_name"] for r in query("SELECT DISTINCT class_name FROM subjects WHERE staff_id = ?", (g.employee["id"],))]
    students = query(f"""SELECT st.id, st.roll_no, st.class_name, u.full_name FROM students st JOIN users u ON u.id = st.user_id
                         {"WHERE st.class_name IN (%s)" % ",".join("?" * len(my_classes)) if my_classes else ""}
                         ORDER BY length(st.class_name), st.class_name, st.roll_no""", my_classes)
    certs = query("""SELECT c.*, u.full_name, st.roll_no, st.class_name, e.name AS issuer FROM certificates c
                     JOIN students st ON st.id = c.student_id JOIN users u ON u.id = st.user_id
                     LEFT JOIN employees e ON e.id = c.issued_by
                     ORDER BY c.issue_date DESC, c.id DESC""")
    courses = [r["name"] for r in query("SELECT DISTINCT name FROM subjects WHERE staff_id = ? ORDER BY name", (g.employee["id"],))]
    return render_template("staff/certificates.html", students=students, certs=certs, titles=CERT_TITLES, courses=courses)


@bp.route("/certificates/<int:cert_id>/delete", methods=["POST"])
@role_required("staff")
def certificate_delete(cert_id):
    c = query("SELECT * FROM certificates WHERE id = ? AND issued_by = ?", (cert_id, g.employee["id"]), one=True)
    if c is None:
        flash("You can only revoke certificates you issued.", "error")
    else:
        execute("DELETE FROM certificates WHERE id = ?", (cert_id,))
        flash(f"Certificate {c['cert_no']} revoked.", "success")
    return redirect(url_for(".certificates"))
