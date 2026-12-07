PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL CHECK (role IN ('student', 'staff', 'admin')),
    full_name     TEXT    NOT NULL,
    email         TEXT,
    phone         TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS students (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    roll_no        TEXT    NOT NULL UNIQUE,
    class_name     TEXT    NOT NULL,
    program        TEXT,
    guardian_name  TEXT,
    guardian_phone TEXT,
    address        TEXT,
    admission_date TEXT
);

CREATE TABLE IF NOT EXISTS employees (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER UNIQUE REFERENCES users(id) ON DELETE SET NULL,
    emp_code    TEXT    NOT NULL UNIQUE,
    name        TEXT    NOT NULL,
    designation TEXT,
    department  TEXT,
    email       TEXT,
    phone       TEXT,
    salary      REAL    DEFAULT 0,
    join_date   TEXT,
    status      TEXT    NOT NULL DEFAULT 'Active'
);

CREATE TABLE IF NOT EXISTS subjects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT    NOT NULL,
    name        TEXT    NOT NULL,
    class_name  TEXT    NOT NULL,
    staff_id    INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    description TEXT,
    UNIQUE (code, class_name)
);

CREATE TABLE IF NOT EXISTS syllabus (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    unit_no    INTEGER NOT NULL,
    title      TEXT    NOT NULL,
    topics     TEXT,
    status     TEXT    NOT NULL DEFAULT 'Upcoming'
);

CREATE TABLE IF NOT EXISTS assignments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id  INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    title       TEXT    NOT NULL,
    description TEXT,
    due_date    TEXT    NOT NULL,
    max_marks   INTEGER NOT NULL DEFAULT 10,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS submissions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    student_id    INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    answer        TEXT,
    file_name     TEXT,
    submitted_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    marks         REAL,
    feedback      TEXT,
    UNIQUE (assignment_id, student_id)
);

CREATE TABLE IF NOT EXISTS attendance (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    date       TEXT    NOT NULL,
    status     TEXT    NOT NULL CHECK (status IN ('Present', 'Absent', 'Late')),
    marked_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    UNIQUE (student_id, subject_id, date)
);

CREATE TABLE IF NOT EXISTS staff_attendance (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    date        TEXT    NOT NULL,
    status      TEXT    NOT NULL CHECK (status IN ('Present', 'Absent', 'Leave', 'Half Day')),
    UNIQUE (employee_id, date)
);

CREATE TABLE IF NOT EXISTS class_topics (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id  INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    date        TEXT    NOT NULL,
    topic       TEXT    NOT NULL,
    details     TEXT,
    homework    TEXT,
    staff_id    INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS results (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    exam       TEXT    NOT NULL,
    marks      REAL    NOT NULL,
    max_marks  REAL    NOT NULL DEFAULT 100,
    remarks    TEXT,
    published  INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE (student_id, subject_id, exam)
);

CREATE TABLE IF NOT EXISTS fees (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    title      TEXT    NOT NULL,
    amount     REAL    NOT NULL,
    due_date   TEXT,
    created_at TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS payments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_no  TEXT    UNIQUE,
    student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    fee_id      INTEGER REFERENCES fees(id) ON DELETE SET NULL,
    amount      REAL    NOT NULL,
    method      TEXT    NOT NULL,
    reference   TEXT,
    paid_on     TEXT    NOT NULL,
    status      TEXT    NOT NULL DEFAULT 'Verified' CHECK (status IN ('Verified', 'Pending', 'Rejected')),
    note        TEXT,
    received_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS invoices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no      TEXT    NOT NULL UNIQUE,
    student_id      INTEGER REFERENCES students(id) ON DELETE SET NULL,
    bill_to_name    TEXT    NOT NULL,
    bill_to_address TEXT,
    bill_to_email   TEXT,
    bill_to_gstin   TEXT,
    issue_date      TEXT    NOT NULL,
    due_date        TEXT,
    tax_percent     REAL    NOT NULL DEFAULT 0,
    discount        REAL    NOT NULL DEFAULT 0,
    notes           TEXT,
    status          TEXT    NOT NULL DEFAULT 'Unpaid' CHECK (status IN ('Unpaid', 'Paid', 'Cancelled')),
    created_by      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS invoice_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id  INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    description TEXT    NOT NULL,
    qty         REAL    NOT NULL DEFAULT 1,
    rate        REAL    NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS certificates (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    cert_no     TEXT    NOT NULL UNIQUE,
    student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    title       TEXT    NOT NULL,
    course      TEXT    NOT NULL,
    grade       TEXT,
    description TEXT,
    issue_date  TEXT    NOT NULL,
    issued_by   INTEGER REFERENCES employees(id) ON DELETE SET NULL,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE INDEX IF NOT EXISTS idx_att_student ON attendance(student_id, date);
CREATE INDEX IF NOT EXISTS idx_att_subject ON attendance(subject_id, date);
CREATE INDEX IF NOT EXISTS idx_topics_date ON class_topics(date);
CREATE INDEX IF NOT EXISTS idx_pay_student ON payments(student_id);

-- Photos and videos attached to a class teaching entry
CREATE TABLE IF NOT EXISTS topic_media (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id      INTEGER NOT NULL REFERENCES class_topics(id) ON DELETE CASCADE,
    kind          TEXT    NOT NULL CHECK (kind IN ('photo', 'video')),
    file_name     TEXT    NOT NULL UNIQUE,
    original_name TEXT,
    size          INTEGER,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_media_topic ON topic_media(topic_id);

-- Failed sign-ins, used to slow down password guessing
CREATE TABLE IF NOT EXISTS login_attempts (
    id  INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_login_key ON login_attempts(key, at);
