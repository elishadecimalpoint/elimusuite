# ElimuSuite v3.5: CBC-first structure, written and project marks, papers per class

Upgrade: replace the code, then `python manage.py migrate` and `python manage.py collectstatic --noinput`.
Existing schools keep their data. A *Comprehensive* school becomes Primary + Junior, and a *Senior* school becomes Senior.

## School category (Primary / Junior / Senior)
* When a school registers (and when the platform owner creates one), it ticks one, two or all three categories:
  **Primary school (PP1 – Grade 6)**, **Junior school (Grade 7 – Grade 9)** and **Senior school (Grade 10 – Grade 12)**.
* The categories decide which grades the school can register. Learners, promotions and class lists only offer those grades.
* They can be changed later under **School → School details**.

## Registering classes (School → Classes & streams)
* Choose the **grade** (PP1 … Grade 12, limited to the school's categories), then type the class name, e.g. **Yellow**, giving **Grade 7 Yellow**.
* Several at once: `Yellow, Blue, Green`.
* The grade and its level (Pre-primary, Primary, Junior, Senior) are created automatically.
* An empty class can be deleted.

## Written exam, project, or both
* Each exam chooses what is assessed: **one written exam per subject**, **project marks only**, or **written exam and project**, with weights (default 70 / 30) and separate maximum marks for each part.
* A new **Enter marks** page (Assessments → Enter marks):
  * Grid per subject and class, showing the written mark, the project mark and the calculated subject score.
  * **X** marks a learner absent and **Y** marks an irregularity. Neither is counted in means or positions; both show on merit lists and result slips.
  * **Excel upload**: download a template for one subject or all subjects (one sheet each), fill it in, and upload it. The template carries each learner's admission number, and rows that don't match a learner are reported and skipped.
  * If only one part of a "both" exam has been entered, the subject score uses that part until the other is added.
* Subject analysis now shows X / Y counts. Paper-by-paper scoring (subject papers with ratios) still works as before.

## Grading: the attached CBC system
* **CBC** is the default scale for PP1 – Grade 12: EE1 85–100 (8), EE2 73–84 (7), ME1 61–72 (6), ME2 50–60 (5), AE1 37–49 (4), AE2 25–36 (3), BE1 13–24 (2), BE2 0–12 (1), plus X (absent) and Y (irregularity) at 0 points.
* Existing built-in CBC schemes are updated automatically. KCSE 12-point stays available for non-CBC classes (e.g. Form 4).
* The grading page shows Low / High / Grade / Points like your screenshot; only "Low" is typed in, and "High" follows from the band above.
* Report-card levels use the same cut-offs.

## Papers to be sat per class
* **Exam analytics → Grading & ranking → Papers per class.** For each class, set the number of papers learners sit, the minimum papers to be ranked, and the compulsory papers (e.g. Grade 10: 7 papers with English, Kiswahili, Core Mathematics and CSL compulsory).
* Mean points and positions count those papers (compulsory first, then the best of the rest).
* Learners who sat fewer papers are listed in a warning on the analysis page so missing marks can be chased. The marks entry page shows the number of papers for the class.
* Only exam analysis admins can change it. Classes without a rule use the school default.

## Who sets it: principal-appointed analysis admins
* The **Principal**, **Deputy Principal**, **DOS** (and Examination Officer / School Administrator) are exam analysis admins through their roles.
* New tab **Grading & ranking → Analysis admins**, for the Principal and School Administrator only (new permission *Appoint exam analysis admins*). It lists staff with the access their role gives, and the Principal can add **View analysis** or **Analysis admin** for anyone else, e.g. a Head of Department, or remove it again.

## Demo: ElimuAcademy
* The demo school is **ElimuAcademy**, offering all three categories, with every grade from PP1 to Grade 12 as Yellow and Blue classes and CBC learning areas per level.
* New learner names throughout.
* Grade 10 has Yellow, Blue and Green (96 learners, CBC senior subjects, written + project exams, and a 7-papers rule). Grade 7 has 20 learners.
* New logins: `deputy` and `dos` (password `DemoPass!2026`), as well as `admin`, `principal`, `bursar`, `teacher`, `learner` and `parent`.

## Tests
* 8 new tests (131 in total, all passing). They cover the CBC scale boundaries, written/project weighting and X/Y, the marks entry page and an Excel round trip, categories limiting grades, class registration, registration with categories, papers per class in analysis, and the principal appointing an analysis admin (and the DOS not being able to).
