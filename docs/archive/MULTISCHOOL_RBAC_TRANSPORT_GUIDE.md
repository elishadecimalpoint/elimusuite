# ElimuSuite: Multi-school registration, RBAC, and separate transport billing

This source update intentionally leaves IPSAS-related work out of scope.

## Included

- A school registry with `PENDING`, `ACTIVE`, and `SUSPENDED` states.
- Public school self-registration. A self-registered school is pending until a platform superuser approves it.
- Platform-superuser creation and activation/suspension of schools, with optional assignment of an existing account as the first school administrator.
- School-scoped memberships and role-based access control, enforced on server routes as well as navigation links.
- Creation of user accounts inside a school and assignment of roles/additional permissions from the **User Access & Roles** screen.
- Tenant-scoped records for students, guardians, academic data, attendance, exams, staff, library, finance, ledger, and communication.
- Route-based school bus billing separate from normal `FeeCharge` and `Payment` records.
- Role access tests and a regression test for separate transport receipting.

## Permission design

| Role | Main rights |
|---|---|
| Platform Super Admin (Django `is_superuser`) | All schools; approve/suspend schools; manage any school's users; access all modules. |
| School Administrator | Register/edit students; delete students only where historical dependencies permit; register/edit staff and deactivate staff; create exams; manage academics, communication, and users. No finance-module access by default. |
| Principal | Read-only finance; view school records, attendance, exams and reports. No finance transaction entry. |
| Bursar | View and manage finance; view and manage transport routes, route rates, student assignments, invoices and payments. |
| Examination Officer | Create/edit examinations and enter marks; not a platform superuser. |
| Teacher | View permitted student/academic data, manage attendance and enter marks; no student registration/deletion, staff deletion, exam creation or finance access. |
| Librarian | Manage the library. |
| Student / Parent-Guardian | Portal access when linked to the appropriate student/guardian record. |

The system enforces permissions server-side. Hiding a navigation link is not the sole security control. The Platform Super Admin is the Django superuser, not a school-level examination officer. The Examination Officer role has only examination-related privileges.

The School Administrator can create normal staff, teacher, librarian, and portal accounts and assign roles whose sensitive permissions they already hold. The platform super administrator assigns privileged Principal and Bursar roles; a School Administrator cannot add those finance privileges to themselves or modify an existing membership carrying sensitive rights they do not hold. The Examination Officer role is not a global superuser; it can create/edit exams and enter marks without receiving unrelated platform access.

Staff removal is implemented as deactivation so historical timetable/audit references are preserved. Student deletion is blocked when fees, payments, marks, attendance or loan history exists; in those cases the school should change the student's status instead.

## Separate transport billing

1. Create a route with a code, name, and pickup points.
2. Add one charge per route, academic year and term.
3. Assign each student to a route for the academic year, with dates.
4. Generate invoices for a chosen term, either for one route or all eligible routes.
5. Record receipts against a transport invoice. Transport receipts use their own `TransportPayment` model and do not create regular `Payment` or `FeeCharge` entries.
6. The same student cannot be billed twice for the same term; existing invoices are skipped during invoice generation.

The current design charges by route, not by individually priced pickup stop. Different prices for different stops would require adding pickup-stop records and a rate-by-stop rule in a later enhancement.

## Safe upgrade instructions (Windows)

**Important:** Multi-school enablement adds a `school` foreign key to the existing school data tables and introduces a migration. Back up both `db.sqlite3` and the source tree before applying it. Test with a copy of the database first wherever possible.

1. Stop Django with `Ctrl+C`.
2. Make a fresh database backup, for example:

   ```bat
   copy db.sqlite3 db.sqlite3_before_multischool_20261029.bak
   ```

3. Make sure at least one trusted Django superuser exists before migration. If not, run `python manage.py createsuperuser` while the existing application is still usable. That account is needed to approve schools and assign the initial school roles after the upgrade.
4. Extract the source ZIP into the existing `school_management_system` folder. Do **not** replace or delete `db.sqlite3`, `.env`, `.venv`, media files, or backups.
5. Activate the environment and run:

   ```bat
   .venv\Scripts\activate
   python manage.py check
   python manage.py makemigrations --check --dry-run
   python manage.py migrate --plan
   ```

6. Review the migration plan. The expected new migration from this package is `school.0003_school_registry_rbac_transport`. If Django shows a conflicting `0003` migration, unexpected operations, or model changes, stop and ask for help before applying migrations. This is especially important if a separate IPSAS patch was previously installed; this package intentionally excludes that work and should not be mixed blindly with another migration branch.
7. If the plan is correct and the source checks pass, run:

   ```bat
   python manage.py migrate
   python manage.py seed_finance_accounts
   python manage.py test
   ```

8. Sign in with the platform superuser. Open **Platform Schools** to approve/activate schools. Switch into each school and open **User Access & Roles** to assign appropriate memberships to existing accounts or create new accounts.
9. Verify permissions using separate test accounts: School Admin (finance denied), Principal (finance view only), Bursar (finance manage), Examination Officer (exam create/edit), and Teacher (no student registration/delete or exam creation).
10. Create a test route, term rate, assignment and transport invoice; record a test transport payment. Confirm that it appears in transport invoices and does **not** alter normal tuition charge/payment totals.

## Important rollout notes

- Newly self-registered schools remain pending until a platform superuser approves them.
- Existing staff accounts that are not superusers require an explicit School Membership and role after the migration. Use the superuser account to assign them before resuming normal work. If no superuser exists, create one using `createsuperuser`; do not solve access issues by deleting the database.
- Migration `0003` backfills legacy school-owned records to the first school profile. That is appropriate for a single-school database. If your current database already contains multiple school profiles or was partially upgraded by a different patch, do not apply this migration until the database/migration state has been reviewed.
- The developer container does not have Django installed, so only Python syntax compilation and static URL/template-reference checks were completed here. Run all Django checks/tests in your own environment before production.
- This package does not claim IPSAS compliance. It does not include the separate IPSAS readiness patch.
- Use a production WSGI/ASGI server and PostgreSQL with appropriate backups and security settings before hosting real student/finance information publicly.
