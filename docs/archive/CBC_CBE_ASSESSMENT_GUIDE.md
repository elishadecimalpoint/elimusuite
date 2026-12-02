# ElimuSuite CBC/CBE Assessment Update

## What changed

- Assessment categories now cover Continuous Assessment Tasks/Tests, School-Based Assessment, Summative Assessment, Practical/Performance Tasks, Projects/Portfolios, Observation/Checklists, Oral/Presentations, and Other Competency-Based Assessment.
- Each assessment chooses a scoring method: one overall score per subject, or paper-by-paper scores using the subject's configured paper structure.
- In paper mode, subjects without configured papers continue to accept one overall subject score. Subjects with configured papers record each paper separately. The weighted subject aggregate is generated only when all configured papers have marks.
- Paper weight can be left blank; it defaults to 1.00. For a single paper, use a ratio of 1. For multiple papers, set relative weights such as 3, 4, 4. The calculation normalizes each paper by its maximum mark, applies ratios, and scales the result to the assessment's maximum score.
- Existing examinations with paper marks are migrated to paper-scoring mode automatically. Other existing assessments default to one overall score.
- Grading bands are described as achievement levels/interpretations. Configure names, ranges and descriptors according to the school's approved assessment policy; this patch does not impose a national grading scale.

## Installation

1. Back up `db.sqlite3` and your source files.
2. Extract the patch's source files into the existing project root, preserving `.env`, `.venv`, media and the database.
3. Confirm that `school/migrations/0004_subject_papers.py` exists and that no separate migration already uses number `0005`. If a different `0005` exists, stop and reconcile the migrations first.
4. Run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, `python manage.py migrate --plan`, review the plan, then `python manage.py migrate` and `python manage.py test`.
5. In Create Assessment, choose the CBE assessment type and scoring method. Use one overall score for a single-score task. Use paper-by-paper scoring for assessments where one or more subjects need configured papers/ratios. For a paper-based assessment, subjects with no configured papers still use one overall mark. Set an assessment to one overall score to ignore all configured paper templates for that particular assessment.

This update makes examination setup more flexible and CBE-oriented; it does not claim to implement every CBE competency/strand/portfolio reporting requirement.
