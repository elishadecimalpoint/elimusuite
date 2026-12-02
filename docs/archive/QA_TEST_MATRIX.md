# ElimuSuite quality-assurance test matrix

## Automated checks

Run from the project root after installing dependencies and configuring PostgreSQL:

```cmd
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --verbosity 2
```

The source bundle contains Django tests for health checks, student records, guardian records, promotion, Excel template download, academic/exam workflows, finance workflows, library workflows, transport, multi-school isolation and role-based access. One regression test was added to verify that Excel import is discoverable from the Students page.

## Module-by-module acceptance checks

| Module | Minimum end-to-end checks |
|---|---|
| Authentication and dashboard | Login/logout, permissions, dashboard loads, unauthorized users are denied. |
| School registry and user access | Register/activate/suspend a school; assign roles; verify school-to-school data isolation. |
| Students and guardians | Register, edit, search, view, print, link guardians and promote a student. |
| Student Excel import | Download template; import valid workbook; reject missing columns, invalid class/stream, duplicate admission number and malformed dates; confirm all-or-nothing rollback. |
| Classes and streams | Create levels and streams; ensure stream belongs to the selected level and filter students correctly. |
| Academics and assessments | Configure academic year/term/subjects; create assessment/exam; enter marks; verify calculated results and paper ratios. |
| Attendance | Mark attendance; edit with permissions; verify attendance register and reports. |
| Timetable | Create and edit timetable entries; verify conflict/validation rules and display. |
| Staff | Register/edit/deactivate staff; verify historical references and role permissions. |
| Finance | Configure fee structure; apply charges; record and allocate payment; print receipt; reverse receipt with reason; record expense; verify cashbook, supplier invoice, purchase order, voucher, petty cash, bank reconciliation, journal posting, trial balance and financial statements. |
| Library | Register books; issue/return/reserve; verify overdue and availability status. |
| Transport | Configure route/rate; assign student; generate transport invoice; receive payment; verify it remains separate from tuition fees. |
| Announcements and SMS | Publish announcement; inspect message log. Live SMS delivery requires valid provider credentials; without them the system should report simulation, not delivery. |
| Family portal | Link a parent/guardian to the correct learner; verify only linked records are visible. |

## Validation status for this delivered source bundle

- Python source syntax compilation: must be run in the delivery environment after changes.
- Template URL-name consistency: must be checked in the delivery environment.
- Django `check`, migration checks and automated tests: **not executed in this build environment**, because Django and the required packages are not installed and package installation could not reach the package index.
- PostgreSQL migration against the user's live data: **not executed**. The user's local database is not part of this source archive and must be migrated and count-checked on the user's computer.
- Live SMS, production hosting, backups/restores and concurrent-user tests: **not executed**.

Do not treat the system as production-certified until the commands above and the module acceptance checks have passed against the actual PostgreSQL database.
