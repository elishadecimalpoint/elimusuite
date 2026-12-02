# ElimuSuite v4.2 — School Management System (Python / Django)

CBC-first, multi-school management platform for Kenyan schools: **Primary (PP1 – Grade 6)**, **Junior (Grade 7 – 9)** and
**Senior (Grade 10 – 12)**, in any combination chosen at registration. It includes the **ElimuSuite Repository** (learning resources, free for members), in-depth exam analytics and IPSAS accounting. One installation serves many schools; each
school's data is isolated.

**Start here:** `ROLLOUT.md` (hosting, first school, training and go-live checklist). Technical deployment detail is in
`DEPLOYMENT.md`. Every page address is listed in `ROUTES.md`.

## Pricing

Single school **KES 25,000 per year** · school in a group of schools **KES 18,000 per school per year** — both **VAT (15%)
included**. Change with `PLATFORM_ANNUAL_PRICE`, `PLATFORM_GROUP_PRICE_PER_SCHOOL`, `PLATFORM_VAT_RATE` (Kenya's standard
rate is 16% — confirm before invoicing).

## What's included

| Area | Modules |
|---|---|
| **Teaching** | **Timetable generator (aSc-style)**: bell times, lesson cards, joint lessons, doubles, special rooms, teacher availability, clash-free automatic generation, **drag and drop** with green/red slots and clash reasons, swap, lessons-to-place tray, lock; **one- or two-week (A/B) cycles**; **substitute-teacher (cover) planner** with SMS and cover slips; constraints: days per week, periods per day (quick set-up), teacher max/min lessons per day, class max per day, subject pairs that must not follow each other or share a day; publish; PDF class, personal (teacher), room and A3 master summary timetables · Attendance · Assessments & marks (**written exam, project or both**, **subject teacher sets the "out of", converted to %**, Excel upload, X/Y codes, paper ratios) · **Exam planner** (3 terms × Opener / Mid-term / End-term per class) · **Exam analytics** (below) · Lesson plans · Class work · Online exams (self-marking, timer, AI drafting) · CBC report cards (PDF with QR verification, **share on WhatsApp**) · **Print report forms** for one learner, a stream or a whole class (term report card or exam report form, one PDF) · **Class lists** (choose columns, blank mark columns, PDF or Excel) · **AI question generator** grounded strictly in uploaded curriculum designs and notes from the resource library (sources cited per question; offline generator when no AI key) · Curriculum |
| **Exam analytics** | Merit lists with overall and stream positions (ties shared) · CBC grading (EE1 85–100 … BE2, X, Y) and KCSE 12-point, editable, per class or per subject · **papers to be sat per class** with compulsory papers · subject analysis (means, grades, pass rate, SD, top 3, teachers, targets) · stream ranking · teacher analysis (subject × stream) · gender analysis · most improved / dropped · **comparison exam chosen by the analysis admin** · subject, class and stream **trends** · learner history with charts · result slips · board-ready PDF report and Excel workbook |
| **People** | **Classes & streams** (grade + name, e.g. Grade 7 Yellow) · Learners · Admissions (public form → enrol) · Classes & streams · Parents · Staff · **Register teachers** (free resource library) · Leave · Messages · **Message parents** (information, results, fee balance — any combination — to one learner, a class, a grade or the school; class teachers and admins tagged automatically) · Announcements · SMS |
| **Fees** | Balances · Payments · Fee structures · M-Pesa (Daraja STK push, C2B, auto-receipting) · **Paybill & bank accounts** (KCB, Equity, Co-op and others; instant receipts from bank payment notifications — KCB Buni, Equity Jenga, Co-op Bank Connect) · **Bursaries & sponsor billing** (statements, remittances) · **Automatic fee reminders** on the last day of each month |
| **Welfare & boarding** | **Boarding & hostels** (rooms, beds, allocation, boarding fee, exeat passes with gate pass and parent SMS) · **Discipline** · **Health & sick bay** (confidential) · **Clubs & societies** · learner welfare record |
| **Stores** | Items, receipts, issues, returns, stock-take, weighted average cost, bin cards, reorder alerts, stock report (Excel) |
| **Transport** | Independent module: routes with a one-way charge · tick "Uses school vehicle" on registration or profile · term charge = one-way × 2 × (term days − 1) posted to the learner's fee balance · bulk term billing · learners per route (Excel) · vehicles, stops and invoices |
| **Payroll** | Support staff and BOM teachers · allowances and deductions · PAYE, NSSF (Year 4), SHA/SHIF, NHIF and housing levy — calculated, or entered as an amount from 0 per person or per month · monthly runs, approval by the principal, payment posted to the ledger · payslips PDF · register PDF · Excel (register, bank/M-Pesa list, statutory returns) · staff see their own payslips · **staff loans ledger** · **P9A forms** · **bank EFT and M-Pesa bulk files** |
| **Accounts** | Finance overview · **IPSAS annual report** (PSASB format, prior-year comparatives, notes, PDF/Excel) · statements for any period · fixed asset register (IPSAS 17) · grants & capitation (IPSAS 23) · receivables impairment · journals · budgets (IPSAS 24) · financial periods · procurement · cashbook · bank import |
| **School** | **Reports centre** (36 reports, CSV/Excel/PDF) · **Resource library** · Library · Facilities · Calendar · Term dates · School details · Users & roles · AI drafting · **Group dashboard** for a group of schools · **Help & support** (WhatsApp +254 728 907 096 and Call buttons on every page) |
| **ElimuSuite Repository** | Public catalogue of exams, notes, schemes, lesson plans, topicals, mocks, past papers, guides · **free for registered members** (paid memberships via M-Pesa can be switched back on) · school licences · school-only uploads · login recovery with M-Pesa code |
| **Family portal** | Report cards · **Performance** (trends, positions, result slips) · Online exams · Class work · Fees & pay with M-Pesa · Messages · Revision resources |
| **Platform** | School self-registration with a **one-month free trial**, then paused (awaiting payment) until the platform owner verifies payment and approves · per-school data isolation · role-based permissions · audit log · light/dark theme · PWA + Android WebView app |

### Roles that come ready-made
School Administrator · Principal · **Deputy Principal** · **Director of Studies (DOS)** · Examination Officer · Bursar · Teacher · Librarian · Student · Parent/Guardian.
Exam analysis (`analytics.view`, `analytics.manage`) is given to the Principal, Deputy Principal, DOS, Examination Officer and School Administrator. The Principal appoints anyone else under **Exam analytics → Grading & ranking → Analysis admins**.

## Run it locally (Windows)

1. Install **Python 3.12/3.13** and **PostgreSQL 16+**. Create a database `elimusuite`.
2. Extract to a **new** folder, then in Command Prompt:
   ```
   cd ElimuSuite
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   copy .env.example .env        (then edit DATABASE_URL and DJANGO_SECRET_KEY)
   python manage.py migrate
   python manage.py createsuperuser
   python manage.py runserver
   ```
3. Open http://127.0.0.1:8000. Demo data, on a **test database only**:
   `python manage.py seed_demo` → `python manage.py seed_exam_demo` → `python manage.py seed_library` → `python manage.py seed_v4_demo` → `python manage.py seed_v42_demo`
   The demo school is **ElimuAcademy** (users `admin`, `principal`, `deputy`, `dos`, `bursar`, `teacher`, `learner`, `parent`; password `DemoPass!2026`).

**Upgrading from v2 / v3.x:** back up first, then `pip install -r requirements.txt`, `python manage.py migrate`, `python manage.py collectstatic --noinput`.
All changes are additive migrations; existing records and roles are kept, and new permissions/roles are added automatically.

## Tests

```
python manage.py test
```
197 automated tests (v4.2 adds boarding, welfare, stores, bursaries, fee reminders, A/B weeks, cover planner, loans, P9, bank files, groups, WhatsApp sharing and subject "out of"; v4.0–4.1 add timetable generator, payroll, report forms and class lists, parent messages, AI questions, trial, bank notifications and transport charges): permissions and school isolation, report cards, online exams, admissions, leave, messages, bookings,
IPSAS statements and annual report, assets, grants, impairment, budgets, closed periods, M-Pesa (fees and memberships),
bank import, transport fares, reports centre, resource library access and payments, exam analytics (grading, ties,
papers per class, comparisons, exports, planner, roles, written/project marks, Excel upload, categories and class registration).

## Configuration you must provide before going live

| Feature | What you need | Where |
|---|---|---|
| School fee M-Pesa | Daraja app (key/secret), paybill or till, passkey; Safaricom Go-Live | Fees → M-Pesa (per school, encrypted) |
| Membership M-Pesa | The platform owner's own Daraja credentials | Library & members → Settings |
| SMS | Africa's Talking username + API key | `.env` |
| Email | SMTP account | `.env` |
| AI drafting and AI questions | Anthropic or OpenAI-compatible API key (without it the offline question generator is used) | `.env` |
| Free trial and subscription | `SCHOOL_TRIAL_DAYS`, `PLATFORM_PAYBILL`, `PLATFORM_SUBSCRIPTION_PRICE` … | `.env`; daily cron `python manage.py expire_trials` |
| Automatic fee reminders | A daily cron running `python manage.py daily_jobs` (already in `render.yaml`); SMS keys | Parents → Fee reminders (per school) |
| Support buttons | `SUPPORT_WHATSAPP` and `SUPPORT_PHONE` (default +254728907096) | `.env` |
| Bank notifications | Each bank's API agreement and keys; give the bank the IPN URL shown in the app | Fees → Paybill & banks (per school, encrypted) |
| Payroll rates | Check PAYE, NSSF, SHIF and housing levy each February / after the Finance Act | Payroll → Statutory rates |
| Letterhead | Phone, email, logo, KNEC code, head teacher | School → School details |

Change logs are in `docs/changelogs/` (v3 → v4.2). PostgreSQL installation on Windows: `docs/POSTGRESQL_SETUP.md`. Going live on GitHub + Render: `docs/ElimuSuite_Go_Live_GitHub_Render_Guide.pdf`. Everything the system does, and its limitations: `CAPABILITIES.md`.

## Important

* **Finance/IPSAS:** statements follow the IPSAS / PSASB formats; correctness depends on account mapping, opening balances and complete posting. A qualified accountant must review them before submission. Software cannot certify compliance.
* **M-Pesa:** test end-to-end in the Daraja **sandbox** first.
* **Payroll:** statutory rates are set to 2026 law (PAYE bands with KES 2,400 relief; NSSF 6% to KES 108,000; SHIF 2.75%, min KES 300; housing levy 1.5%). Have the bursar check one payslip against KRA's calculator before the first live run.
* **Bank APIs:** each bank must enable its API for your school account. Field names differ by bank; check the first real notification under Fees → Paybill & banks.
* **Grading:** the CBC scale (EE1 85–100 … BE2 0–12, X, Y) is the default. Confirm cut-offs with your DOS; edit under Exam analytics → Grading & ranking.
