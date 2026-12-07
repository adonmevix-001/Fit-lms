"""Printable documents (receipt, invoice, certificate), certificate verification and upload downloads."""
import os

from flask import Blueprint, abort, current_app, g, render_template, request, send_from_directory

from database import query
from helpers import login_required
from services import invoice_with_totals

bp = Blueprint("documents", __name__)


@bp.route("/receipt/<int:payment_id>")
@login_required
def receipt(payment_id):
    p = query("""SELECT p.*, f.title AS fee_title, f.amount AS fee_amount, st.roll_no, st.class_name, st.program,
                        u.full_name, r.full_name AS receiver
                 FROM payments p JOIN students st ON st.id = p.student_id JOIN users u ON u.id = st.user_id
                 LEFT JOIN fees f ON f.id = p.fee_id LEFT JOIN users r ON r.id = p.received_by
                 WHERE p.id = ? AND p.status = 'Verified'""", (payment_id,), one=True)
    if p is None:
        abort(404)
    if g.user["role"] == "student" and (g.student is None or g.student["id"] != p["student_id"]):
        abort(403)
    if g.user["role"] == "staff":
        abort(403)
    balance = None
    if p["fee_id"]:
        paid_to_date = query("""SELECT COALESCE(SUM(amount), 0) AS s FROM payments
                                WHERE fee_id = ? AND status = 'Verified' AND id <= ?""", (p["fee_id"], p["id"]), one=True)["s"]
        balance = max(p["fee_amount"] - paid_to_date, 0)
    return render_template("print/receipt.html", p=p, balance=balance)


@bp.route("/invoice/<int:invoice_id>/print")
@login_required
def invoice(invoice_id):
    data = invoice_with_totals(invoice_id)
    if data is None:
        abort(404)
    inv = data["inv"]
    allowed = g.user["role"] == "admin" or (g.user["role"] == "student" and g.student and inv["student_id"] == g.student["id"])
    if not allowed:
        abort(403)
    return render_template("print/invoice.html", **data)


def _certificate(where, arg):
    return query(f"""SELECT c.*, u.full_name, st.roll_no, st.class_name, e.name AS issuer, e.designation AS issuer_title
                     FROM certificates c JOIN students st ON st.id = c.student_id JOIN users u ON u.id = st.user_id
                     LEFT JOIN employees e ON e.id = c.issued_by WHERE {where}""", (arg,), one=True)


@bp.route("/certificate/<int:cert_id>")
@login_required
def certificate(cert_id):
    c = _certificate("c.id = ?", cert_id)
    if c is None:
        abort(404)
    if g.user["role"] == "student" and (g.student is None or g.student["id"] != c["student_id"]):
        abort(403)
    return render_template("print/certificate.html", c=c)


@bp.route("/verify/<cert_no>")
def verify(cert_no):
    return render_template("print/verify.html", c=_certificate("c.cert_no = ?", cert_no.strip().upper()), cert_no=cert_no)


@bp.route("/uploads/<path:name>")
@login_required
def upload(name):
    sm = query("""SELECT sm.*, sub.staff_id FROM submissions sm JOIN assignments a ON a.id = sm.assignment_id
                  JOIN subjects sub ON sub.id = a.subject_id WHERE sm.file_name = ?""", (name,), one=True)
    if sm is None:
        abort(404)
    role = g.user["role"]
    ok = (role == "admin"
          or (role == "student" and g.student and g.student["id"] == sm["student_id"])
          or (role == "staff" and g.employee and g.employee["id"] == sm["staff_id"]))
    if not ok:
        abort(403)
    folder = current_app.config["UPLOAD_FOLDER"]
    if not os.path.exists(os.path.join(folder, name)):
        abort(404)
    return send_from_directory(folder, name, as_attachment=True)


@bp.route("/media/<int:media_id>")
@login_required
def media(media_id):
    m = query("""SELECT m.*, sub.class_name, sub.staff_id FROM topic_media m
                 JOIN class_topics t ON t.id = m.topic_id JOIN subjects sub ON sub.id = t.subject_id
                 WHERE m.id = ?""", (media_id,), one=True)
    if m is None:
        abort(404)
    role = g.user["role"]
    ok = (role == "admin"
          or (role == "student" and g.student and g.student["class_name"] == m["class_name"])
          or (role == "staff" and g.employee and g.employee["id"] == m["staff_id"]))
    if not ok:
        abort(403)
    folder = os.path.join(current_app.config["UPLOAD_FOLDER"], "topics")
    if not os.path.exists(os.path.join(folder, m["file_name"])):
        abort(404)
    download = request.args.get("download") == "1"
    return send_from_directory(folder, m["file_name"], conditional=True, max_age=3600,
                               as_attachment=download, download_name=m["original_name"] or m["file_name"])
