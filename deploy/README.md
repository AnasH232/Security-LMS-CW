# Deploy SecureLMS on Ubuntu

Use a maintained Ubuntu VM. The service runs Gunicorn as the `securelms` system account. Nginx accepts HTTPS for your chosen hostname and forwards requests to Gunicorn on loopback. PostgreSQL is local. These files are examples with placeholder values.

## Install and configure

1. Install PostgreSQL, Nginx, Gunicorn, GnuPG and the Python virtual environment tools using your Ubuntu package source. Install the app from a reviewed source copy under `/opt/securelms/app` and create its Python virtual environment under `/opt/securelms/venv`. Run `/opt/securelms/venv/bin/python -m pip install -r requirements.txt -r deploy/requirements.txt` from the app directory to install the pinned app and Gunicorn dependencies. Keep code and the virtual environment owned by root with read and execute access for the service.
2. Create a dedicated system account using `sudo useradd --system --user-group --shell /usr/sbin/nologin securelms`. Use `sudo install -d -m 700 -o securelms -g securelms /var/lib/securelms/uploads`. Keep `/etc/securelms` and its runtime environment file root-owned and private. Copy `securelms.env.example` there and configure the hostname, PostgreSQL URL and a random secret. The service manager reads the file before dropping privileges. Keep your real environment file outside Git.
3. In PostgreSQL, create three login roles with no cluster-wide privileges, `securelms_migrator`, `securelms_app`, and `securelms_backup`. Create `securelms` owned by the migrator. Set PostgreSQL to listen only on its private Unix socket using `listen_addresses = ''` for a dedicated cluster. Check existing local services before changing a shared cluster. Insert the supplied peer authentication and identity-map examples into the site configuration, then reload PostgreSQL configuration. These mappings tie migration to the OS `postgres` account, runtime to the OS `securelms` account, and backups to root.
4. In a private shell, load the app environment under authorised supervision and override the database URL for migration. Run the commands below as the OS `postgres` account with the required environment passed privately. These commands create the schema and seed the role catalogue. Use the existing `bootstrap-admin` command to create the first operator, with its password entered at the hidden prompt.

   ```sh
   export SECURELMS_DATABASE_URL='postgresql+psycopg://securelms_migrator@/securelms'
   cd /opt/securelms/app
   /opt/securelms/venv/bin/python -m flask --app wsgi db upgrade
   /opt/securelms/venv/bin/python -m flask --app wsgi seed-roles
   psql -X -U securelms_migrator -d securelms \
       -v database=securelms -v runtime=securelms_app -v backup=securelms_backup \
       -f deploy/database-grants.sql
   ```

   Use a separate demo VM/database for `seed-demo`. The CLI accepts demo seeding in development mode, and the demonstration service can then run in production mode.
5. Obtain a certificate matching the chosen hostname. For a private lab, create or use a local CA and import only its public certificate into the intended browser profile. Keep all private keys outside Git. Install the Nginx site using `nginx.conf`, replace the example hostname, and link the correct certificate and key paths. Remove the default site on a dedicated deployment if it exposes unwanted HTTP. Check `sudo nginx -t` before reloading. The forwarded IP and scheme are overwritten by Nginx. Gunicorn stays on loopback and Flask performs the configured proxy trust check.
6. Copy the supplied service and timer files to `/etc/systemd/system`. Run `sudo systemctl daemon-reload` and `sudo systemctl enable --now securelms.service securelms-session-cleanup.timer`. Exercise a cleanup using `sudo systemctl start securelms-session-cleanup.service` and review its journal. For the backup timer, create private directories, set the backup libpq service and public encryption key from the examples, and verify a backup and restore before enabling `securelms-backup.timer`.
7. Apply the [firewall procedure](firewall.md). Check listening sockets with `ss -lntp`, Nginx with `sudo nginx -t`, and service and timer status with `systemctl status`. Confirm Gunicorn and PostgreSQL are unreachable from a separate approved client, and that HTTPS accepts only the intended network. In a browser verify an anonymous request to `/health` requires login, then sign in with demo users, use a private PDF and inspect the session cookie flags.

The HTTPS example sends an HSTS header for its own hostname. HSTS asks browsers to use HTTPS for future visits. Check certificate trust on a dedicated hostname first. Omit the header on a shared localhost hostname that also serves HTTP previews, since browsers apply HSTS across ports on the same hostname.

## Upgrade, roll back, and stop

Before changing versions, make an encrypted backup and keep the previous source. Stop the app, apply migrations with the migrator, reapply the grants, then start the app and check the HTTPS flow. If recovery requires restoring data, first use the [isolated restore procedure](restore-test.md) to validate the backup. Choose a migration downgrade only when the migration and rollback consequences have been reviewed. Stop the app with `sudo systemctl stop securelms.service`. Stop the two timers separately before planned maintenance that must keep the application offline.
