# ElimuSuite v3.4: In-depth exam analytics and exam planner

Upgrade: replace the code, then `python manage.py migrate` and `python manage.py collectstatic --noinput`.
Demo (test database only): `python manage.py seed_exam_demo` after `seed_demo`.

## Who can do exam analysis
* New permissions: **View exam analysis** (`analytics.view`) and **Exam analysis admin** (`analytics.manage`).
* New ready-made roles: **Deputy Principal** and **Director of Studies (DOS)**. Both, plus the Principal, Examination Officer and School Administrator, are analysis admins.
* Anyone else (e.g. an HOD) can be given either permission under **Users & roles → extra permissions**.
* Teachers no longer see whole-school analysis unless granted. Families see only their own child.

## Exam planner (`/analytics/planner/`)
* **New academic year in one form**: the year name and the dates of Term 1, Term 2 and Term 3 (checked to be in order).
* Add a missing term to an existing year (up to three).
* For each term, a grid of **classes × Opener / Mid-term / End-term**: tick and create in one click, with suggested dates (editable) and the maximum mark. Existing exams are never duplicated.
* Exams carry a new **Exam** field (Opener, Mid-term, End-term, CAT, Mock, Other), also on the normal assessment form.

## Comparison exam chosen by the admin
* On any exam's analysis, an analysis admin picks **any exam** to compare with: the previous term's End-term, another class's exam, a joint mock and so on. It shows as a preview first, then **Make this the official comparison**. "No comparison" is also an option.
* The official comparison is used by everyone: viewers, the merit list, deviations, most improved / dropped, result slips, the PDF report and the family portal. Viewers see which exam it is and that the admin chose it.
* With no choice saved, the exam sat just before is used.

## Exam analysis (`/analytics/exam/<id>/`)
* **Headline figures**: mean points, mean grade, deviation, entries, mean %, top learner, target.
* **Merit list**: overall and stream positions with standard tie handling (1, 2, 2, 4); every subject's score and grade; total marks and points; mean points and grade; deviation and position change. Subjects not counted in best-N are shown faded. Filter by stream.
* **Subjects**: rank, entries, mean score, mean %, mean points, grade, previous mean and deviation, target, pass rate, highest and lowest, standard deviation, teachers. Also grade distribution per subject, subject means by stream as a heat map, and the top 3 per subject.
* **Streams**: ranking, class teacher, mean, grade, deviation, top learner, grade distribution, top 5 per stream.
* **Teachers**: summary per teacher and subject × stream ranking with deviation. Subject teachers come from Grading & ranking → Subject teachers; otherwise the teacher who entered the marks is used.
* **Gender**: girls versus boys overall and per subject, with the gap.
* **Improvement**: counts improved, dropped and unchanged, plus the top 10 most improved and most dropped.
* **Downloads**: analysis report PDF (board-ready, with charts), merit list PDF and Excel, full analysis Excel (summary, merit, subjects, streams, teachers, improvement), and result slips PDF (A5, one per learner, for a stream or the whole class).

## Trends and learners
* **Trends** (`/analytics/trends/`): class mean points across exams for one year or all years, subject trends (pick subjects to compare) with a heat-map table and change, and stream trends.
* **Learner performance** (`/analytics/student/<id>/`): mean points against the class mean, subjects over time, position over time, strengths and weaknesses, exam history with positions, a subject-by-exam heat map, and a result slip for any exam. Parents and learners reach it from **Portal → Performance**; showing positions to families is a setting.

## Grading & ranking (`/analytics/settings/`)
* Ranking by mean points, total marks or mean %; **best N subjects** with **compulsory subjects** (e.g. best 7 with Mathematics, English and Kiswahili); minimum subjects to be ranked; show positions and class size to families.
* Grading schemes: **KCSE 12-point** (A 80 … E) and **CBE 8-level** (EE1 90 … BE2) templates. Edit cut-offs, points and remarks; assign schemes to classes; add subject-specific scales.
* Subject teachers per stream, and target mean points per class and per subject (value added).

## Other
* Dashboard (`/analytics/`): each class's last 6 exams with a mean-points chart.
* The assessment results page links to the full analysis. Charts are built-in SVG, so they work offline and print cleanly.
* Results are cached and refresh automatically when marks or settings change. A 100-learner, 9-subject exam computes in about 0.3 s.
* 11 new tests; 123 in total, all passing.
