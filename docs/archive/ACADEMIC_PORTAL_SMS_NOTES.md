# ElimuSuite academic, portal and SMS module notes

## Added screens
- `/examinations/` — exam list and mark counts.
- `/examinations/<id>/marks/` — class-specific, subject-specific mark entry; validates numeric scores against the exam's maximum.
- `/attendance/` — daily class register; saves one record per student/date and retains reason notes.
- `/attendance/report/` — date-range and class filter with status totals.
- `/timetable/` — class-filterable lesson list by weekday and time. Staff manage slots at `/timetable/new/` and `/timetable/<id>/edit/`; overlapping teacher, room, and class/stream bookings are rejected.
- `/portal/` and `/portal/students/<id>/` — private parent/student views of linked student results, attendance, payments and an estimated fee balance.
- `/communications/sms/` — staff-only SMS form and message log.

## Account linking and permissions
A parent or student must have an existing Django login. In Django Admin, assign that login to the `user` field on exactly one matching `Guardian` or `Student` record. The portal checks this link before returning student details. Staff and superusers can use academic operations and send SMS; ordinary users cannot mark attendance, enter marks or send SMS.

Do not issue shared parent logins. Give each guardian their own login and only link it to that guardian's own record. Student logins should be created according to school policy, with strong passwords and a recovery process.

## SMS setup
Set these environment variables in the deployment dashboard:
- `AT_USERNAME` — Africa's Talking username (use `sandbox` only for sandbox testing).
- `AT_API_KEY` — secret API key; never commit it to source control.
- `AT_SENDER_ID` — optional approved sender ID.

Without credentials, messages are recorded as `SIMULATED (not sent)`. With credentials, the gateway response is saved in `SMSMessage`. A gateway acceptance response is not a guarantee of handset delivery. Check delivery reports and account balance with the provider. Test with an authorised number before any bulk communication.

## Before production
1. The supplied source already includes migrations for `Guardian.user`, `Student.user`, and `SMSMessage`; run `python manage.py migrate` to apply outstanding migrations. Only run `makemigrations` after intentionally changing a model.
2. Run `python manage.py migrate`, `python manage.py check`, and `python manage.py test`.
3. Test role isolation: a guardian must not be able to open another student's URL; a student must not access another student's URL; non-staff must be denied mark entry, attendance editing and SMS.
4. Test marks at 0, the maximum, above the maximum, invalid text, and blank scores. Verify class/subject assignments before entering real marks.
5. Test attendance duplicate submissions for the same student/date, as the database constraint permits one record per date.
6. Verify the configured SMS provider and delivery reports; do not treat simulated messages as sent.
7. Configure backups, HTTPS, monitoring, and least-privilege staff accounts before using real student data.

## Verification limitation
Python compilation and static template URL-name checks were performed for the current source update. Django runtime checks, migrations, database-backed tests, full browser acceptance, and live SMS delivery were not executed in the current environment, so the updated workflows are not yet production-verified.


## New operational workflows included in the update
- `/staff/` — staff-directory search, register, edit and activate/deactivate.
- `/academic/` — maintain academic years, terms, classes, subjects and grading bands.
- `/streams/` — register a stream under one grade and filter the table by grade.
- `/library/`, `/library/loans/`, and `/library/reservations/` — title/copy records, issue/return, overdue searches and reservations.
- `/examinations/new/` and `/examinations/<id>/results/` — examination setup and totals/percentage/grade result sheet with print and CSV export.
- `/announcements/` — schedule audience-targeted notices.

This release adds views, forms, templates and tests on top of existing models; it does not intentionally change the database schema. Run `python manage.py migrate` to apply any migrations already shipped in the project, and run the full test suite in the local virtual environment before using real data.
