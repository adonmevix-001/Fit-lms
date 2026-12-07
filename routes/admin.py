import csv
import io
from datetime import date, timedelta

from flask import Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from database import assign_receipt_no, execute, get_db, next_invoice_no, query, scalar
from helpers import back_or, f_float, f_int, f_str, grade_for, role_required, valid_date
from services import class_names, fee_rows, invoice_total_sql, invoice_with_totals

bp = Blueprint("admin", __name__, url_prefix="/admin")

OFFICE_METHODS = ["Cash", "UPI", "Debit / Credit Card", "Net Banking", "Bank Transfer", "Cheque"]
EXAMS = ["Unit Test 1", "Unit Test 2", "Mid-Term", "Pre-Board", "Final", "Practical"]
EMP_STATUSES = ["Active", "On Leave", "Inactive"]


def MIN_PW():  # noqa: N802 - reads like a constant at the call sites
    return current_app.config["MIN_PASSWORD"]


# ----------------------------------------------------------------- dashboard
@bp.route("/")
@role_required("admin")
def dashboard():
    today = date.today()
    month_start = today.replace(day=1).isoformat()
    fees = fee_rows()
    outstanding = sum(f["balance"] for f in fees)
    overdue = sum(f["balance"] for f in fees if f["status"] == "Overdue")
    month_total = scalar("SELECT SUM(amount) FROM payments WHERE status = 'Verified' AND paid_on >= ?", (month_start,))
    pending = query("""SELECT p.*, u.full_name, st.roll_no, f.title AS fee_title FROM payments p
                       JOIN students st ON st.id = p.student_id JOIN users u ON u.id = st.user_id
                       LEFT JOIN fees f ON f.id = p.fee_id WHERE p.status = 'Pending' ORDER BY p.created_at""")
    recent = query("""SELECT p.*, u.full_name, st.roll_no FROM payments p
                      JOIN students st ON st.id = p.student_id JOIN users u ON u.id = st.user_id
                      WHERE p.status = 'Verified' ORDER BY p.paid_on DESC, p.id DESC LIMIT 6""")
    # last 6 months of collections
    months = []
    d = today.replace(day=1)
    for _ in range(6):
        months.insert(0, d)
        d = (d - timedelta(days=1)).replace(day=1)
    trend = []
    for m in months:
        nxt = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
        amt = scalar("SELECT SUM(amount) FROM payments WHERE status = 'Verified' AND paid_on >= ? AND paid_on < ?",
                     (m.isoformat(), nxt.isoformat()))
        trend.append({"label": m.strftime("%b"), "amount": amt})
    peak = max((t["amount"] for t in trend), default=0) or 1
    unpaid_inv = query(f"SELECT i.id, {invoice_total_sql()} AS total FROM invoices i WHERE i.status = 'Unpaid'")
    att_today = query("""SELECT COUNT(*) AS total, SUM(status != 'Absent') AS attended FROM attendance WHERE date = ?""",
                      (today.isoformat(),), one=True)
    stats = {
        "students": scalar("SELECT COUNT(*) FROM students"),
        "employees": scalar("SELECT COUNT(*) FROM employees WHERE status != 'Inactive'"),
        "month_total": month_total,
        "outstanding": outstanding,
        "overdue": overdue,
        "unpaid_invoices": len(unpaid_inv),
        "unpaid_invoice_total": sum(r["total"] for r in unpaid_inv),
        "att_pct": round(att_today["attended"] * 100 / att_today["total"]) if att_today["total"] else None,
        "staff_present": scalar("SELECT COUNT(*) FROM staff_attendance WHERE date = ? AND status IN ('Present','Half Day')", (today.isoformat(),)),
        "staff_marked": scalar("SELECT COUNT(*) FROM staff_attendance WHERE date = ?", (today.isoformat(),)),
    }
    return render_template("admin/dashboard.html", stats=stats, pending=pending, recent=recent, trend=trend, peak=peak)


# ----------------------------------------------------------------- payments ERP
@bp.route("/payments")
@role_required("admin")
def payments():
    status = request.args.get("status", "")
    method = request.args.get("method", "")
    start = valid_date(request.args.get("from"))
    end = valid_date(request.args.get("to"))
    q = request.args.get("q", "").strip()
    where, args = ["1=1"], []
    if status:
        where.append("p.status = ?"); args.append(status)
    if method:
        where.append("p.method LIKE ?"); args.append(method + "%")
    if start:
        where.append("p.paid_on >= ?"); args.append(start)
    if end:
        where.append("p.paid_on <= ?"); args.append(end)
    if q:
        where.append("(u.full_name LIKE ? OR st.roll_no LIKE ? OR p.receipt_no LIKE ? OR p.reference LIKE ?)")
        args += [f"%{q}%"] * 4
    ledger = query(f"""SELECT p.*, u.full_name, st.roll_no, st.class_name, f.title AS fee_title, r.full_name AS receiver
                       FROM payments p JOIN students st ON st.id = p.student_id JOIN users u ON u.id = st.user_id
                       LEFT JOIN fees f ON f.id = p.fee_id LEFT JOIN users r ON r.id = p.received_by
                       WHERE {" AND ".join(where)} ORDER BY p.paid_on DESC, p.id DESC LIMIT 300""", args)

    if request.args.get("export") == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Receipt No", "Date", "Roll No", "Student", "Class", "Fee", "Amount", "Method", "Reference", "Status"])
        for p in ledger:
            w.writerow([p["receipt_no"] or "", p["paid_on"], p["roll_no"], p["full_name"], p["class_name"],
                        p["fee_title"] or "", f"{p['amount']:.2f}", p["method"], p["reference"] or "", p["status"]])
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=fit-payments-{date.today()}.csv"})

    pending = [p for p in query("""SELECT p.*, u.full_name, st.roll_no, st.class_name, f.title AS fee_title FROM payments p
                                   JOIN students st ON st.id = p.student_id JOIN users u ON u.id = st.user_id
                                   LEFT JOIN fees f ON f.id = p.fee_id WHERE p.status = 'Pending' ORDER BY p.created_at""")]
    students = query("""SELECT st.id, st.roll_no, st.class_name, u.full_name FROM students st
                        JOIN users u ON u.id = st.user_id ORDER BY length(st.class_name), st.class_name, st.roll_no""")
    open_fees = [f for f in fee_rows() if f["balance"] > 0]
    today = date.today()
    totals = {
        "today": scalar("SELECT SUM(amount) FROM payments WHERE status='Verified' AND paid_on = ?", (today.isoformat(),)),
        "month": scalar("SELECT SUM(amount) FROM payments WHERE status='Verified' AND paid_on >= ?", (today.replace(day=1).isoformat(),)),
        "pending_amt": sum(p["amount"] for p in pending),
        "outstanding": sum(f["balance"] for f in open_fees),
    }
    return render_template("admin/payments.html", ledger=ledger, pending=pending, students=students,
                           open_fees=open_fees, totals=totals, methods=OFFICE_METHODS,
                           filters={"status": status, "method": method, "from": start or "", "to": end or "", "q": q},
                           preselect=request.args.get("student", type=int))


@bp.route("/payments/record", methods=["POST"])
@role_required("admin")
def payment_record():
    student_id, fee_id = f_int("student_id"), f_int("fee_id")
    amount = round(f_float("amount"), 2)
    method = f_str("method")
    paid_on = valid_date(f_str("paid_on")) or date.today().isoformat()
    fee = next((f for f in fee_rows(student_id) if f["id"] == fee_id), None) if student_id else None
    if fee is None:
        flash("Choose the student and the fee being paid.", "error")
    elif fee["balance"] <= 0:
        flash(f"{fee['title']} is already fully paid.", "error")
    elif amount <= 0 or amount > fee["balance"] + 0.001:
        flash(f"Amount must be between ₹1 and the balance of ₹{fee['balance']:,.2f}.", "error")
    elif method not in OFFICE_METHODS:
        flash("Choose a payment method.", "error")
    elif method != "Cash" and not f_str("reference"):
        flash("Enter the transaction / UTR / cheque number for non-cash payments.", "error")
    else:
        db = get_db()
        cur = db.execute("""INSERT INTO payments (student_id, fee_id, amount, method, reference, paid_on, status, note, received_by)
                            VALUES (?,?,?,?,?,?, 'Verified', ?, ?)""",
                         (student_id, fee_id, amount, method, f_str("reference"), paid_on, f_str("note"), g.user["id"]))
        no = assign_receipt_no(db, cur.lastrowid)
        db.commit()
        flash(f"Payment recorded. Receipt {no} is ready.", "success")
        return redirect(url_for("documents.receipt", payment_id=cur.lastrowid))
    return redirect(url_for(".payments"))


@bp.route("/payments/<int:payment_id>/verify", methods=["POST"])
@role_required("admin")
def payment_verify(payment_id):
    p = query("SELECT * FROM payments WHERE id = ? AND status = 'Pending'", (payment_id,), one=True)
    if p is None:
        abort(404)
    db = get_db()
    if request.form.get("action") == "approve":
        if p["fee_id"]:
            fee = next((f for f in fee_rows(p["student_id"]) if f["id"] == p["fee_id"]), None)
            if fee and p["amount"] > fee["balance"] + 0.001:
                flash(f"Verifying this would overpay {fee['title']} (balance {fee['balance']:,.2f}). "
                      "Reject it, or record the correct amount at the office.", "error")
                return redirect(back_or(url_for(".payments")))
        db.execute("UPDATE payments SET status = 'Verified', received_by = ? WHERE id = ?", (g.user["id"], payment_id))
        no = assign_receipt_no(db, payment_id)
        flash(f"Payment verified. Receipt {no} is now available to the student.", "success")
    else:
        reason = f_str("reason") or "Could not match this transaction."
        db.execute("UPDATE payments SET status = 'Rejected', note = ?, received_by = ? WHERE id = ?",
                   (reason, g.user["id"], payment_id))
        flash("Payment marked as rejected. The student will see the reason.", "info")
    db.commit()
    return redirect(back_or(url_for(".payments")))


@bp.route("/fees", methods=["GET", "POST"])
@role_required("admin")
def fees():
    if request.method == "POST":
        title, amount = f_str("title"), round(f_float("amount"), 2)
        due = valid_date(f_str("due_date"))
        target = f_str("target")
        if not title or amount <= 0:
            flash("Enter a fee title and an amount above zero.", "error")
            return redirect(url_for(".fees"))
        if target == "class":
            ids = [r["id"] for r in query("SELECT id FROM students WHERE class_name = ?", (f_str("class_name"),))]
        else:
            ids = [f_int("student_id")] if query("SELECT 1 FROM students WHERE id = ?", (f_int("student_id"),), one=True) else []
        if not ids:
            flash("No students matched. Pick a student or a class that has students.", "error")
        else:
            db = get_db()
            db.executemany("INSERT INTO fees (student_id, title, amount, due_date) VALUES (?,?,?,?)",
                           [(i, title, amount, due) for i in ids])
            db.commit()
            flash(f"{title} assigned to {len(ids)} student{'s' if len(ids) != 1 else ''}.", "success")
        return redirect(url_for(".fees"))

    cls = request.args.get("class", "")
    status = request.args.get("status", "")
    rows = fee_rows(class_name=cls or None)
    if status:
        rows = [r for r in rows if r["status"] == status]
    students = query("""SELECT st.id, st.roll_no, st.class_name, u.full_name FROM students st
                        JOIN users u ON u.id = st.user_id ORDER BY length(st.class_name), st.class_name, st.roll_no""")
    return render_template("admin/fees.html", fees=rows, students=students, classes=class_names(),
                           filters={"class": cls, "status": status})


@bp.route("/fees/<int:fee_id>/delete", methods=["POST"])
@role_required("admin")
def fee_delete(fee_id):
    if scalar("SELECT COUNT(*) FROM payments WHERE fee_id = ? AND status != 'Rejected'", (fee_id,)):
        flash("This fee has payments against it, so it can't be deleted.", "error")
    else:
        execute("DELETE FROM fees WHERE id = ?", (fee_id,))
        flash("Fee removed.", "success")
    return redirect(back_or(url_for(".fees")))


# ----------------------------------------------------------------- invoices
@bp.route("/invoices")
@role_required("admin")
def invoices():
    status = request.args.get("status", "")
    rows = query(f"""SELECT i.*, {invoice_total_sql()} AS total FROM invoices i
                     {"WHERE i.status = ?" if status else ""} ORDER BY i.issue_date DESC, i.id DESC""",
                 (status,) if status else ())
    today = date.today().isoformat()
    summary = {
        "unpaid": sum(r["total"] for r in rows if r["status"] == "Unpaid"),
        "overdue": sum(r["total"] for r in rows if r["status"] == "Unpaid" and r["due_date"] and r["due_date"] < today),
        "paid": sum(r["total"] for r in rows if r["status"] == "Paid"),
    }
    return render_template("admin/invoices.html", invoices=rows, summary=summary, status=status)


@bp.route("/invoices/new", methods=["GET", "POST"])
@role_required("admin")
def invoice_new():
    students = query("""SELECT st.id, st.roll_no, st.class_name, st.address, u.full_name, u.email FROM students st
                        JOIN users u ON u.id = st.user_id ORDER BY length(st.class_name), st.class_name, st.roll_no""")
    if request.method == "POST":
        descs = request.form.getlist("item_desc")
        qtys = request.form.getlist("item_qty")
        rates = request.form.getlist("item_rate")
        items = []
        for d_, q_, r_ in zip(descs, qtys, rates):
            d_ = d_.strip()
            try:
                q_, r_ = float(q_ or 0), float(r_ or 0)
            except ValueError:
                continue
            if d_ and q_ > 0:
                items.append((d_, q_, r_))
        name = f_str("bill_to_name")
        issue = valid_date(f_str("issue_date")) or date.today().isoformat()
        if not name:
            flash("Enter who the invoice is billed to.", "error")
        elif not items:
            flash("Add at least one line item with a description and quantity.", "error")
        else:
            db = get_db()
            student_id = f_int("student_id")
            if student_id and not query("SELECT 1 FROM students WHERE id = ?", (student_id,), one=True):
                student_id = None
            no = next_invoice_no(db)
            cur = db.execute("""INSERT INTO invoices (invoice_no, student_id, bill_to_name, bill_to_address, bill_to_email,
                                bill_to_gstin, issue_date, due_date, tax_percent, discount, notes, created_by)
                                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                             (no, student_id, name, f_str("bill_to_address"), f_str("bill_to_email"),
                              f_str("bill_to_gstin").upper(), issue, valid_date(f_str("due_date")),
                              max(f_float("tax_percent"), 0), max(f_float("discount"), 0), f_str("notes"), g.user["id"]))
            db.executemany("INSERT INTO invoice_items (invoice_id, description, qty, rate) VALUES (?,?,?,?)",
                           [(cur.lastrowid, *it) for it in items])
            db.commit()
            flash(f"Invoice {no} created.", "success")
            return redirect(url_for(".invoice_view", invoice_id=cur.lastrowid))
    return render_template("admin/invoice_new.html", students=students, next_no=next_invoice_no(get_db()))


@bp.route("/invoices/<int:invoice_id>")
@role_required("admin")
def invoice_view(invoice_id):
    data = invoice_with_totals(invoice_id)
    if data is None:
        abort(404)
    return render_template("admin/invoice_view.html", **data)


@bp.route("/invoices/<int:invoice_id>/status", methods=["POST"])
@role_required("admin")
def invoice_status(invoice_id):
    status = f_str("status")
    if status in ("Unpaid", "Paid", "Cancelled"):
        execute("UPDATE invoices SET status = ? WHERE id = ?", (status, invoice_id))
        flash(f"Invoice marked {status.lower()}.", "success")
    return redirect(url_for(".invoice_view", invoice_id=invoice_id))


# ----------------------------------------------------------------- employees
@bp.route("/employees")
@role_required("admin")
def employees():
    dept, status, q = request.args.get("dept", ""), request.args.get("status", ""), request.args.get("q", "").strip()
    where, args = ["1=1"], []
    if dept:
        where.append("e.department = ?"); args.append(dept)
    if status:
        where.append("e.status = ?"); args.append(status)
    if q:
        where.append("(e.name LIKE ? OR e.emp_code LIKE ? OR e.designation LIKE ?)"); args += [f"%{q}%"] * 3
    rows = query(f"""SELECT e.*, u.username, u.is_active,
                            (SELECT COUNT(*) FROM subjects s WHERE s.staff_id = e.id) AS subjects
                     FROM employees e LEFT JOIN users u ON u.id = e.user_id
                     WHERE {" AND ".join(where)} ORDER BY e.emp_code""", args)
    depts = [r["department"] for r in query("SELECT DISTINCT department FROM employees WHERE department != '' ORDER BY 1")]
    payroll = scalar("SELECT SUM(salary) FROM employees WHERE status != 'Inactive'")
    return render_template("admin/employees.html", employees=rows, depts=depts, statuses=EMP_STATUSES,
                           filters={"dept": dept, "status": status, "q": q}, payroll=payroll)


@bp.route("/employees/new", methods=["GET", "POST"], endpoint="employee_form")
@bp.route("/employees/<int:emp_id>/edit", methods=["GET", "POST"], endpoint="employee_form")
@role_required("admin")
def employee_form(emp_id=None):
    emp = query("""SELECT e.*, u.username FROM employees e LEFT JOIN users u ON u.id = e.user_id
                   WHERE e.id = ?""", (emp_id,), one=True) if emp_id else None
    if emp_id and emp is None:
        abort(404)
    if request.method == "POST":
        code, name = f_str("emp_code").upper(), f_str("name")
        status = f_str("status") if f_str("status") in EMP_STATUSES else "Active"
        username, password = f_str("username"), request.form.get("password", "")
        clash = query("SELECT id FROM employees WHERE emp_code = ? AND id != ?", (code, emp_id or 0), one=True)
        if not code or not name:
            flash("Employee code and name are required.", "error")
        elif clash:
            flash(f"Employee code {code} is already in use.", "error")
        elif username and query("SELECT 1 FROM users WHERE lower(username) = lower(?) AND id != ?",
                                (username, (emp["user_id"] if emp else None) or 0), one=True):
            flash(f"Username {username} is taken.", "error")
        elif username and not (emp and emp["user_id"]) and len(password) < MIN_PW():
            flash(f"Set a password of at least {MIN_PW()} characters for the new portal login.", "error")
        elif username and emp and emp["user_id"] and password and len(password) < MIN_PW():
            flash(f"New password needs at least {MIN_PW()} characters.", "error")
        else:
            db = get_db()
            fields = (code, name, f_str("designation"), f_str("department"), f_str("email"), f_str("phone"),
                      max(f_float("salary"), 0), valid_date(f_str("join_date")), status)
            if emp:
                db.execute("""UPDATE employees SET emp_code=?, name=?, designation=?, department=?, email=?, phone=?,
                              salary=?, join_date=?, status=? WHERE id=?""", (*fields, emp_id))
                eid = emp_id
            else:
                eid = db.execute("""INSERT INTO employees (emp_code, name, designation, department, email, phone, salary,
                                    join_date, status) VALUES (?,?,?,?,?,?,?,?,?)""", fields).lastrowid
            user_id = emp["user_id"] if emp else None
            if username:
                if user_id:
                    db.execute("UPDATE users SET username=?, full_name=?, email=?, phone=?, is_active=? WHERE id=?",
                               (username, name, f_str("email"), f_str("phone"), int(status != "Inactive"), user_id))
                    if password:
                        db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), user_id))
                else:
                    user_id = db.execute("""INSERT INTO users (username, password_hash, role, full_name, email, phone, is_active)
                                            VALUES (?,?, 'staff', ?,?,?,?)""",
                                         (username, generate_password_hash(password), name, f_str("email"), f_str("phone"),
                                          int(status != "Inactive"))).lastrowid
                    db.execute("UPDATE employees SET user_id = ? WHERE id = ?", (user_id, eid))
            elif user_id:
                db.execute("UPDATE users SET full_name=?, is_active=? WHERE id=?", (name, int(status != "Inactive"), user_id))
            db.commit()
            flash(f"{name} saved.", "success")
            return redirect(url_for(".employees"))
    depts = [r["department"] for r in query("SELECT DISTINCT department FROM employees WHERE department != '' ORDER BY 1")]
    return render_template("admin/employee_form.html", emp=emp, statuses=EMP_STATUSES, depts=depts,
                           next_code=f"EMP{scalar('SELECT COALESCE(MAX(id),0)+1 FROM employees'):03d}")


@bp.route("/employees/<int:emp_id>/delete", methods=["POST"])
@role_required("admin")
def employee_delete(emp_id):
    emp = query("SELECT * FROM employees WHERE id = ?", (emp_id,), one=True)
    if emp is None:
        abort(404)
    db = get_db()
    db.execute("DELETE FROM employees WHERE id = ?", (emp_id,))
    if emp["user_id"]:
        db.execute("DELETE FROM users WHERE id = ?", (emp["user_id"],))
    db.commit()
    flash(f"{emp['name']} removed. Their subjects are now unassigned.", "success")
    return redirect(url_for(".employees"))


# ----------------------------------------------------------------- students
@bp.route("/students")
@role_required("admin")
def students():
    cls, q = request.args.get("class", ""), request.args.get("q", "").strip()
    where, args = ["1=1"], []
    if cls:
        where.append("st.class_name = ?"); args.append(cls)
    if q:
        where.append("(u.full_name LIKE ? OR st.roll_no LIKE ?)"); args += [f"%{q}%"] * 2
    rows = query(f"""SELECT st.*, u.full_name, u.username, u.email, u.phone, u.is_active FROM students st
                     JOIN users u ON u.id = st.user_id WHERE {" AND ".join(where)} ORDER BY length(st.class_name), st.class_name, st.roll_no""", args)
    balances = {}
    for f in fee_rows():
        balances[f["student_id"]] = balances.get(f["student_id"], 0) + f["balance"]
    return render_template("admin/students.html", students=rows, classes=class_names(), balances=balances,
                           filters={"class": cls, "q": q})


@bp.route("/students/new", methods=["GET", "POST"], endpoint="student_form")
@bp.route("/students/<int:student_id>/edit", methods=["GET", "POST"], endpoint="student_form")
@role_required("admin")
def student_form(student_id=None):
    st = query("""SELECT st.*, u.full_name, u.username, u.email, u.phone, u.is_active FROM students st
                  JOIN users u ON u.id = st.user_id WHERE st.id = ?""", (student_id,), one=True) if student_id else None
    if student_id and st is None:
        abort(404)
    if request.method == "POST":
        roll, name, cls = f_str("roll_no").upper(), f_str("full_name"), f_str("class_name")
        username = f_str("username") or roll
        password = request.form.get("password", "")
        uid = st["user_id"] if st else 0
        if not (roll and name and cls):
            flash("Roll number, name and class are required.", "error")
        elif query("SELECT 1 FROM students WHERE roll_no = ? AND id != ?", (roll, student_id or 0), one=True):
            flash(f"Roll number {roll} already exists.", "error")
        elif query("SELECT 1 FROM users WHERE lower(username) = lower(?) AND id != ?", (username, uid), one=True):
            flash(f"Username {username} is taken.", "error")
        elif not st and len(password) < MIN_PW():
            flash(f"Set a password of at least {MIN_PW()} characters for the student's login.", "error")
        elif st and password and len(password) < MIN_PW():
            flash(f"New password needs at least {MIN_PW()} characters.", "error")
        else:
            db = get_db()
            active = 1 if request.form.get("is_active", "1") == "1" else 0
            if st:
                db.execute("UPDATE users SET username=?, full_name=?, email=?, phone=?, is_active=? WHERE id=?",
                           (username, name, f_str("email"), f_str("phone"), active, uid))
                if password:
                    db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), uid))
                db.execute("""UPDATE students SET roll_no=?, class_name=?, program=?, guardian_name=?, guardian_phone=?,
                              address=?, admission_date=? WHERE id=?""",
                           (roll, cls, f_str("program"), f_str("guardian_name"), f_str("guardian_phone"),
                            f_str("address"), valid_date(f_str("admission_date")), student_id))
            else:
                uid = db.execute("""INSERT INTO users (username, password_hash, role, full_name, email, phone)
                                    VALUES (?,?, 'student', ?,?,?)""",
                                 (username, generate_password_hash(password), name, f_str("email"), f_str("phone"))).lastrowid
                db.execute("""INSERT INTO students (user_id, roll_no, class_name, program, guardian_name, guardian_phone,
                              address, admission_date) VALUES (?,?,?,?,?,?,?,?)""",
                           (uid, roll, cls, f_str("program"), f_str("guardian_name"), f_str("guardian_phone"),
                            f_str("address"), valid_date(f_str("admission_date")) or date.today().isoformat()))
            db.commit()
            flash(f"{name} saved." + ("" if st else f" They can sign in with username {username}."), "success")
            return redirect(url_for(".students"))
    return render_template("admin/student_form.html", st=st, classes=class_names())


# ----------------------------------------------------------------- results
@bp.route("/results")
@role_required("admin")
def results():
    classes = class_names()
    cls = request.args.get("class") or (classes[0] if classes else "")
    exam = request.args.get("exam", "")
    subject_id = request.args.get("subject", type=int)
    subjects = query("SELECT * FROM subjects WHERE class_name = ? ORDER BY name", (cls,))
    exams = sorted({*EXAMS, *[r["exam"] for r in query("SELECT DISTINCT exam FROM results")]}, key=lambda e: (e not in EXAMS, EXAMS.index(e) if e in EXAMS else 0, e))
    students = query("""SELECT st.id, st.roll_no, u.full_name FROM students st JOIN users u ON u.id = st.user_id
                        WHERE st.class_name = ? ORDER BY st.roll_no""", (cls,))

    entry, sheet, sub = None, None, None
    if exam and subject_id:
        sub = next((s for s in subjects if s["id"] == subject_id), None)
        if sub:
            existing = {r["student_id"]: r for r in query("SELECT * FROM results WHERE subject_id = ? AND exam = ?", (subject_id, exam))}
            entry = [{"st": s, "res": existing.get(s["id"])} for s in students]
    elif exam:
        res = query("""SELECT r.* FROM results r JOIN students st ON st.id = r.student_id
                       WHERE st.class_name = ? AND r.exam = ?""", (cls, exam))
        grid = {(r["student_id"], r["subject_id"]): r for r in res}
        rows = []
        for s in students:
            cells = [grid.get((s["id"], sb["id"])) for sb in subjects]
            got = sum(c["marks"] for c in cells if c)
            mx = sum(c["max_marks"] for c in cells if c)
            pct = round(got * 100 / mx, 1) if mx else None
            rows.append({"st": s, "cells": cells, "got": got, "max": mx, "pct": pct, "grade": grade_for(pct) if mx else "–"})
        ranked = sorted([r for r in rows if r["pct"] is not None], key=lambda r: -r["pct"])
        for i, r in enumerate(ranked, 1):
            r["rank"] = i
        sheet = {"rows": rows, "published": any(r["published"] for r in res), "count": len(res)}

    overview = query("""SELECT st.class_name, r.exam, COUNT(*) AS n, ROUND(AVG(r.marks * 100.0 / r.max_marks), 1) AS avg_pct,
                               MAX(r.published) AS published
                        FROM results r JOIN students st ON st.id = r.student_id
                        GROUP BY st.class_name, r.exam ORDER BY length(st.class_name), st.class_name, MIN(r.created_at)""")
    return render_template("admin/results.html", classes=classes, cls=cls, exam=exam, exams=exams, subjects=subjects,
                           subject_id=subject_id, sub=sub, entry=entry, sheet=sheet, overview=overview)


@bp.route("/results/save", methods=["POST"])
@role_required("admin")
def results_save():
    subject_id, exam = f_int("subject_id"), f_str("exam")
    max_marks = f_float("max_marks", 100) or 100
    sub = query("SELECT * FROM subjects WHERE id = ?", (subject_id,), one=True)
    if sub is None or not exam:
        abort(400)
    db = get_db()
    saved, skipped = 0, 0
    for st in query("SELECT id FROM students WHERE class_name = ?", (sub["class_name"],)):
        raw = request.form.get(f"m{st['id']}", "").strip()
        if raw == "":
            continue
        try:
            marks = float(raw)
        except ValueError:
            skipped += 1
            continue
        if not 0 <= marks <= max_marks:
            skipped += 1
            continue
        db.execute("""INSERT INTO results (student_id, subject_id, exam, marks, max_marks, remarks)
                      VALUES (?,?,?,?,?,?)
                      ON CONFLICT(student_id, subject_id, exam)
                      DO UPDATE SET marks = excluded.marks, max_marks = excluded.max_marks, remarks = excluded.remarks""",
                   (st["id"], subject_id, exam, marks, max_marks, request.form.get(f"r{st['id']}", "").strip()))
        saved += 1
    db.commit()
    msg = f"Saved marks for {saved} student{'s' if saved != 1 else ''}."
    if skipped:
        msg += f" {skipped} entr{'ies were' if skipped != 1 else 'y was'} skipped because the marks were outside 0–{max_marks:g}."
    flash(msg, "success" if not skipped else "error")
    return redirect(url_for(".results", **{"class": sub["class_name"], "exam": exam, "subject": subject_id}))


@bp.route("/results/publish", methods=["POST"])
@role_required("admin")
def results_publish():
    cls, exam, publish = f_str("class_name"), f_str("exam"), 1 if f_str("publish") == "1" else 0
    execute("""UPDATE results SET published = ? WHERE exam = ? AND student_id IN (SELECT id FROM students WHERE class_name = ?)""",
            (publish, exam, cls))
    flash(f"{exam} results for {cls} are now {'published to students' if publish else 'hidden from students'}.", "success")
    return redirect(url_for(".results", **{"class": cls, "exam": exam}))


# ----------------------------------------------------------------- attendance
@bp.route("/attendance")
@role_required("admin")
def attendance():
    tab = request.args.get("tab", "students")
    classes = class_names()
    today = date.today()
    cls = request.args.get("class") or (classes[0] if classes else "")
    subject_id = request.args.get("subject", type=int)
    start = valid_date(request.args.get("from")) or today.replace(day=1).isoformat()
    end = valid_date(request.args.get("to")) or today.isoformat()
    subjects = query("SELECT * FROM subjects WHERE class_name = ? ORDER BY name", (cls,))
    sub_clause, args = ("AND a.subject_id = ?", [subject_id]) if subject_id else ("", [])
    report = query(f"""SELECT st.id, st.roll_no, u.full_name,
                              COUNT(a.id) AS total, SUM(a.status = 'Present') AS present,
                              SUM(a.status = 'Late') AS late, SUM(a.status = 'Absent') AS absent
                       FROM students st JOIN users u ON u.id = st.user_id
                       LEFT JOIN attendance a ON a.student_id = st.id AND a.date BETWEEN ? AND ? {sub_clause}
                       WHERE st.class_name = ? GROUP BY st.id ORDER BY st.roll_no""", [start, end, *args, cls])
    today_by_class = query("""SELECT st.class_name, COUNT(*) AS total, SUM(a.status != 'Absent') AS attended,
                                     COUNT(DISTINCT a.subject_id) AS periods
                              FROM attendance a JOIN students st ON st.id = a.student_id
                              WHERE a.date = ? GROUP BY st.class_name""", (today.isoformat(),))

    staff_day = valid_date(request.args.get("date")) or today.isoformat()
    staff = query("""SELECT e.id, e.emp_code, e.name, e.designation, sa.status FROM employees e
                     LEFT JOIN staff_attendance sa ON sa.employee_id = e.id AND sa.date = ?
                     WHERE e.status != 'Inactive' ORDER BY e.emp_code""", (staff_day,))
    month_start = date.fromisoformat(staff_day).replace(day=1).isoformat()
    staff_month = {r["employee_id"]: r for r in query(
        """SELECT employee_id, SUM(status = 'Present') AS present, SUM(status = 'Half Day') AS half,
                  SUM(status = 'Leave') AS leave, SUM(status = 'Absent') AS absent
           FROM staff_attendance WHERE date BETWEEN ? AND ? GROUP BY employee_id""", (month_start, staff_day))}
    return render_template("admin/attendance.html", tab=tab, classes=classes, cls=cls, subjects=subjects,
                           subject_id=subject_id, start=start, end=end, report=report, today_by_class=today_by_class,
                           staff=staff, staff_day=staff_day, staff_month=staff_month)


@bp.route("/attendance/staff", methods=["POST"])
@role_required("admin")
def staff_attendance_save():
    day = valid_date(f_str("date")) or date.today().isoformat()
    db = get_db()
    n = 0
    for e in query("SELECT id FROM employees WHERE status != 'Inactive'"):
        status = request.form.get(f"e{e['id']}")
        if status in ("Present", "Absent", "Leave", "Half Day"):
            db.execute("""INSERT INTO staff_attendance (employee_id, date, status) VALUES (?,?,?)
                          ON CONFLICT(employee_id, date) DO UPDATE SET status = excluded.status""", (e["id"], day, status))
            n += 1
    db.commit()
    flash(f"Staff attendance saved for {n} employee{'s' if n != 1 else ''}.", "success")
    return redirect(url_for(".attendance", tab="staff", date=day))
