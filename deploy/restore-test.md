# Test a backup restore in isolation

A backup includes a PostgreSQL dump and the private upload files. The backup job briefly stops the app to keep both copies consistent. Plan a quiet window and keep migrations and other database writers idle. The backup directory and temporary staging area are owner-only. Only an encrypted GPG archive is retained after the job completes. The nightly timer keeps about seven days of archives.

1. Create an empty PostgreSQL database named `securelms_restore` with a separate owner. Create a private, empty upload folder with mode `700` outside the source directory. Point a separate libpq service at that database as its restore owner. Use a separate GPG home with the private key available on the authorised restore machine.
2. Set `PGSERVICEFILE`, `PGSERVICE`, and `GNUPGHOME` to the isolated settings. From the source directory run:

   ```sh
   ./deploy/restore-test.sh /path/to/securelms-backup.tar.gpg /path/to/isolated-uploads
   ```

   The helper requires the exact restore database name, an empty schema, and an empty private upload directory. Use an archive from the authorised backup job.
3. Compare source and restore counts for courses, submissions and materials. Compare the upload file count to its manifest. Create an isolated runtime role with `database-grants.sql`, then start a second temporary instance pointing to the restore database and upload folder. Use a fresh session key and separate loopback port. Sign in with a fictional account and use a known authenticated PDF download. Verify that its bytes match the original and that an unauthenticated request requires sign-in.
4. Record status, counts and file equality without capturing credentials or private file bytes. Stop the isolated test instance after checking it. Retain the encrypted backup and keep the recovery key in separate protected storage.
