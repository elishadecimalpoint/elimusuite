# ElimuSuite rollout guide

A practical plan to take ElimuSuite from this zip to live schools. Follow the phases in order; tick each box.
Technical commands for each hosting option are in `DEPLOYMENT.md`.

---

## Phase 0 — Decide (1 day)

| Decision | Recommended | Notes |
|---|---|---|
| Hosting | **VPS** (2 vCPU, 4 GB RAM, 80 GB SSD, Ubuntu 24.04) in Nairobi or Europe, or **Render** (paid web + paid Postgres) | One server comfortably runs 20–50 schools. Scale up the server before adding more. |
| Domain | e.g. `app.elimusuite.co.ke` (system) and the same domain for `/resources/` (library) | Get a `.co.ke` domain from a KENIC registrar. |
| Uploads | Persistent disk to start; S3-compatible bucket (Cloudflare R2 / AWS S3) when files grow | Set `USE_S3=1` and the S3 variables. |
| Email | Google Workspace, Zoho or Brevo SMTP | Needed for password resets. |
| SMS | Africa's Talking | Without keys, SMS is simulated only. |
| Backups | Nightly `pg_dump` and media copy, **kept off the server** | Test a restore before go-live. |

## Phase 1 — Install on the server (½ day)

- [ ] Create the server and point the domain's DNS `A` record at it.
- [ ] Follow **DEPLOYMENT.md → Option B (VPS)** or **Option A (Render)**.
- [ ] `.env`: set `DJANGO_DEBUG=0`; strong `DJANGO_SECRET_KEY` and `FIELD_ENCRYPTION_KEY` (store both in a password manager: **losing the encryption key means re-entering every M-Pesa key**); `DJANGO_ALLOWED_HOSTS`; `DJANGO_CSRF_TRUSTED_ORIGINS=https://your-domain`; `PUBLIC_BASE_URL=https://your-domain`; `MEDIA_ROOT`; email and SMS keys.
- [ ] `python manage.py migrate` → `python manage.py collectstatic --noinput` → `python manage.py createsuperuser` (this is **you**, the platform owner).
- [ ] HTTPS via certbot (VPS) or Render's custom domain; then `DJANGO_SECURE_SSL_REDIRECT=1` and `DJANGO_HSTS_SECONDS=31536000`.
- [ ] `python manage.py check --deploy` shows no serious warnings.
- [ ] Open `https://your-domain/health/` → `ok`.
- [ ] Nightly backup cron is set; download one backup and restore it to a test database.

**Do not run `seed_demo`, `seed_exam_demo` or `seed_library` on the live database.** Use a separate test install for demos and training.

## Phase 2 — Set up the platform (½ day, platform owner)

- [ ] **Library & members → Settings**: library name, tagline, WhatsApp number, support email.
- [ ] Membership M-Pesa: create a Daraja app, test in **sandbox** (shortcode 174379), then go live with your own paybill or till. Tick *M-Pesa active* only when it works.
- [ ] Check the membership plans (299 / 599 / 949 / 1,499) and edit them if needed.
- [ ] Upload the first resource collections (Manage → New collection). Start with what sells: current-year exams with marking schemes, schemes of work, lesson plans and county mocks.

## Phase 3 — Onboard the first (pilot) school (1–2 weeks)

Pick one friendly school. Do this with the principal, DOS and bursar in the room.

**Week 1 — set-up**
- [ ] The school registers at `/schools/register/`, ticking its categories (Primary PP1–Grade 6, Junior Grade 7–9, Senior Grade 10–12), or you create it under Platform schools. Approve it and verify payment.
- [ ] **School details**: name, logo, KNEC code, county, head teacher, phone, email.
- [ ] **Users & roles**: create accounts and assign roles: Principal, Deputy Principal, DOS, Bursar, Examination Officer, Teachers. Give exam analysis to anyone else who needs it (extra permission *Exam analysis admin*).
- [ ] **Term dates & setup** or **Exam analytics → Exam planner → New academic year**: the year plus Term 1, 2 and 3 dates.
- [ ] **Classes & streams**: choose each grade and type its class names (e.g. Grade 7 → `Yellow, Blue`). Add subjects (learning areas) with short codes and assign them to grades.
- [ ] Import learners (Learners → Import CSV) and link parents with phone numbers.
- [ ] Staff list, then **Exam analytics → Grading & ranking → Subject teachers** per stream.
- [ ] **Grading & ranking**: confirm the CBC cut-offs with the DOS. Under **Papers per class**, set the papers each class sits and the compulsory papers (e.g. Grade 10: 7). Choose whether families see positions.
- [ ] The Principal appoints any extra analysis admins (e.g. HODs) under **Grading & ranking → Analysis admins**.
- [ ] Fee structures per class and term, then raise the term's fee charges.

**Week 2 — first real cycle**
- [ ] **Exam planner**: create Opener, Mid-term and End-term for every class for the current term. On each exam, choose *written exam*, *project* or *both* (with weights).
- [ ] Teachers enter marks (Assessments → Enter marks) on screen or by **Excel upload**, using X for absent and Y for irregularity. The DOS uses the "fewer papers than required" warning on the analysis page to chase missing marks.
- [ ] DOS opens **Exam analytics** → the Opener exam: reviews the merit list, subjects, streams and teachers; picks the **official comparison** (e.g. last term's End-term); downloads the **analysis report PDF** for the staff meeting and **result slips** for the classes.
- [ ] Bursar: receipting (cash, bank, M-Pesa), the arrears list and fee statements.
- [ ] Turn on the school's fee M-Pesa (sandbox → live) when the bursar is comfortable.
- [ ] Parents log in (portal): report cards, performance, fees and pay with M-Pesa.

**Pilot exit criteria** (all must be true before onboarding more schools)
- [ ] One full exam cycle analysed and shared without errors in positions or grades (spot-check 10 learners by hand).
- [ ] One week of fee receipts reconciles with the bank and M-Pesa statements.
- [ ] Backups restore correctly.
- [ ] The principal would recommend it.

## Phase 4 — Finance and IPSAS (when the school uses Accounts)

- [ ] Chart of accounts: Chart and budgets → *Add IPSAS starter accounts*; check each account's IPSAS line with the accountant.
- [ ] Opening balances as journals at the start of the financial year (1 July for public secondary schools).
- [ ] **Fixed asset register**: land, buildings, vehicles, ICT, furniture as *opening balance* assets.
- [ ] Grants & capitation recorded as they arrive (conditional grants as liabilities until conditions are met).
- [ ] Monthly: close the financial period after review. At year end: run depreciation and post impairment, then the **annual report** (PDF/Excel) goes to the accountant and the Board.

## Phase 5 — Scale out (ongoing)

- [ ] Prepare a 2-page quick guide per role (Principal / DOS, Bursar, Teacher, Parent) using screenshots from your test install.
- [ ] Onboard schools in batches of 3–5. Each takes about one week, following Phase 3.
- [ ] Offer school **library licences** (Library & members → School licences) as an add-on.
- [ ] Monitor weekly: `/health/`, disk space, backup success, failed M-Pesa callbacks (Library & members → Payments; Fees → M-Pesa → Needs matching).
- [ ] Each term: restore a backup to a test database, update the server (`apt upgrade`), and apply ElimuSuite updates (back up → replace code → `migrate` → `collectstatic` → restart).

## Phase 6 — Android app

- [ ] Connect GitHub to the project, push the code and let `.github/workflows/android-apk.yml` build the APK.
- [ ] Point the app at your domain: change the default `elimuBaseUrl` in `android/app/build.gradle.kts` (or pass `-PelimuBaseUrl=https://your-domain` when building).
- [ ] Share the APK with pilot users. Publish to Google Play later (needs a developer account and a signing key; see `android/README.md`).

---

## Go-live checklist (print this)

| ✔ | Item |
|---|---|
| ☐ | HTTPS works; HSTS on; `check --deploy` clean |
| ☐ | `DJANGO_DEBUG=0`; secrets stored safely; `.env` not in Git |
| ☐ | Nightly backups running **and a restore tested** |
| ☐ | Email sending works (password reset test) |
| ☐ | Fee M-Pesa tested end-to-end in sandbox, then live |
| ☐ | Membership M-Pesa tested (if selling the library) |
| ☐ | Grading cut-offs confirmed by the DOS |
| ☐ | Roles assigned; exam analysis given only to the right people |
| ☐ | Pilot school exit criteria met |
| ☐ | Support channel ready (WhatsApp number set in Library settings) |

## Support playbook

| Problem | Where to look / what to do |
|---|---|
| "I can't see Exam analytics" | Give the user a Principal / Deputy / DOS role, or the Principal adds them under Grading & ranking → Analysis admins |
| A grade is missing when adding learners | School details → tick the category (Primary / Junior / Senior), then register the class under Classes & streams |
| Upload says rows were skipped | The admission numbers in the sheet don't match learners in that grade; download a fresh template |
| Wrong positions | Check Grading & ranking (best-N, compulsory subjects, ranking basis) and missing marks |
| Wrong comparison | The analysis admin re-chooses the official comparison on the exam's page |
| M-Pesa paid but no receipt | Fees → M-Pesa → Needs matching (fees) / Library & members → Payments (memberships) |
| Member forgot password | Recovery with the phone number and M-Pesa code at `/membership/recover/` |
| Locked month needs a correction | Accounts → Financial periods → Reopen (then close again) |
| Server slow | Check RAM/CPU; raise Gunicorn workers in `gunicorn.conf.py`; upgrade the server |

## v4.0 additions — what to set up

1. **Free trial:** set `SCHOOL_TRIAL_DAYS`, `PLATFORM_PAYBILL`, `PLATFORM_SUBSCRIPTION_PRICE`, `PLATFORM_CONTACT` in `.env`. Add a daily cron:
   `python manage.py expire_trials`. Approve paying schools under Platform → Schools (Verify payment → Activate) or extend a trial there.
2. **Timetable:** DOS / Deputy → Timetable generator → New timetable → check bell times → Lessons (fill from Subject teachers) → Teachers (availability) →
   Rooms → Generate → review, move/lock → Publish → print PDFs.
3. **Payroll:** Bursar → Payroll → Statutory rates (check) → Staff pay details (add support staff and BOM teachers) → Prepare month → Principal approves →
   Bursar marks paid (posts to the ledger) → print payslips; Excel for the bank and statutory returns.
4. **Transport:** Transport → Routes & charges (one-way charge per route) → tick "Uses school vehicle" on each rider's profile → Learners on transport → Bill term.
5. **Banks:** Fees → Paybill & banks → add each account; for API banks enter the keys from the bank and give the bank the IPN URL shown. Test with the bank's sandbox.
6. **Messages to parents:** People → Message parents. Set Class teachers (Report cards → Class teachers) first so tagging works. Configure Africa's Talking for real SMS.
7. **AI questions:** upload the KICD curriculum designs per grade and subject (Teaching → AI question generator → Upload). Add `AI_API_KEY` for AI questions.
8. Demo data is for local testing only: `seed_demo`, `seed_exam_demo`, `seed_timetable`, `seed_v4_demo`. On the live server schools start their own free trial from the sign-in page.
