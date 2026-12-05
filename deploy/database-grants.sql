\set ON_ERROR_STOP on
BEGIN;

REVOKE CONNECT, TEMP ON DATABASE :"database" FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE :"database" TO :"runtime", :"backup";
GRANT USAGE ON SCHEMA public TO :"runtime", :"backup";

GRANT SELECT ON ALL TABLES IN SCHEMA public TO :"backup";
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO :"backup";

GRANT SELECT ON users, roles, permissions, role_permissions, departments, user_roles,
    courses, course_staff, enrolments, course_materials, assignments, submissions,
    grades, audit_logs, password_reset_tokens, sessions TO :"runtime";
GRANT INSERT ON users, user_roles, courses, course_staff, enrolments, course_materials,
    assignments, submissions, grades, audit_logs, password_reset_tokens, sessions TO :"runtime";
GRANT UPDATE ON users, courses, course_staff, enrolments, assignments, submissions,
    grades, password_reset_tokens, sessions TO :"runtime";
GRANT DELETE ON user_roles, course_staff, password_reset_tokens, sessions TO :"runtime";
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO :"runtime";

COMMIT;
