# ElimuSuite implementation guide (Windows)

## Current scope

ElimuSuite contains Django workflows for students and guardians, staff records, stream management, academic years/terms/classes/subjects/grading bands, Excel imports and promotions, fees and accounting/general ledger, attendance, examinations/results, timetable validation, library catalogue/copies/loans/reservations, transport billing, announcements, linked parent/student portals and an optional Africa's Talking SMS adapter.

## Fresh PostgreSQL installation

1. Install Python 3.12 or 3.13 and PostgreSQL 15 or later.
2. Create a PostgreSQL database named `elimusuite`.
3. Copy `.env.example` to `.env`; set the PostgreSQL password in `DATABASE_URL`.
4. Run `setup_windows.bat`. If it stops because the example password is still present, edit `.env` and run it again.
5. Create an administrator using `.venv\Scripts\python manage.py createsuperuser`.
6. For a fresh installation, run `python manage.py seed_finance_accounts`.
7. Run `start_windows.bat` and open `http://127.0.0.1:8000/`.

## Existing SQLite installation

Back up the entire existing project folder, including database, media, `.env` and backups. Follow `POSTGRESQL_SETUP.md` and use `migrate_sqlite_to_postgres.bat` only after confirming that the code's migrations match the existing database. Do not delete the SQLite file until the PostgreSQL record counts and application workflows have been verified.

## Routine updates

- Keep migration files in source control. Create and review migrations for model changes during development.
- Back up PostgreSQL with `pg_dump` or the hosting provider's backup facility before applying schema changes.
- Apply reviewed migrations with `python manage.py migrate`.
- Run `python manage.py check`, `python manage.py makemigrations --check --dry-run` and `python manage.py test` after updates.
- Test backup restoration regularly.

## Feature acceptance checks

Use `QA_TEST_MATRIX.md` for the module-by-module acceptance test plan. In particular, verify student Excel imports, permissions and tenant isolation, accounting postings and reversals, bank reconciliation, financial statements, timetable conflicts, transport billing separation and parent-portal privacy.

## Online deployment

Use PostgreSQL. Configure `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `DATABASE_URL` and `DATABASE_SSL=1` where required. Enable HTTPS at the host. Keep secrets out of source control. Apply reviewed migrations as a controlled release step after a database backup.

## Known limitations / verification required

- Django runtime checks and automated tests must be run in the target environment; they were not executable in the packaging environment because dependencies could not be downloaded.
- PostgreSQL migration against the user's actual SQLite database has not been run; verify migration history and compare record counts before switching.
- Live SMS delivery requires valid provider credentials; without them the app records a simulation and must not claim delivery.
- Live M-Pesa integration is not verified. Bank statement matching is currently manual.
- A qualified school accountant should verify chart-of-account mappings, opening balances, retained earnings, tax/accrual treatment and automatic posting rules before financial use.
