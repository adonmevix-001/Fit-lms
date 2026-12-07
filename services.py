"""Queries shared by more than one role."""
import re
from datetime import date

from database import query


def fee_rows(student_id=None, class_name=None):
    """Fee items with paid / pending-verification / balance and a status label."""
    where, args = [], []
    if student_id:
        where.append("f.student_id = ?")
        args.append(student_id)
    if class_name:
        where.append("s.class_name = ?")
        args.append(class_name)
    rows = query(
        f"""SELECT f.*, s.roll_no, s.class_name, u.full_name AS student_name,
                   COALESCE(SUM(CASE WHEN p.status = 'Verified' THEN p.amount END), 0) AS paid,
                   COALESCE(SUM(CASE WHEN p.status = 'Pending'  THEN p.amount END), 0) AS pending_amt
            FROM fees f
            JOIN students s ON s.id = f.student_id
            JOIN users u ON u.id = s.user_id
            LEFT JOIN payments p ON p.fee_id = f.id
            {"WHERE " + " AND ".join(where) if where else ""}
            GROUP BY f.id
            ORDER BY f.due_date, f.id""",
        args,
    )
    today = date.today().isoformat()
    out = []
    for r in rows:
        d = dict(r)
        d["balance"] = max(round(d["amount"] - d["paid"], 2), 0)
        if d["balance"] <= 0:
            d["status"] = "Paid"
        elif d["due_date"] and d["due_date"] < today:
            d["status"] = "Overdue"
        elif d["paid"] > 0:
            d["status"] = "Partly Paid"
        else:
            d["status"] = "Pending"
        out.append(d)
    return out


def attendance_by_subject(student_id):
    rows = query(
        """SELECT sub.id, sub.name, sub.code,
                  COUNT(a.id) AS total,
                  SUM(a.status = 'Present') AS present,
                  SUM(a.status = 'Late') AS late,
                  SUM(a.status = 'Absent') AS absent
           FROM subjects sub
           JOIN students st ON st.class_name = sub.class_name AND st.id = ?
           LEFT JOIN attendance a ON a.subject_id = sub.id AND a.student_id = st.id
           GROUP BY sub.id ORDER BY sub.name""",
        (student_id,),
    )
    out = []
    for r in rows:
        d = dict(r)
        attended = (d["present"] or 0) + (d["late"] or 0)
        d["pct"] = round(attended * 100 / d["total"], 1) if d["total"] else None
        out.append(d)
    return out


def overall_attendance(student_id):
    r = query("""SELECT COUNT(*) AS total, SUM(status IN ('Present','Late')) AS attended
                 FROM attendance WHERE student_id = ?""", (student_id,), one=True)
    if not r or not r["total"]:
        return None
    return round(r["attended"] * 100 / r["total"], 1)


def results_by_exam(student_id, published_only=True):
    rows = query(
        f"""SELECT r.*, sub.name AS subject, sub.code
            FROM results r JOIN subjects sub ON sub.id = r.subject_id
            WHERE r.student_id = ? {"AND r.published = 1" if published_only else ""}
            ORDER BY r.created_at, r.exam, sub.name""",
        (student_id,),
    )
    exams = {}
    for r in rows:
        exams.setdefault(r["exam"], []).append(r)
    summary = []
    for exam, items in exams.items():
        got = sum(i["marks"] for i in items)
        mx = sum(i["max_marks"] for i in items)
        summary.append({"exam": exam, "items": items, "marks": got, "max": mx,
                        "pct": round(got * 100 / mx, 1) if mx else 0})
    return summary


def invoice_with_totals(invoice_id):
    inv = query("SELECT * FROM invoices WHERE id = ?", (invoice_id,), one=True)
    if inv is None:
        return None
    items = query("SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id", (invoice_id,))
    subtotal = round(sum(i["qty"] * i["rate"] for i in items), 2)
    discount = min(inv["discount"] or 0, subtotal)
    taxable = round(subtotal - discount, 2)
    tax = round(taxable * (inv["tax_percent"] or 0) / 100, 2)
    return {"inv": inv, "items": items, "subtotal": subtotal, "discount": discount,
            "taxable": taxable, "tax": tax, "total": round(taxable + tax, 2)}


def invoice_total_sql():
    """SQL expression for an invoice's grand total (alias i = invoices)."""
    return """ROUND((MAX(COALESCE((SELECT SUM(qty * rate) FROM invoice_items WHERE invoice_id = i.id), 0) - i.discount, 0))
                    * (1 + i.tax_percent / 100.0), 2)"""


def natural_key(text):
    """Sort 'Class 9-A' before 'Class 10-A'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text or "")]


def class_names():
    rows = query("SELECT DISTINCT class_name FROM students UNION SELECT DISTINCT class_name FROM subjects")
    return sorted((r["class_name"] for r in rows), key=natural_key)
