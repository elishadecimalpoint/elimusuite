# ElimuSuite v4.2 — what it can do, and its limitations

ElimuSuite is a multi-school, CBC-first school management system for Kenyan schools (PP1 – Grade 12, CBC / CBE only). One installation serves many schools; each school's data is kept separate. It runs in any web
browser and as a native Android app (Kotlin; opens the full web system for modules it does not show natively), and is written in Python / Django with PostgreSQL.

---

## Pricing

* A public **landing page** at the site address explains the system and prices and lets a school register for the free trial.

* **Termly: KES 6,000 per term, VAT (16%) included** — KES 5,172.41 + VAT KES 827.59.
* **Yearly: KES 15,000 per year, VAT included** — KES 12,931.03 + VAT KES 2,068.97 (KES 3,000 less than three terms). The price is the same for every school.
* Shown on registration, on the "awaiting payment" page (with a pro-forma invoice PDF for either plan) and in the platform owner's school list (fee per school and expected annual income). Prices and the VAT
  rate are settings (`PLATFORM_TERM_PRICE`, `PLATFORM_ANNUAL_PRICE`, `PLATFORM_VAT_RATE`).
* Note: the VAT rate is 16%, Kenya's standard rate; change `PLATFORM_VAT_RATE` if the rate changes. Official tax
  invoices must come from KRA eTIMS — ElimuSuite issues pro-forma invoices only.

## 1. Platform and access

* **Many schools on one installation.** Every record belongs to a school; one school can never see another's data
  (enforced in the database layer and tested).
* **Self-registration with a free trial.** A school registers itself (choosing Primary, Junior and/or Senior), gets
  every module for a free trial (default 30 days), then pauses as "awaiting payment" until the platform owner verifies
  payment and approves. The owner can extend trials, verify payments, approve and suspend schools.
* **Set-up checklist** for new schools: details, term dates, classes, subjects, learners, parents, staff, users, fees,
  M-Pesa and banks, transport, timetable, exams, payroll.
* **Roles ready-made:** School Administrator, Principal, Deputy Principal, Director of Studies, Examination Officer,
  Bursar, Teacher, Librarian, Student, Parent/Guardian — about 90 permissions, editable, plus extra permissions per person.
* **Audit log** of important actions; light and dark themes; installable web app (PWA); native Android app.
* **Help & support:** floating WhatsApp (+254 728 907 096) and Call buttons on every page, and a Help & support page.

## 2. Learners, classes and people

* Classes registered as grade + name (e.g. Grade 7 Yellow); CBC levels PP1 – Grade 12; school categories decide which
  grades exist.
* Learner records with photo, guardians, status, automatic admission numbers, Excel import, promotion between classes (manual, or automatic for the whole school),
  admission register, printable admission forms.
* **Public admission form** → applications → enrolment.
* Parents/guardians (many per learner), staff directory, **teacher registration by school leaders** (registered teachers
  use the resource library free), leave requests and approvals.
* **Class lists** for a stream or whole grade: choose columns, blank mark/attendance columns, sort, PDF or Excel.

## 3. Teaching and assessment

* **Assessments:** written exam, project or both (with weights), Excel upload of marks, absent/irregularity codes (X/Y),
  multi-paper subjects with ratios. **Each subject teacher sets what their paper is marked out of** (e.g. 40, 60, 80);
  marks are entered out of that and converted to a percentage for analysis, grading, ranking and report cards
  (changing the "out of" re-converts marks already entered).
* **Exam planner:** three terms × Opener / Mid-term / End-term per class.
* **Exam analytics:** merit lists with overall and stream positions (ties shared); CBC grading (EE1 85–100 … BE2, X, Y) editable per class or subject; **papers to be sat per class** with compulsory papers; subject
  analysis (means, grade distribution, pass rate, standard deviation, top three, teachers, targets); stream ranking;
  teacher analysis; gender analysis; most improved / dropped; **comparison exam chosen by the analysis admin**; subject,
  class and stream trends; learner history with charts; result slips; PDF board report and Excel workbook. Analysis is
  limited to the Principal, Deputy, DOS, Exam Officer and admins the Principal appoints.
* **CBC report cards:** competencies, values, learning-area comments, class-teacher and head remarks, QR verification,
  publish to families; **share a report card on WhatsApp** (to the parent's number, with a secure PDF link and QR
  verification) from the report-card list, the card itself or the parent portal.
* **Print report forms** for one learner, a stream or a whole class as one PDF (term report card or exam report form).
* Lesson plans with review, class work with submissions, curriculum (strands, sub-strands, outcomes).
* **Online exams:** multiple choice, multiple answer, true/false, short answer, numeric and essay; timer; self-marking;
  practice mode; results flow to marks.
* **AI question generator** grounded strictly in uploaded curriculum designs and notes in the resource library; every
  question cites the document, page and outcome; question paper + marking scheme PDF; add to an online exam. Works
  offline (rule-based) without an AI key.
* AI drafting of lesson plans and report-card remarks (optional AI key).

## 4. Timetable (aSc-style)

* **One-week or two-week (Week A / Week B) cycle:** lessons every week, or in week A or week B only; the system knows
  which week any date falls in; published lessons are marked A/B.
* Bell times: quick set-up (days per week, periods per day, lesson length, start time, breaks/lunch) or templates.
* Lesson cards: subject, teacher, one or several classes (joint lessons), lessons per week, double lessons, special rooms.
  Fill all cards from the subject-teacher list in one step.
* Constraints: teacher availability grid; teacher maximum and minimum lessons per day (school-wide or per teacher);
  class maximum per day; subject pairs that must not follow each other (optionally even across a break) or must not
  share a day.
* Automatic generator with no class/teacher/room clashes; doubles never across a break; locked lessons kept; spreads
  subjects through the week; lists anything it could not place and why.
* **Drag and drop** with green/red slots and clash reasons, swap, lessons-to-place tray, lock; tap-to-move on phones.
* Class, teacher and room views; master timetable by class or teacher; **PDF class, personal (teacher), room and A3
  master summary**; publish → teachers, learners and parents see "My timetable".
* **Substitute-teacher (cover) planner:** pick a date and the absent teacher(s); their lessons are listed with
  suggested free teachers (same subject first, then the lightest day); save cover, SMS each cover teacher, print
  cover slips (PDF).

## 5. Fees, payments and transport

* Fee items, fee structures per class and term, charges, receipts with automatic allocation to the oldest charges,
  statements, arrears report.
* **M-Pesa (Daraja):** STK push from the parent portal or by the bursar, paybill/till C2B confirmation, automatic
  receipting by admission number, statement import, manual matching.
* **School paybill and bank accounts:** KCB, Equity, Co-op, NCBA, Absa, Stanbic, DTB, Family, I&M, National and others;
  shown to parents; instant receipting from bank payment notifications (KCB Buni, Equity Jenga, Co-op Bank Connect and
  other banks with callback APIs); duplicate protection; bursar matching of unmatched payments; CSV bank statement import.
* **Transport (independent module):** routes with a one-way charge; "Uses school vehicle" tick on registration or
  profile; term charge = one-way × 2 × (term days − 1) posted to the fee balance; bulk term billing; riders per route
  (Excel); vehicles (insurance/inspection/licence expiry), stops, fares per term and trip type, invoices and payments.
* **Bursaries & sponsor billing:** school bursaries / fee waivers applied at once; external sponsors (NG-CDF, county,
  NGO, church, company, well-wishers) as pledges; sponsor statements (PDF / Excel); a remittance is split across the
  sponsored learners and receipted automatically; all posted to the ledger.
* **Automatic fee reminders:** on the last day of every month (or a chosen day) every parent of a learner with a fee
  balance gets an SMS with the balance and paybill, plus a portal notice; minimum balance and message are editable;
  "Send now" button and a log of every run.

## 6. Accounts (IPSAS) and payroll

* General ledger with automatic postings from fees, receipts, expenses, vouchers, petty cash, supplier invoices and payroll.
* IPSAS / PSASB-format annual report with prior-year comparatives and notes (PDF/Excel), statements for any period,
  trial balance, fixed asset register with depreciation (IPSAS 17), grants and capitation (IPSAS 23), receivables
  impairment, budgets (IPSAS 24), financial periods and closing, procurement (suppliers, purchase orders, invoices,
  vouchers with approval limits), cashbook, petty cash, bank reconciliation.
* **Payroll for support staff and BOM teachers:** pay details, recurring allowances/deductions with end dates, monthly
  runs with one-off items; PAYE, NSSF, SHA/SHIF, NHIF and housing levy calculated at 2026 rates **or entered as amounts
  from 0** per person or per month; approval by the principal; payment posted to the ledger; payslips PDF; register PDF;
  Excel register, bank/M-Pesa list and statutory returns; staff see their own payslips.
* **Staff loans & advances ledger:** instalments deducted automatically each month and written to the ledger when
  payroll is paid; direct repayments; pause/resume; auto-cleared.
* **P9A tax deduction cards** per employee per year (PDF, one or all).
* **Bank bulk-payment file** (EFT CSV with bank and branch codes) and **M-Pesa bulk file** for each approved payroll.

## 7. Communication

* **Messages to parents:** information, exam results and fee balances — one, any two or all three — to one learner, a
  class, a grade or the whole school; each parent receives their own child's results and balance; information messages
  automatically **tag the class teachers and school admins**; preview; delivery report; SMS (Africa's Talking), parent
  portal and email.
* Internal messages, announcements, SMS composer, school calendar, notices inbox for parents and tagged staff.

## 8. Family portal

* Report cards, performance trends and result slips, online exams, class work, fees with "Pay with M-Pesa" and bank
  instructions, notices from school, messages, timetable, revision resources.

## 9. ElimuSuite Repository (resource library)

* Public catalogue of exams, notes, schemes, lesson plans, topicals, mocks, past papers, guides, curriculum designs and
  more, by level, term and subject; memberships paid by M-Pesa; school licences; school-only uploads; free access for
  school-registered teachers; login recovery with the M-Pesa code. **Now free for every registered member** (free sign-up);
  the owner can switch paid memberships back on in the library settings.

## v4.3 highlights

* Register a learner and parent in one step (no duplicate parents; siblings linked); up to 3 teachers per class-subject with a
  Teaching assignments page; clubs with several patrons and attendance; library barcodes, scan desk and staff borrowers;
  parent messages to a club or hostel; a Back button and unsaved-changes warning on every page.

## 10. Boarding, welfare and stores

* **Boarding & hostels:** hostels (boys/girls/mixed), rooms and beds, bed allocation with gender and capacity checks,
  boarders list (Excel), boarding fee billed per term, **exeat / leave-out passes** (request → approve with a gate code →
  out → returned), gate pass PDF, overdue returns, SMS to parents when the learner leaves and returns.
* **Discipline:** cases with category, severity, action, follow-up date, open/closed, SMS to parents, learner history.
* **Health (confidential):** health profiles (allergies, conditions, medication, emergency contact) and sick-bay visits
  with alerts; only staff with health permission see them.
* **Clubs & societies:** clubs, patrons, members and officials, activities and attendance.
* **Learner welfare record:** discipline, health, clubs and boarding on one page.
* **Stores & inventory:** items, receipts, issues, returns and stock-take adjustments; weighted average cost; bin card per
  item; reorder alerts; stock report (Excel).

## 11. Groups of schools

* A group (sponsor, diocese, chain, sub-county office) has its own admins who see a **combined dashboard**: learners,
  boarders, staff, fees billed / collected / balance, collection rate, this month's collections, last payroll and open
  discipline cases per school, with totals and Excel export.

## 12. Other modules

* Library (books, copies, loans for learners and staff, reservations, fines, **barcode labels, library cards and a scan desk**), facilities and bookings, school calendar, **reports centre**
  (36 reports in CSV/Excel/PDF), school details and letterhead.

## 13. Technical

* Python 3.13, Django 5.2, PostgreSQL; ReportLab PDFs; openpyxl Excel; WhiteNoise static files; Gunicorn.
* 210 automated tests (permissions, school isolation, finance and IPSAS, M-Pesa and bank notifications, analytics,
  timetable solver, A/B weeks and cover, payroll, loans, P9 and bank files, messaging, fee reminders, bursaries, boarding,
  welfare, stores, groups, AI grounding, trial, transport).
* A daily cron job (`python manage.py daily_jobs`, included in the Render Blueprint) sends the scheduled fee reminders.
* Deploys to Render (Blueprint included; Neon or Render Postgres), a Linux server (Nginx + systemd files included) or
  Docker. GitHub Actions run the tests on every push.

---

## Limitations — honest comparison with systems already on the Kenyan market

Established Kenyan products include **Zeraki** (Analytics, Finance, Learning), **MwalimuPlus**, **Cloud School
System**, **ShulePro**, **EBingwa**, **iOSoft**, and international products such as **Fedena**, **OpenEduCat** and
**aSc Timetables**. ElimuSuite covers a wider range of modules than most of them in one system (exam analytics + IPSAS
accounting + aSc-style timetable + payroll + resource library + AI questions), but it is new and has the following gaps:

### Track record and support (the biggest difference)
* **No installed base yet.** Competitors have years of use in hundreds of schools and have met real-world edge cases;
  ElimuSuite has been tested with automated tests and demo data only. Plan a pilot term with one or two schools.
* **No support organisation.** Competitors offer phone support, on-site training of bursars and teachers, data
  migration help and service agreements. With ElimuSuite this is your responsibility (or your team's).
* **Not yet audited.** No independent security audit / penetration test, no formal Kenya Data Protection Act (2019)
  compliance review or ODPC registration paperwork. Do these before scaling.

### Mobile and offline
* **Android app** is native for the dashboard, classes, attendance, marks, timetable, gate and library desks, fees and family screens, and opens the web system for everything else; there is **no iOS app**, only partial offline use (saved attendance, marks, scans and payments are sent later) and no push
  notifications. Several competitors have native apps for parents and teachers that work on weak connections.
* **SMS only through Africa's Talking.** WhatsApp sharing opens WhatsApp on the sender's phone (wa.me links); there is no
  WhatsApp Business API bulk sending and no USSD for parents without smartphones.

### Integrations not built
* **NEMIS / KEMIS export** (government data returns) — not built. The learner's NEMIS / UPI number is now stored on the learner profile, but there is no NEMIS upload or export file.
* **KNEC** registration / results import, **TSC** data — not built.
* **KRA iTax** and **NSSF/SHA portal** files are produced as Excel summaries, not in the official upload formats.
* **Bank APIs:** the IPN receivers follow the banks' notification styles but have **not been tested against live bank
  accounts**; each bank's sandbox and contract must be completed per school. No bank statement API pull.
* No integration with accounting packages (QuickBooks, Sage), Google Classroom/Microsoft 365, biometric attendance
  devices, smart cards or GPS bus tracking.

### Features others have that ElimuSuite lacks or has only partly
* **Boarding:** no biometric/gate-scanner integration, no meal-card or cafeteria point of sale, and no tuck shop or pocket-money till. (A visitors' book now exists.)
* **Stores:** no kitchen menu planning or per-meal consumption costing; stock is not yet posted to the general ledger.
* **Bursaries:** no automatic scholarship rules (e.g. % discounts for siblings); sponsor receipts post to the bank
  account even if the sponsor paid by M-Pesa or cash.
* **Online learning (LMS):** class work, online exams, live-class links (Jitsi, Zoom, Meet, Teams) and posted learning materials exist. The system does not host video, record lessons or run the video call itself; there is no course authoring or progress tracking.
* **Timetable:** no room-capacity optimisation, at most two weeks per cycle, no card-relation rules beyond those
  listed; the cover planner does not yet track cover-duty fairness over a term; very large schools may need a longer
  generation time.
* **Analytics:** no predictive "at-risk learner" modelling; KJSEA / KPSEA national mean benchmarking is not built in.
* **Payroll:** no leave-pay accruals; P9 follows the KRA P9A layout but is not the iTax upload file; bank bulk files are a
  generic EFT CSV — each bank's own template may need columns rearranged; TSC teachers are out of scope.
* **Groups:** the group dashboard is read-only; there is no group-level fee structure, shared staff or cross-school
  transfers.

### Operations
* Hosting, backups, monitoring, updates and uptime are your responsibility (Render/Neon make this easier but not automatic).
* Free hosting plans are not suitable for live schools (sleeping services, expiring databases, no upload disk).
* Statutory rates (PAYE, NSSF, SHA, housing levy) must be checked and updated when the law changes.
* IPSAS statements depend on correct account mapping and complete posting; an accountant must review them.

### Where ElimuSuite is ahead
* One system instead of several (many schools combine an analytics product, a finance product and aSc Timetables).
* aSc-style timetable with drag and drop and constraints built in.
* IPSAS / PSASB-format annual reports for public schools.
* Payroll for BOM and support staff with flexible statutory amounts.
* AI questions grounded in the KICD curriculum designs, with sources shown.
* Built-in resource library with M-Pesa memberships (a second income stream).
* Self-service free trial and approval flow for selling to many schools.
* You own the code: no per-learner licence fee to a vendor, and you can change anything.

## Added in this release

**Expenditure: Vehicles** (`/finance/vehicles/`)
- Fuel, repairs, servicing, tyres, insurance and licences are recorded against a vehicle as expenditure and posted to the ledger (accounts 5510 fuel, 5520 repairs and maintenance, 5530 insurance and licences).
- Fuel entries take litres and odometer, giving km per litre and fuel cost per km. The odometer cannot go backwards.
- A vehicle can be ticked "Earns income" (optional). Payments for goods carried, hire or charter are recorded against it and posted to account 4150, Vehicle hire and transport income.
- Per-vehicle cost, income and net, expiry alerts (insurance, NTSA inspection, driver licence), CSV exports. Permissions: `vehicles.view`, `vehicles.manage`.

**School setup:** MoE registration number, KNEC centre code, KRA PIN (optional, format-checked), registered name, public/private, and the registrant's role and job title.

**Families:** parent–teacher meetings (slot generation, parent booking, SMS reminders), surveys (anonymous option, results summary, CSV), consent forms (typed signature, reminders, CSV).

**Teaching:** lesson-by-lesson attendance with a "skipped while at school" report, syllabus coverage by strand and sub-strand, comment bank (picker on report cards), badges, packaged lessons, learning tools (times tables, fractions, unit converter, timers) and an AI tutor with a safeguarding flag and offline fallback.

**Finance:** overdue fees ageing, fee payment plans, funds (restricted and general, transfers), leases (IPSAS 13: operating, and finance leases with present value and interest/principal schedule). Doubtful fees is linked in the menu.

**Staff and governance:** appraisal cycles (self-assessment, appraiser rating, targets, staff response), data-protection requests (identity check, learner data export), and a filterable activity log with CSV export.

## Added: full learner profile, leaving, heatmap, performance panel, Ask, statutory returns, e-learning and school extras
All of these live in the new `schoolplus` app (plus small changes to the dashboard, payroll and menus). Database change: new tables only (`schoolplus` migration 0001) and an additive
role-permission sync (0002). Nothing existing is altered.

**Learner profile** (`/students/<id>/profile/`, permissions `learnerplus.view` / `learnerplus.manage`): NEMIS/UPI number, birth certificate number, nationality, religion, blood group,
learner category (day / boarding / day-boarding), house, previous school, special needs; **documents** (PDF, pictures, Word, Excel up to 8 MB, downloaded only through a permission-checked link,
never public); **comments** with `@username` mentions (the colleague sees them under *Comments for me*); optional subjects; leaving history.
**Leaving and clearance** (`leaving.manage`): library, fees, school property and boarding checklist with a live fee-balance and unreturned-books check; a leaving certificate (PDF, numbered LC/year/0001)
can be issued only when everything is cleared, and marks the learner Transferred, Completed or Inactive. **Alumni** page (search, filter by "Class of" year, CSV). **Optional subjects**: enrol learners per class, subject and year.

**Subject × stream heatmap** (`/analytics/heatmap/`): mean score per subject and stream for any exam, colour-coded, with the weakest two subjects per stream listed.

**Dashboard performance panel**: this term compared with the previous term: fees collected, collection rate (finance roles only), learner attendance, staff attendance, new admissions, learners who left, mean score of the term's latest exam.
A warning lists streams that have not taken today's register (weekdays after 9 am).
**Ask** (`/ask/`, the "Ask" button in the top bar): plain-words questions answered from the school's own records with no outside service: number of learners (per class), attendance today, registers not taken,
fees collected (today / this month), largest fee balances, one learner's balance, birthdays today, number of staff, learner search. Finance answers need the finance permission.

**Payroll returns** (payroll run page): CSV files for the KRA **P10** (PAYE), **NSSF**, **SHA (SHIF)** and **Housing levy** returns. The combined "Statutory returns" sheet in the Excel export already existed. The column
order follows the usual portal templates; always compare with the template currently on the portal before uploading.

**E-learning**: schedule **live classes** (a free Jitsi Meet room is created for you, or paste a Zoom / Google Meet / Teams link) and post **learning materials** (video links, website links, documents, typed notes) per class.
Learners and parents see an **E-learning** page with a Join button and the materials for their class only.

**School extras**: **staff attendance** register with a monthly report and CSV; **visitors' book** (sign in and out, badge, vehicle, CSV); **school website** (public page at `/site/<school code>/`, hidden until published, with news and an
"Apply for admission" button); **automations** (automatic SMS to a learner's guardian when a learner has been absent N days, owes more than N shillings, or has a birthday; run every morning by `daily_jobs`, or on demand;
each learner is messaged only once per repeat window).

**Still not built:** tuck shop and pocket money, NEMIS upload files, multiple campuses inside one school, video hosting, and a general-purpose AI assistant (Ask understands a fixed set of questions).

## Added: homework, exam targets, ID cards, approvals inbox and cash-flow forecast
**Homework** (`/teaching/homework/`, permission `homework.manage`; learners and parents use *Homework* in the portal): a teacher sets homework for a class (or one stream) with a due date, instructions, an optional worksheet file and a
mark total; learners, or a parent for them, hand in typed text, a file or both; the teacher sees who has handed in, who is missing and who is late, enters a mark and written feedback, and the learner and parent see both.
Late work is flagged from the time of hand-in. Work can be changed until it is marked, then it is locked. Files download only through permission-checked links (the teacher, and the child's own parent or the learner).
**Exam targets** (`/analytics/targets/`, `targets.manage`): set a target mean score (percent) per subject, for the whole class or for each stream; *Targets vs results* (`/analytics/targets/compare/`) shows target, actual and gap per
subject with a bar chart, subjects on target per stream, and a per-stream summary; the **heatmap** has a "Gap to target" mode (green on or above target, amber up to 5 points below, red more than 5 below) and a target-versus-actual chart.
**Learner ID cards** (`/people/id-cards/`, `gate.view`): bank-card size, ten to an A4 sheet; front with school logo, photo, name, admission number, class, validity, QR code and Code128 barcode of the admission number; optional back side
(return details, barcode, signature line) mirrored for double-sided printing; filter by class, stream or a list of admission numbers; a one-click card on each learner's profile. The older Gate card page now prints the same design.
**Approvals inbox** (`/approvals/`, `approvals.view`): one page listing what waits for the signed-in person: staff leave, payroll runs, payment vouchers, purchase orders, budgets and exeats, each with who, how much and how long it has
waited. Each row opens the item's own page, where the existing rules apply (approval limits, nobody approves their own request); nothing is approved from the inbox. Own leave and own vouchers are left out, and items above the person's
approval limit are marked. Bursary awards have no approval step in this system, so awards still waiting for sponsor money are listed as follow-ups.
**Cash-flow forecast** (`/finance/forecast/`, `finance.view`): an estimate of month-by-month fee income (expected, pessimistic, optimistic) against payroll and other spending, with running cash from an optional opening balance, a chart and an
on-page explanation of the method: same months last year adjusted for the recent trend, capped by what is owed plus last year's billing; payroll from the latest run; expenses from the last six months. It is an estimate and says so.
