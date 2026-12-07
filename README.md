# FIT Portal — Future Innovation Technologies

A Flask web portal for students, staff and administrators: attendance, subjects and syllabus,
assignments, daily class topics, results, fees, payments with receipts, invoices, employee
management and verifiable certificates. Styled with the FIT logo palette (navy, electric blue,
a touch of orange).

## Run it on your computer

Needs Python 3.10 or newer.

```bash
cd fit_portal
python -m venv venv
# Windows: venv\Scripts\activate      macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
python app.py                      # FLASK_DEBUG=1 python app.py for auto-reload while editing
```

Open http://127.0.0.1:5000. On first run an empty database is created at `instance/fit_portal.db`
with one account: `admin`, using the password in `FIT_ADMIN_PASSWORD` (or a random password printed
once in the console). Sign in on the **Admin** tab, then add staff and students.

**Putting it online:** see [DEPLOY.md](DEPLOY.md) — Docker with automatic HTTPS, nginx + systemd, or Render.

### Settings file

Copy `.env.example` to `.env` and fill it in. It's read automatically at start-up
(real environment variables take priority).

### Useful commands

```bash
flask --app app check            # is everything ready for production?
flask --app app backup           # zip the database + uploads into backups/
flask --app app create-admin     # create the admin account or reset its password
flask --app app init-db          # wipe and start empty with one admin (asks first)
```

## What each role gets

**Student**
- Attendance: overall %, subject-wise %, month calendar, day-by-day records
- Subjects → syllabus (units with progress) and assignments (submit text and/or a file)
- Today's topics: what each trainer taught, with homework, photos and videos, browsable by day
- Results: published exams with marks, percentage and grade
- Fees: Pending, Paid and Receipts tabs (printable receipts)
- Payments: report a UPI / bank transfer / cheque payment with its transaction ID for the office to verify
- Certificates: view and download/print

**Staff**
- Manage subjects: add subjects, syllabus units (status: Upcoming / In Progress / Completed),
  assignments, grading of submissions with feedback, student roster
- Attendance: mark Present / Late / Absent per class, edit past sessions
- Today's teaching: log topics taught with photos and videos (drag and drop, upload progress bar);
  add or remove media later from the teaching log. Students see it instantly on Today's Topics
- Certificates: generate numbered certificates for students; revoke ones you issued

**Admin**
- Payments ERP: receive cash/offline payments (receipt issued immediately), verify or reject
  transfers reported by students, transaction ledger with filters and CSV export
- Fee assignment: assign a fee to one student or a whole class; see dues and overdue items
- Invoices: create GST invoices with line items and discount; mark paid/cancelled; print
- Employee management: add/edit employees, salary, status, optional staff login
- Students: add/edit students and their logins, see fees due
- Results: enter marks per class + subject + exam, class result sheet with ranks, publish/unpublish
- Attendance: student attendance reports by class/subject/date range; daily staff attendance

Receipts, invoices and certificates open as print-ready pages — use **Print / Save as PDF**.
Anyone can check a certificate at `/verify/<certificate number>`.

## Configure

Edit `config.py` → `INSTITUTE` for the name, address, phone, email, website, GSTIN and the
signatory title printed on documents. Replace `static/img/logo.jpg` to change the logo.

Settings go in `.env` (or real environment variables). The full list with explanations is in
`.env.example`; the most important ones:

| Variable | Purpose |
|----------|---------|
| `FIT_ENV` | `production` on the server: secure cookies, trusts the HTTPS proxy |
| `FIT_SECRET_KEY` | Signs login sessions (created automatically if empty) |
| `FIT_ADMIN_PASSWORD` | Password for the `admin` account when a new database is created |
| `FIT_BASE_URL` | Public address, used in certificate verification links |
| `FIT_DATA_DIR` | One folder for database, uploads, backups (Docker/Render set this) |
| `FIT_VIDEO_MAX_MB`, `FIT_MAX_UPLOAD_MB` | Upload limits |

## Class photos and videos

- Photos: JPG, PNG, WEBP, GIF up to 15 MB. Videos: MP4, WEBM, MOV up to 100 MB. Up to 10 files at a time.
- Files are checked by their contents, not just their name, and stored in `uploads/topics/`.
- Only students in that class, the trainer who posted it and admins can open them.
- Videos stream with seeking. Removing a media item or a whole entry deletes the files too.
- If you put the portal behind nginx, raise `client_max_body_size` (for example to `250M`) so large
  videos aren't rejected before they reach Flask.

## Notes

- Updating from an earlier copy of the portal keeps your data: new tables are added automatically
  the next time the app starts.
- Passwords are hashed (minimum 8 characters); every form is CSRF-protected; each role only sees its own
  data; repeated wrong passwords lock sign-in for 15 minutes.
- `python app.py` is for your own computer only. On a server, use gunicorn/waitress as shown in DEPLOY.md.
- Fonts load from Google Fonts and fall back to system fonts when offline.

## Project layout

```
app.py            app factory, security headers, error pages
wsgi.py           entry point for gunicorn / waitress
config.py         settings and institute details
DEPLOY.md         how to put the portal online
deploy/           Caddyfile, nginx site, systemd service
Dockerfile, docker-compose.yml, gunicorn.conf.py, render.yaml
database.py       SQLite helpers, schema setup, maintenance commands
schema.sql        tables
helpers.py        auth, CSRF, money/date formatting, icons, navigation
services.py       shared queries (fees, attendance, results, invoices)
media.py          class photo/video validation and storage
routes/           auth, student, staff, admin, documents (receipt/invoice/certificate/media)
templates/        Jinja templates per role + print layouts
static/           CSS, JS, logo
```
