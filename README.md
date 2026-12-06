# SecureLMS

SecureLMS is a learning management system built for the KH6000CMD Security coursework. It lets students and staff use courses, PDFs, assignments and grades according to their role.

| Role | What you can do |
| --- | --- |
| Student | Open enrolled courses, download course PDFs, submit assignments and see your own grades and feedback. |
| Instructor | Manage assignments and materials for assigned courses, review submissions and grade if you have grading permission for the course. |
| Department Administrator | Manage your department’s courses, instructors and enrolments, and view department reports. |
| System Administrator | Manage account status and roles, issue password recovery codes and check application health. |
| Security/Audit Officer | Review audit records and security events, and check application health. |

## Run it locally

Use Python 3.14 and PostgreSQL 15 or later. Start in the folder containing this README.

The demo usernames and passwords are in the private file `../private_docs/credentials-assessment.json` on the coursework VM. On a fresh checkout, copy the [credentials template](deploy/assessment.example.json) to an owner-only file outside the repo and replace its placeholders. Choose a password of at least 12 characters for each fictional account. Use the output of `openssl rand -hex 16` as the separate password for `tunnel`.

```bash
install -d -m 700 ../private_docs
test -e ../private_docs/credentials-assessment.json || \
    install -m 600 deploy/assessment.example.json ../private_docs/credentials-assessment.json
```

With PostgreSQL running on Ubuntu, create an empty demo database. Skip the first command if the PostgreSQL role for your Ubuntu user already exists.

```bash
sudo -u postgres createuser --login "$(id -un)"
sudo -u postgres createdb --owner="$(id -un)" securelms_demo
```

Open a terminal in the folder containing this README and run:

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

export SECURELMS_ENV=development
export SECURELMS_DATABASE_URL='postgresql+psycopg:///securelms_demo'
export SECURELMS_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export SECURELMS_UPLOAD_DIR="$HOME/.local/share/securelms/demo-uploads"
install -d -m 700 "$SECURELMS_UPLOAD_DIR"

python -m flask --app wsgi db upgrade
python -m flask --app wsgi seed-assessment-demo --credentials ../private_docs/credentials-assessment.json
python -m flask --app wsgi run --host 127.0.0.1 --no-debug
```

`db upgrade` creates the tables. `seed-assessment-demo` installs the five permission groups and adds seven fictional accounts and three courses. Each course has an assignment and downloadable PDF. Course 1 has two submissions, one graded. Course 2 has one ungraded submission. Course 3 has no submissions. Use an empty demo database. The seed stops if it finds existing records.

Open [SecureLMS in the Ubuntu browser](http://127.0.0.1:5000/) and use a login from the private credentials file. Try Student 1 to view the grade for course 1, Instructor 1 to review the submissions, or the System Administrator to try **Application health**. Click **Sign out** in the page header when you finish. Press **Ctrl+C** in the terminal to stop the app.

To set up your own first System Administrator on a separate database, run the following after migration in place of the demo seed. Replace the example details. The terminal hides what you type at the password prompt.

```bash
python -m flask --app wsgi bootstrap-admin --university-id YOUR-ID --full-name "Your Name" --email YOUR-EMAIL
```

## Share the assessment demo

Install Nginx, PostgreSQL with its command-line tools, `pg_config`, OpenSSL, curl and `cloudflared` on Ubuntu. A [Cloudflare Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) provides a temporary HTTPS link. Keep the VM awake and connected while someone uses it.

From the project folder with the virtual environment active, run:

```bash
python -m pip install -r deploy/requirements.txt
timeout 2h bash deploy/start-assessment.sh ../private_docs/credentials-assessment.json
```

Open the link printed in the terminal. At the browser prompt, use `tunnel` and its password from the private file. Then sign in to SecureLMS with one of the email addresses and passwords in that same file. Share the link and passwords privately.

The launcher runs the demo with a fresh temporary PostgreSQL database and private upload directory. It uses Nginx to check the browser password before forwarding requests to Flask. Stop it with **Ctrl+C**. The link and any changes made in that demo expire when the launcher stops.

## How it works

Flask handles sign-in, forms and permission checks and sends HTML pages to the browser. CSS styles the pages. A short JavaScript file displays the health result on the dashboard.

PostgreSQL stores accounts, roles, courses, enrolments, assignments, grades, audit events, recovery tokens and sessions. The browser sends a session cookie so Flask can look up the signed-in session. The server checks a user’s role and which courses or departments they can access. Passwords are hashed, forms use CSRF tokens to prevent unwanted requests, and Flask checks access before serving files from private PDF storage.

- `app/` contains the Python code, templates, CSS and JavaScript.
- `migrations/` contains the database schema and uses Alembic to apply and track changes.
- `tests/` checks the app with fictional data in a separate PostgreSQL database.
- `deploy/` contains example Ubuntu service settings, HTTPS configuration, database grants and backup scripts.

## Run the tests

Create the test database once. Run the remaining commands in the project folder with the virtual environment active.

```bash
sudo -u postgres createdb --owner="$(id -un)" securelms_test
export SECURELMS_TEST_DATABASE_URL='postgresql+psycopg:///securelms_test'
python -m pytest -q
```

## Deploy on an Ubuntu VM

Nginx receives HTTPS on port 443 and forwards requests to Gunicorn on `127.0.0.1:8000`. PostgreSQL uses a local Unix socket. Systemd runs the app and schedules session cleanup and backups.

1. Install PostgreSQL, Nginx, UFW, GnuPG and the Python virtual environment tools. Install a reviewed source copy under `/opt/securelms/app` and create a virtual environment at `/opt/securelms/venv`. From the app directory, run `/opt/securelms/venv/bin/python -m pip install -r requirements.txt -r deploy/requirements.txt`. Keep the code and environment root-owned and accessible to the service.
2. Create the service account with `sudo useradd --system --user-group --shell /usr/sbin/nologin securelms` and its upload directory with `sudo install -d -m 700 -o securelms -g securelms /var/lib/securelms/uploads`. Use `deploy/securelms.env.example` to create `/etc/securelms/securelms.env` with your hostname and a random secret. Keep the directory and settings file private and root-owned.
3. Create the PostgreSQL login roles `securelms_migrator`, `securelms_app` and `securelms_backup` without cluster-wide privileges, and a database called `securelms` owned by the migrator. Use `deploy/pg_hba.conf.example` and `deploy/pg_ident.conf.example` to map the Ubuntu accounts `postgres`, `securelms` and `root` to their respective roles, then reload PostgreSQL. Set `listen_addresses = ''` on a dedicated cluster. Check other services before making this change on a shared cluster.
4. Pass the app environment privately to a shell running as the Ubuntu `postgres` account and run the commands below. Use `bootstrap-admin` with that same migration environment to create the first administrator. Seed fictional accounts only in development mode on a separate demo database or VM.

   ```bash
   export SECURELMS_DATABASE_URL='postgresql+psycopg://securelms_migrator@/securelms'
   cd /opt/securelms/app
   /opt/securelms/venv/bin/python -m flask --app wsgi db upgrade
   /opt/securelms/venv/bin/python -m flask --app wsgi seed-roles
   psql -X -U securelms_migrator -d securelms \
       -v database=securelms -v runtime=securelms_app -v backup=securelms_backup \
       -f deploy/database-grants.sql
   ```

5. Install the Nginx site from `deploy/nginx.conf`. Set your HTTPS hostname and certificate paths, and use a certificate that matches the hostname. For a private lab, import only the public CA certificate into the browser. Remove the default Nginx site on a dedicated VM if it exposes unwanted HTTP. Run `sudo nginx -t` before reloading. HSTS tells browsers to use HTTPS on future visits. Check certificate trust first and omit HSTS on a shared localhost hostname that also serves HTTP previews.
6. Copy the service and timer files to `/etc/systemd/system`. Run `sudo systemctl daemon-reload` and `sudo systemctl enable --now securelms.service securelms-session-cleanup.timer`. Run `sudo systemctl start securelms-session-cleanup.service` once and check its journal.
7. [Restrict network access](#restrict-network-access). On an approved computer, make sure the HTTPS hostname resolves to the VM and the browser trusts the certificate. Open the site, check that a signed-out request to `/health` asks for sign-in, then sign in and download a private demo PDF. Check that the session cookie is `Secure` and `HttpOnly`. On the VM, check listening addresses with `ss -lntp` and service status with `systemctl status`. Confirm the other computer cannot connect directly to Gunicorn or PostgreSQL.

### Restrict network access

Make sure you can use the VM console or recover from a snapshot. Keep your existing SSH session open and review current rules with `sudo ufw status numbered`. Replace `SSH_CIDR`, `SSH_PORT` and `HTTPS_CIDR` with the approved management network, actual VM SSH port and approved HTTPS network.

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from SSH_CIDR to any port SSH_PORT proto tcp
sudo ufw allow from HTTPS_CIDR to any port 443 proto tcp
sudo ufw show added
```

Review any broad rules before running `sudo ufw enable`. Check a fresh SSH login and HTTPS access before closing your original session. Use the VM console to recover if access breaks. Leave port 80 closed for HTTPS-only access. If approved clients need the HTTP redirect, give port 80 its own scoped rule. Add IPv6 rules only for networks you intend to allow.

### Back up, restore and update

Use `deploy/backup.env.example` and `deploy/pg_service.conf.example` to configure private backup storage, the backup database connection and the public encryption key. Run `sudo systemctl start securelms-backup.service` in a quiet window. It pauses the app so the database and PDFs can be copied together. Keep other database writers idle too. After verifying a restore, enable the nightly job with `sudo systemctl enable --now securelms-backup.timer`. It keeps about seven days of encrypted archives.

For a restore test, create an empty database called `securelms_restore` with a separate owner and an empty upload directory with mode `700` outside the repo. Set `PGSERVICEFILE` and `PGSERVICE` to use the isolated database and `GNUPGHOME` to a separate GPG home with the authorised recovery key. From the project folder, run:

```bash
./deploy/restore-test.sh /path/to/securelms-backup.tar.gpg /path/to/isolated-uploads
```

Compare course, submission and material counts and check the file count against the backup manifest. Apply the runtime grants for a separate restore instance. Start it on a separate loopback port with a fresh session secret and the restored data. Use a fictional account to download a known PDF and compare its bytes with the original. Check that a signed-out download requires sign-in. Stop the test instance afterwards. Keep the recovery key somewhere protected and separate from the archives.

Before updating, make an encrypted backup and keep the previous source. Stop the app with `sudo systemctl stop securelms.service`, apply migrations as the migrator, reapply grants, then start the app and check HTTPS. Stop the two timers separately during maintenance that requires them to stay off. Verify recovery with an isolated restore and review the effect on data before downgrading a migration.

Keep real settings, credentials, private keys, uploads, backups and coursework evidence outside Git.
