# ElimuSuite v4.2 — changelog

## New modules
* **Boarding & hostels** (`/boarding/`): hostels, rooms/beds, bed allocation (gender and capacity checks), boarders list
  (Excel), boarding fee billing per term, exeat / leave-out passes with approval, gate code, gate pass PDF, overdue
  returns and SMS to parents on leaving and returning.
* **Discipline** (`/discipline/`), **Health & sick bay** (`/sick-bay/`, confidential permission), **Clubs & societies**
  (`/clubs/`) and a **learner welfare record** (`/students/<id>/welfare/`).
* **Stores & inventory** (`/stores/`): receipts, issues, returns, adjustments, weighted average cost, bin cards, reorder
  alerts, stock report (Excel).
* **Bursaries & sponsor billing** (`/bursaries/`): school bursaries (receipt method BURSARY → Dr 5600 Bursaries and fee
  waivers), sponsor pledges, sponsor statement PDF/Excel, remittances split across learners (receipt method SPONSOR).
* **Automatic fee reminders** (`/parents/fee-reminders/`): last day of each month by default; `python manage.py
  daily_jobs` (Render cron service added to both Blueprints) sends once per school per month.
* **Group dashboard** (`/groups/`): combined figures for a group of schools; groups are created by the platform owner.

## Timetable
* **Two-week cycle (Week A / Week B)**: Timetable cycle setting and "A Monday in Week A"; lesson cards can run every
  week, week A only or week B only; published lessons carry the week.
* **Substitute-teacher planner** (`/timetables/cover/`) with suggestions, SMS to cover teachers and cover slips PDF.

## Payroll
* Staff loans & advances ledger with automatic monthly deductions, P9A cards (PDF), bank EFT bulk file and M-Pesa bulk
  file (CSV). Pay details gain bank code, branch code and national ID.

## Assessments
* Each subject teacher sets what the subject was **marked out of** for an exam; marks are entered out of it and converted
  to percentages for analysis (existing marks are re-converted when it changes; Excel templates show the subject's
  "out of").

## Sharing, resources and support
* **Report cards on WhatsApp**: a WhatsApp button (to the parent's number) on published cards, with a secure public PDF
  link `/verify/<code>/pdf/`.
* **Resource library free for members**: free sign-up gives access to every collection (Library settings → "Resources
  are free for registered members"; untick to charge again).
* **WhatsApp +254 728 907 096 and Call buttons** on every page and a Help & support page (`/help/`). Change the number
  with the `SUPPORT_WHATSAPP` / `SUPPORT_PHONE` environment variables.

## Pricing and branding
* Subscription: KES 5,000 per term or KES 12,000 per year per school; VAT (16%)
  included and shown separately. Pro-forma invoices: `/schools/pending/invoice.pdf?plan=term|year`
  Platform school list shows each school's fee and the expected annual income.
* The resource library is now called **ElimuSuite Repository** everywhere (no "KCSE Revision"); existing settings are
  renamed by migration `resources.0007`.

## CBC only, landing page
* Nothing in ElimuSuite refers to KCSE any more: the KCSE 12-point grading preset, Form 1–4 resource levels and 8-4-4
  wording are removed (migrations `analytics.0008` and `resources.0008`); every class uses the CBC scale (EE1 – BE2).
  Schools can still create their own grading schemes.
* **Public landing page** at `/` for visitors: what the system does, three steps to start, prices (VAT included), FAQ,
  "Register your school" and WhatsApp / call buttons. Signed-in users still go straight to the dashboard.

## v4.3 additions (see docs/V4.3_AUDIT_AND_IMPLEMENTATION.md)
* Learner and parent registered together (matched by phone; siblings share one parent; duplicate checks).
* Up to three teachers per class-subject; Teaching assignments page.
* Clubs: several patrons, attendance per member, membership and participation reports.
* Library: barcode labels and cards, scan desk (USB scanner or phone camera), staff borrowers, overdue / history / usage reports.
* Parent messages to a club or hostel; Back button and unsaved-changes warning on every page.

## Upgrade
```
python manage.py migrate
python manage.py seed_v42_demo     # optional demo data
```
14 new permissions are added to the standard roles automatically (migration `groups.0002_role_permissions`).

## Automatic end-of-year promotion
* New page **Students → Promotion → Automatic end-of-year promotion** (`/students/promote/auto/`, permission *Promote students*).
* The school chooses its **senior-most class**: Grade 6, Grade 9 or Grade 12 (only levels the school offers are listed; blank means the highest offered).
* A preview lists every class, where it moves to and how many active learners are affected. Nothing changes until the administrator ticks the confirmation box and presses **Promote all classes**.
* Every class moves up one grade (or follows an active class progression rule). The senior-most class does not move up: its learners are placed in **Class of <year>** (e.g. Grade 6 of 2026 becomes "Class of 2026") and marked **Completed**.
* Only active learners move; completed, transferred and inactive learners and classes above the senior-most class are untouched. Learners keep their stream (a same-named stream is created in the new class when it is missing).
* The whole run is one all-or-nothing transaction, is saved in each learner's promotion history and audit log, and the form cannot be submitted twice.
* Database: migration `school/0025_final_grade_and_alumni` adds `SchoolProfile.final_grade` (blank by default) and an *Alumni* class type. Both are additive; existing data is not changed.

## Fresh styling after every deploy, and term set-up
* Stylesheet and script addresses now end in `?v=<deploy version>` (the Render commit id), and the service worker cache is `elimusuite-v6`
  (network first). Devices that had saved an old copy of the design now fetch the new one on the next page load.
* **Term dates & setup**: the term form has an *Academic year* drop-down (this school's years only, current year first and
  preselected), suggests the next free term name, and each year in the table has an **Add term** button that opens the form with that
  year chosen. Saving a new academic year takes you straight to adding its terms. The table shows how many terms each year has.

## Dropdown lists always follow the signed-in school
* Cause of "the Academic year drop-down is empty": a form's drop-down lists were fixed when the server first loaded the form code, for
  whichever school (often "no school", e.g. a health check) was active at that moment. They stayed that way until the server restarted:
  empty lists, or in some cases a list of every school's records.
* `school/tenant_forms.py` now points every drop-down at the current school each time a form is created, for all forms in the system.
  Lists that a form sets itself (for example a class's streams) are not affected. No database change.

## Dropdowns always list the current school's records
* Form dropdowns (classes, streams, years, subjects, …) were created once when the server first loaded the form and kept the school that was
  active at that moment, so on a live server they could be empty (for example the Add term form showed no academic year). `school/tenant_forms.py` now
  points every dropdown at the current school each time a form is opened, for all forms. Covered by `school/test_tenant_forms.py`.

## Android app: dashboard in the new layout
* **Home** is now a dashboard: green welcome banner ("Welcome back, <name> / Have a great day at <school>"), an **Overview** grid of number tiles
  (learners, staff, classes, attendance, exams, fees due, lessons today or children, depending on the person's role), an **Attendance today** ring chart,
  **Today's schedule** (teachers), **Recent payments** (finance) or **My children** (parents), then **Quick actions** and **All modules**.
* Top bar: menu icon (all modules) and bell (messages). Bottom bar: Home, Students (or Children), Classes, Notices, Profile; only the items the role may use appear.
* **Profile** shows a large avatar, name, role and school with an **Information** card; security, offline, help and sign-out sections are unchanged.
* **Messages** (notices) are a chat-style list with avatar, title, preview, date and unread dot, with All / Unread filters.
* Same green theme, same data and same screens behind every button. No server or database change.

## schoolplus: learner profile, leaving, heatmap, performance panel, Ask, returns, e-learning, extras
See "Added: full learner profile..." at the end of CAPABILITIES.md. New app `schoolplus` (new tables only), 10 new permissions (existing schools' system roles receive them
through migration `schoolplus/0002_sync_role_permissions`, additively), `/site/` added to the public paths, `daily_jobs` now also runs automations.

## Homework, exam targets, ID cards, approvals inbox, cash-flow forecast
New tables `Homework`, `HomeworkSubmission`, `ExamTarget` (schoolplus migration 0003, additive) and 3 new permissions (`homework.manage`, `targets.manage`, `approvals.view`) given to existing schools' roles by
migration 0004 (additive). The Accounts menu gains *Cash-flow forecast* (14 items). See the end of CAPABILITIES.md.
