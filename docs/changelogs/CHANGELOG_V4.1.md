# ElimuSuite v4.1

## Payroll: enter PAYE, SHA, NHIF (and NSSF) amounts
* Each person's pay details have PAYE, SHA/SHIF, NHIF and NSSF amount boxes. Blank = calculated from the statutory rates;
  any amount from 0 upwards = deducted exactly (0 for exempt staff, or the figure from an existing payslip).
* Each month: Payroll → month → "Enter PAYE / SHA / NHIF for this month" — one table for all staff; blank boxes fall back to the
  standing amount or the calculation (shown in grey).
* NHIF appears on payslips, the register (PDF/Excel), statutory returns and posts to "NHIF payable" in the ledger.

## Free trial instead of a demo
* The sign-in page now offers "Start your free trial": schools register and use the full system with their own real data
  for the trial period (SCHOOL_TRIAL_DAYS, default 30). No demo accounts are needed in production.
* Trial schools see a banner with days left and a **Set-up checklist** (/getting-started/): school details, term dates, classes,
  subjects, learners, parents, staff, users, fee structure, M-Pesa and banks, transport, timetable, exams, payroll.
* The demo seed commands remain for local testing only (do not run them on the live server).

## Timetable: drag and drop and constraints (aSc-style)
* Drag a lesson: every slot turns green (free) or red (would clash — hover for the reason). Drop to move; drop on another single lesson of the
  same class to swap; drag to "Lessons to place" to take it off; drag from the tray back onto the grid. Double-click to lock.
  On phones and tablets: tap a lesson, then tap a green slot.
* Days & periods: quick set-up — days per week (1–7), periods per day, lesson length, start time and up to four breaks/lunch.
* Constraints tab: most lessons a teacher may have in a day; fewest lessons on a day a teacher comes in; most lessons a class may have in a day;
  subject rules — two subjects must not follow each other (optionally even across a break) or must not be on the same day, for all classes or one grade.
* Per-teacher maximum and minimum (Teachers tab) override the school-wide limits. Maximums and subject rules are never broken by the generator or by drag
  and drop; the minimum is aimed for and any day that falls short is listed after generating.
