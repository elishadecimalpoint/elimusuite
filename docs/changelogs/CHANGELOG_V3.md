# ElimuSuite v3 — changes from v2_fixed

Base: `ElimuSuite_v2_fixed.zip` (the newest of the four packages; it contains everything in Upgrade_Pack_v2 plus three fixes).
For the first time, v2 was installed and run on PostgreSQL 16, and all 43 original tests passed.

## Bugs found in v2 and fixed

| # | Problem | Impact | Fix |
|---|---|---|---|
| 1 | `collectstatic` failed: Bootstrap files referenced missing `.map` files | **Deployment would fail** on Render/any host | Removed the source-map references |
| 2 | Expenses categorised "Salaries" posted to *Administration expenses* (matcher looked for "salary", not "salaries") | Wrong expense classification in ledger and statements | Matcher now covers salar-, payroll, NSSF, NHIF/SHIF, PAYE |
| 3 | Every expense was credited to the **bank** account even when paid in cash or M-Pesa | Cash and M-Pesa balances wrong | New *Payment method* on expenses drives the posting (existing records default to Bank) |
| 4 | No request-level database transactions | A refused ledger posting could leave a saved expense with no journal | `ATOMIC_REQUESTS` on: failures roll back completely and show a clear message |
| 5 | "No permission" pages were bare text | Poor user experience | Styled access-denied page naming the missing permission |

## New

* **New design**: grouped sidebar (Teaching, People, Fees, Accounts, School), light/dark mode, collapsible navigation, phone layout, learner/people search (Ctrl K). The module *search* you asked to remove stays removed; this searches records only.
* **Report cards (CBC)**: generate per class/stream; learning-area levels calculated from the term's marks (8-level KNEC scale); 7 core competencies and 7 values rated; class teacher and head teacher remarks; "Still missing" checklist; attendance and next-term date; draft → ready for review → publish (principal/admin only) → frozen snapshot; withdraw; bulk publish; A4 PDF with letterhead, QR code and DRAFT watermark; **public verification page** (`/verify/<code>/`); parents download published cards.
* **Online exams**: designer, preview (stepper like your screenshot), settings, JSON editor; 6 question types; self-marking; teacher marking of essays; practice mode (unlimited attempts) vs official (one attempt); timer with autosave and auto-submit; open/close windows; shuffle; results with CSV export; scores optionally copied into an assessment as marks; **AI question drafting** (teacher reviews before import).
* **Curriculum**, **Lesson plans** (with review), **Class work** (attachments, hand-in, marking, late flag).
* **Admissions**: public online form per school (`/apply/<school id>/`) with document upload and spam honeypot; pipeline statuses; one-click enrolment creating learner, guardian and admission number.
* **Leave**, **Messages**, **Facilities & bookings**, **School calendar**, **School details** (letterhead, logo, KNEC code).
* **Finance** (see CHANGELOG_V3.2.md for the annual report pack): IPSAS statements (5) with Excel export; chart of accounts with IPSAS line mapping and starter accounts (capitation, PPE, depreciation…); budgets with original vs final (revised) amounts; financial periods that lock postings; student credit balances shown as *fees received in advance* (liability); bank statement CSV import with reference matching.
* **M-Pesa (Daraja)**: encrypted credentials; STK push from bursar and from the parent portal; C2B confirmation/validation callbacks; idempotent auto-receipting with allocation and ledger posting; tolerant account-number matching; unmatched queue; manual code entry; M-Pesa statement import.
* **Transport**: pickup points with their own termly price. **Library**: fine rate, overdue list with suggested fines, bill fines to fee statements.
* **Security**: uploads are never public. Logos are open; learner photos need a signed-in user from the same school; class work, admissions and leave files are served only through permission-checked views. Upload type and size limits; HSTS/secure cookies settings; callback token + optional IP allow-list.
* **Deployment**: Dockerfile, `render.yaml`, `build.sh`, Gunicorn config, Nginx + systemd files, nightly backup script, optional S3 storage, SMTP email, structured logging.
* **Tests**: 81 in total (43 original + 38 new).

## New permissions (added to existing roles automatically)

`reportcards.view/edit/publish`, `onlineexams.manage`, `curriculum.view/manage`, `lessonplans.manage/review`, `classwork.manage`, `admissions.manage`, `leave.request/approve`, `messages.use`, `facilities.view/manage`, `calendar.view/manage`, `budgets.manage`, `mpesa.manage`, `ai.use`.
Teachers can edit report cards but not publish them; bursars and librarians cannot see report cards or exams; only finance roles see statements and M-Pesa.

## Still to verify on your side before live use

1. Migrate a **copy** of your real data and compare record counts.
2. Walk through each role with real staff accounts.
3. Accountant review of the chart-of-accounts mapping and a full reconciliation of one month.
4. M-Pesa sandbox end-to-end, then Safaricom Go-Live.
5. Print a report card and confirm the layout meets your school's requirements.
