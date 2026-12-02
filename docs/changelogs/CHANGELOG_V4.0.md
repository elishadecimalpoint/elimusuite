# ElimuSuite v4.0

## Timetable generator (aSc-style) — Teaching → Timetable generator
* Timetables per term with bell-time templates (Secondary/Junior 9 × 40 min, Primary 8 × 35 min, Pre-primary) or copy an existing one.
* Lesson cards: subject, teacher, one or more classes (joint lessons), lessons per week, double lessons, special room (labs, computer room).
  Fill all cards in one step from Exam analytics → Subject teachers.
* Teacher availability grid and maximum lessons per day.
* Generator: no class, teacher or room clashes; doubles in back-to-back periods never across a break; availability and daily limits;
  locked lessons kept; then spreads subjects across the week, balances days, avoids teacher gaps and late doubles. Unplaced lessons are listed with the reason.
* Class, teacher and room views with click-to-move (clash-checked) and lock; master timetable by class or by teacher.
* PDFs: class timetables, teachers' personal timetables, room timetables, A3 master summary (classes or teachers).
* Publish: the published timetable feeds the Timetable page, and teachers, learners and parents see "My timetable".

## Free resources for school-registered teachers
* Principal, Deputy, DOS, Examination Officer and School Administrator can register teachers (Staff → Register teachers).
* Any active staff member of an active school uses the resource library free (platform owner can switch this off).

## Payroll — support staff and BOM teachers
* Pay details per person (category, basic, KRA PIN, NSSF, SHA, bank / M-Pesa), recurring allowances and deductions with end dates.
* Monthly runs with one-off items (overtime, advances), recalculation, approval by the principal, mark as paid → general ledger
  (salaries expense; PAYE, NSSF, SHIF, housing levy and other deductions payable; bank / M-Pesa / cash).
* Kenyan 2026 rates (editable): PAYE bands, KES 2,400 relief, NSSF 6% to KES 108,000, SHIF 2.75% (min 300), housing levy 1.5% + 1.5%;
  NSSF, SHIF and housing levy reduce taxable pay. Example KES 100,000 gross → PAYE 19,308.35.
* Payslip PDF (one or all), register PDF, Excel (register, bank & M-Pesa list, statutory returns). Staff see "My payslips".

## Report forms and class lists
* Print report forms for one learner, a stream or a whole class as one PDF: end-of-term CBC report cards or exam report forms.
* Class lists by stream or whole class (one page/sheet per stream): pick columns, blank mark columns with a heading, sort, portrait/landscape, PDF or Excel.

## Messages to parents
* Send information, exam results and fee balances — one, any two or all three — to the parents of one learner, a class, a grade or the whole school.
* Each parent gets their own child's results (scores, grades, mean, position if allowed) and balance with how to pay; information-only goes once per parent.
* Information messages (e.g. Academic Day) automatically tag the class teachers of the classes concerned and all school admins; they see it under Notices (and by SMS).
* Preview before sending; delivery report per parent; parents read messages under "Notices from school".

## AI question generator
* Questions built strictly from curriculum designs and notes in the resource library (platform and the school's own uploads). Every question cites the document, page,
  sub-strand and the outcome/content it is based on; AI output without a valid source is discarded.
* Upload a curriculum design or notes (PDF, Word, PowerPoint, text) straight from the generator.
* Review, edit marks, remove; PDF question paper + marking scheme; add to an online exam.
* Without an AI key, an offline generator builds fill-in, true/false, multiple-choice and structured questions from the documents.

## Free trial and approval
* Self-registered schools start a one-month free trial (SCHOOL_TRIAL_DAYS). When it ends the school is paused as "awaiting payment";
  the school sends its payment reference; the platform owner verifies payment and approves. The owner can also extend a trial.
* Daily cron: `python manage.py expire_trials` (the check also runs automatically once an hour).

## Paybill and bank accounts
* Schools enter their paybill (Fees → M-Pesa) and bank accounts (KCB, Equity, Co-op, NCBA, Absa, Stanbic, DTB, Family, I&M, National, other).
* Parents see how to pay on their fees page.
* Bank payment notifications (IPN) from KCB Buni, Equity Jenga, Co-op Bank Connect and other banks with callback APIs are receipted automatically to the learner
  (reference = admission number, also "ACCOUNT#ADMNO"); optional shared secret / HMAC; duplicates ignored; unmatched payments matched by the bursar.

## Transport (independent module)
* Routes with a one-way charge. Tick "Uses school vehicle" and the route on registration or the learner's profile.
* Term charge = one-way charge × 2 × (term days − 1), e.g. KES 100 × 2 × 89 = KES 17,800; morning-only or evening-only × 1.
  It is added to the learner's fee balance (statement, arrears, parent portal, M-Pesa and messages). Bulk "Bill term" for all riders.
