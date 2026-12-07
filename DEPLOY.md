# Deploying FIT Portal

The portal runs with **gunicorn** behind a web server that handles HTTPS (Caddy or nginx).
All data — database, uploads, backups and the secret key — lives in one folder, so it is easy to
back up and move.

Pick one of three ways:

| | Best for | HTTPS | Monthly cost (approx.) |
|---|---|---|---|
| **A. VPS + Docker** (recommended) | Full control, one command to run | Automatic (Caddy) | Small VPS, e.g. 1 vCPU / 2 GB |
| **B. VPS without Docker** | If you prefer classic Linux setup | Certbot | Same VPS |
| **C. Render** | No server to manage | Automatic | Starter instance + disk |

You will need: a domain or subdomain (for example `portal.futureinnovation.in`).

---

## Before you deploy

1. **Institute details** — check name, address, phone, GSTIN in `config.py` (`INSTITUTE`). They print on
   receipts, invoices and certificates.
2. **Logo** — replace `static/img/logo.jpg` if needed.
3. **Secrets** — copy `.env.example` to `.env` and fill it in. Generate a secret key with:
   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

The portal starts with an **empty database** and one account, `admin`, using
`FIT_ADMIN_PASSWORD` (or a random password printed once in the server log). There are no demo accounts.

---

## A. VPS with Docker (recommended)

Works on any Ubuntu 22.04 / 24.04 server (Hostinger, DigitalOcean, AWS Lightsail, etc.).
Use at least 2 GB RAM and enough disk for class videos (40 GB or more is comfortable).

1. **DNS:** add an `A` record for your subdomain pointing to the server's IP address. Wait until it
   resolves (`ping portal.futureinnovation.in`).
2. **Install Docker** on the server:
   ```bash
   curl -fsSL https://get.docker.com | sh
   ```
3. **Upload the project** (from your computer), then unzip it on the server:
   ```bash
   scp FIT_Portal_Flask.zip root@SERVER_IP:/opt/
   ssh root@SERVER_IP
   cd /opt && apt install -y unzip && unzip FIT_Portal_Flask.zip && cd fit_portal
   ```
4. **Settings:**
   ```bash
   cp .env.example .env
   nano .env
   ```
   Fill in `DOMAIN`, `FIT_SECRET_KEY` and `FIT_ADMIN_PASSWORD`.
5. **Start it:**
   ```bash
   docker compose up -d --build
   ```
   Caddy fetches the HTTPS certificate automatically. Open `https://your-domain` and sign in on the
   **Admin** tab as `admin`.
6. **Check everything:**
   ```bash
   docker compose exec app flask check
   ```
7. **Firewall** (if enabled): `ufw allow 80,443/tcp`.

| Task | Command |
|---|---|
| See logs | `docker compose logs -f app` |
| Restart | `docker compose restart app` |
| Update after changing files | `docker compose up -d --build` (data is kept) |
| Back up now | `docker compose exec app flask backup` |
| Copy backups to the server folder | `docker compose cp app:/data/backups ./backups` |
| Reset the admin password | `docker compose exec app flask create-admin` |

**Daily backups** — `crontab -e` and add:
```
0 2 * * * cd /opt/fit_portal && docker compose exec -T app flask backup --keep 14
```

---

## B. VPS without Docker (nginx + gunicorn + systemd)

```bash
# 1. Packages
sudo apt update && sudo apt install -y python3-venv nginx certbot python3-certbot-nginx unzip

# 2. Files and a service user
sudo mkdir -p /srv && cd /srv && sudo unzip ~/FIT_Portal_Flask.zip
sudo useradd --system --no-create-home --shell /usr/sbin/nologin fit
cd /srv/fit_portal
sudo python3 -m venv venv
sudo venv/bin/pip install -r requirements.txt

# 3. Settings — set FIT_ENV=production (uncomment it), FIT_BASE_URL, FIT_ADMIN_PASSWORD
sudo cp .env.example .env && sudo nano .env
sudo chown -R fit:fit /srv/fit_portal && sudo chmod 600 .env

# 4. Run the app as a service
sudo cp deploy/systemd/fit-portal.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now fit-portal
sudo systemctl status fit-portal

# 5. nginx — edit server_name in the file first
sudo cp deploy/nginx/fit-portal.conf /etc/nginx/sites-available/fit-portal
sudo nano /etc/nginx/sites-available/fit-portal
sudo ln -s /etc/nginx/sites-available/fit-portal /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx

# 6. HTTPS
sudo certbot --nginx -d portal.futureinnovation.in

# 7. Check
cd /srv/fit_portal && sudo -u fit venv/bin/flask --app app check
```

If you didn't set `FIT_ADMIN_PASSWORD`, find the generated one with
`sudo journalctl -u fit-portal | grep "admin password"`.

**Daily backups** — `sudo crontab -u fit -e` and add:
```
0 2 * * * cd /srv/fit_portal && venv/bin/flask --app app backup --keep 14
```

**Updating:** copy the new files over (keep `.env`, `instance/`, `uploads/`, `backups/`), run
`sudo venv/bin/pip install -r requirements.txt`, then `sudo systemctl restart fit-portal`.

**Windows server:** `pip install -r requirements.txt` installs waitress instead of gunicorn. Run
`waitress-serve --port=8000 wsgi:app` with `FIT_ENV=production` set, behind IIS or another HTTPS proxy.

---

## C. Render

1. Put the project in a **private** GitHub repository (`.env` is already excluded by `.gitignore`).
2. On render.com: **New → Blueprint** → choose the repository. Render reads `render.yaml`.
3. Fill in the values it asks for: `FIT_ADMIN_PASSWORD` and `FIT_BASE_URL` (your final address).
   `FIT_SECRET_KEY` is generated for you.
4. After the first deploy, add your domain under **Settings → Custom Domains**.

Notes:
- The blueprint attaches a 5 GB persistent disk at `/var/data` for the database and uploads. Disks need a
  paid instance type, and a service with a disk runs as a single instance with a short pause during each
  deploy. **Without a disk, all data is lost on every deploy.**
- Run maintenance commands from the service's **Shell** tab, for example `flask --app app check` or
  `flask --app app backup`.
- Class videos use disk space quickly; increase `sizeGB` in `render.yaml` if needed.

---

## Go-live checklist

- [ ] `flask check` shows no `!!` lines
- [ ] Signed in as admin and changed the password (**Account → Change password**)
- [ ] Added staff (Employees) and students, assigned fees
- [ ] Daily backups scheduled, and a backup copied off the server now and then

## What's built in for production

- HTTPS-only login cookies (HttpOnly, SameSite), HSTS and other security headers
- Sign-in lock for 15 minutes after 5 wrong passwords (per user and network address)
- Forms protected against cross-site requests; signed-in pages are never cached by the browser
- Passwords stored hashed; minimum 8 characters for new passwords
- `/healthz` endpoint for uptime checks; errors logged to the server log
- Indian time (IST) for "today", attendance and receipts even on servers that run in UTC
- SQLite in WAL mode so several web workers can work at once; existing databases upgrade automatically
- CSS/JS links carry a version so phones and browsers pick up updates immediately

## Restoring a backup

1. Stop the app (`docker compose stop app` or `sudo systemctl stop fit-portal`).
2. Unzip the backup. Put `fit_portal.db` in the data folder (Docker: the `/data` volume; VPS:
   `instance/`), and delete any `fit_portal.db-wal` / `fit_portal.db-shm` files next to it.
3. Copy the `uploads` folder back to the uploads location.
4. Start the app again.

With Docker, copy files into the volume with `docker compose cp ./fit_portal.db app:/data/fit_portal.db`
while the container exists (stopped is fine).

## Troubleshooting

| Problem | Fix |
|---|---|
| **502 Bad Gateway** | The app isn't running. Check `docker compose logs app` or `journalctl -u fit-portal -e`. |
| **Sign-in just returns to the login page** | You opened the site over `http://`. Use `https://`. To test without HTTPS, set `FIT_HTTPS=0` temporarily. |
| **"Upload too large"** | Raise `FIT_MAX_UPLOAD_MB` and the proxy limit (`client_max_body_size` in nginx, `max_size` in the Caddyfile). |
| **Caddy can't get a certificate** | DNS isn't pointing at the server yet, or ports 80/443 are blocked. |
| **Dates look 5½ hours off** | Set `FIT_TIMEZONE=Asia/Kolkata` (default) and restart. |
| **Locked out of admin** | Wait 15 minutes, or reset: `flask --app app create-admin` (Docker: `docker compose exec app flask create-admin`). |
