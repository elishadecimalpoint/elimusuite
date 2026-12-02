# ElimuSuite PostgreSQL setup and migration

ElimuSuite now uses PostgreSQL as its normal runtime database. SQLite is available only when `ELIMUSUITE_EXPORT_SQLITE=1` is explicitly set by the one-time export script.

## 1. Install PostgreSQL

Install PostgreSQL 15 or later on Windows and remember the password assigned to the `postgres` user. During installation, keep the default port `5432` unless you have a reason to change it.

## 2. Create the database

Open SQL Shell (psql) or pgAdmin and run:

```sql
CREATE DATABASE elimusuite WITH ENCODING 'UTF8';
```

If the database already exists, do not create it again.

## 3. Configure ElimuSuite

Copy `.env.example` to `.env`. Edit `DATABASE_URL` and replace the example password:

```env
DATABASE_URL=postgresql://postgres:YOUR_POSTGRES_PASSWORD@127.0.0.1:5432/elimusuite
DATABASE_SSL=0
```

Use `DATABASE_SSL=1` when your hosted PostgreSQL provider requires TLS. Do not share or commit the real `.env` file.

## 4. Fresh installation

Run `setup_windows.bat`. It installs Python dependencies, checks the project and applies migrations. For a fresh installation, seed the starter chart of accounts with `python manage.py seed_finance_accounts`. Then create the first administrator:

```cmd
.venv\Scripts\python manage.py createsuperuser
```

## 5. Migrate an existing SQLite installation

**Do not overwrite or delete the existing `db.sqlite3`.** First make sure the ElimuSuite source is a copy of the actual project you currently use and that the current SQLite database is in the project root.

1. Stop the running Django server.
2. Back up the whole project folder, including `db.sqlite3`, `.env`, uploaded media and source files.
3. Configure `.env` with a working PostgreSQL `DATABASE_URL` and create an EMPTY PostgreSQL database.
4. Activate the virtual environment and install the requirements.
5. Run `migrate_sqlite_to_postgres.bat`.
6. Compare record counts in the old SQLite database and the new PostgreSQL database for users, schools, students, guardians, fee charges, payments, staff and other important records.
7. Sign in and test representative records and workflows before switching users to PostgreSQL.

The migration script makes a SQLite file backup and a JSON export. It imports the existing records before ensuring default chart-of-account entries exist. It does not delete or modify the original SQLite database. Do not run the import repeatedly against a database that already contains the imported records; use a fresh empty PostgreSQL database for a retry.

If your current database has already received a separate migration patch (especially a patch with conflicting migration numbers), stop before running migrations and review `python manage.py showmigrations` and `python manage.py migrate --plan` first.

## 6. Verify the PostgreSQL connection

With the normal `.env` configuration (and without `ELIMUSUITE_EXPORT_SQLITE` set), run:

```cmd
python manage.py check
python manage.py showmigrations
python manage.py test
```

The database engine should be `django.db.backends.postgresql`. `python manage.py dbshell` should open a PostgreSQL prompt when the PostgreSQL client tools are installed.
