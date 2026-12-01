# The SecureLMS database

SecureLMS uses PostgreSQL 15 or later. Here’s what each part of the database keeps track of.

| Tables | What they’re for |
| --- | --- |
| `users`, `roles`, `permissions`, `user_roles`, `role_permissions` | Who has an account, what each role can do, and which department an administrator is assigned to |
| `departments`, `courses`, `course_staff`, `enrolments` | Which department runs each course, who teaches it, and which students are enrolled |
| `course_materials`, `assignments`, `submissions`, `grades` | Course files, assignment deadlines, student submissions, marks, and feedback |
| `audit_logs`, `password_reset_tokens`, `sessions` | Security events, password recovery, and session storage |

Alembic uses one extra table, `alembic_version`, to remember which database changes have been applied.

## Set up the database

With your development environment active, run these from the project folder.

```bash
python -m flask --app wsgi db upgrade
python -m flask --app wsgi seed-roles
```

To create your first System Administrator, replace the example details and run the command below. The terminal will ask you to type the password twice and will hide what you type.

```bash
python -m flask --app wsgi bootstrap-admin --university-id YOUR-ID --full-name "Your Name" --email YOUR-EMAIL
```

Run `python -m flask --app wsgi seed-demo` in development. It adds two courses and eight fictional accounts, including a System Administrator. If you want a separate first administrator, create that account before running the demo command. Running the demo command again keeps existing passwords and enrolments.
