# SecureLMS

SecureLMS is a starter app for Simpsons University. Open the homepage to see the app, or try an address that doesn't exist to see the “Page not found” screen.

## Run it locally

Open a terminal in the project folder. You'll need Python 3.14 and a local PostgreSQL development database. If you're setting up Python for the first time, create the virtual environment with `python3 -m venv .venv`.

Use the database URL from your local setup in the command below. The example assumes a database named `securelms_dev` and a PostgreSQL role that matches your system user.

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
export SECURELMS_ENV=development
export SECURELMS_DATABASE_URL='postgresql+psycopg:///securelms_dev'
export SECURELMS_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python -m flask --app wsgi run --host 127.0.0.1 --no-debug
```

Open `http://127.0.0.1:5000/` in your browser. To stop the app, press **Ctrl+C** in the terminal.
