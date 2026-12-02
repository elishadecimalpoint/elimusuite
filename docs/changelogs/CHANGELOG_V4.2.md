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
* Subscription: single school KES 25,000 / year; each school in a group of 2+ schools KES 18,000 / year; VAT (15%)
  included and shown separately. Pro-forma invoices: `/schools/pending/invoice.pdf` (school) and `/groups/<id>/invoice.pdf`
  (group). Platform school list shows each school's fee and the expected annual income.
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
