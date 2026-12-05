# SecureLMS

SecureLMS is a starter app for Simpsons University. Users can sign in, see their assigned roles, change their password, and sign out.

## Run it locally

Open a terminal in the project folder. You'll need Python 3.14 and a local PostgreSQL development database. If you're setting up Python for the first time, create the virtual environment with `python3 -m venv .venv`.

Use the database URL from your local setup in the command below. The example assumes a database named `securelms_dev` and a PostgreSQL role that matches your system user.

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
export SECURELMS_ENV=development
export SECURELMS_DATABASE_URL='postgresql+psycopg:///securelms_dev'
export SECURELMS_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python -m flask --app wsgi db upgrade
python -m flask --app wsgi seed-roles
python -m flask --app wsgi run --host 127.0.0.1 --no-debug
```

Open `http://127.0.0.1:5000/` in your browser. Use a local demo account created with `python -m flask --app wsgi seed-demo`. To stop the app, press **Ctrl+C** in the terminal.

See the [database guide](docs/schema.md) for the tables and optional setup commands.

## Deploy on Ubuntu

See the [deployment guide](deploy/README.md) for installation, PostgreSQL roles, HTTPS, systemd, migration, and safe stopping. The [restore guide](deploy/restore-test.md) explains how to verify an encrypted backup in isolation.
