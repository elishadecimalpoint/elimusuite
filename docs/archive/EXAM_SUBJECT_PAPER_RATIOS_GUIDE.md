# ElimuSuite: Subject Paper Ratios

This version adds configurable subject-paper templates for a CBC/CBE-oriented assessment workflow, inspired by the supplied reference.

## Screen and permissions

- Open **Examinations → Subject Paper Ratios** or visit `/examinations/subject-paper-ratios/`.
- The listing groups papers under each subject and shows the paper name, maximum marks (`Paper Out Of`) and ratio.
- The form allows the examination officer or a school administrator with `exams.create` permission to add, edit, or delete paper definitions.
- Teachers can enter marks but cannot administer paper ratios unless separately granted the exam-configuration permission. These permissions are checked on the server, not only by hiding links.
- A paper with recorded marks cannot be deleted. Its maximum mark and ratio cannot be changed after marks exist; this protects the historical calculation. The label can still be edited.

## Weighted score calculation

Each assessment has a scoring method. For **One overall score per subject**, configured paper templates are ignored and the teacher enters one score per subject. For **Paper-by-paper scores**, the mark-entry page shows a separate input for each configured paper and validates it against that paper's maximum marks. Subjects with no configured paper definitions still accept one overall mark, even in a paper-scored assessment.

For each paper:

`paper percentage = raw score / paper maximum marks × 100`

The subject percentage is calculated as the weighted average:

`subject percentage = Σ(paper percentage × ratio) / Σ(ratios)`

ElimuSuite scales that percentage to the examination's configured maximum mark and stores the resulting subject score in the existing `Mark` record, so existing result sheets and CSV exports continue to work. A final subject score is calculated only after every configured paper for that student has a mark. Blank input cells leave previously recorded paper marks unchanged. Until all papers are marked, a stale legacy subject total is removed so it is not mistaken for the new calculated result.

Example from the supplied reference: if English Paper 1 is out of 60 with ratio 3, Paper 2 is out of 80 with ratio 4, and Paper 3 is out of 80 with ratio 4, scores of 30, 40, and 40 each represent 50%; the weighted subject score is therefore 50/100.

## Migration and tests

Paper templates use migration `0004_subject_papers`; the CBE assessment type and scoring choices use migration `0005_cbc_assessment_options`. These depend on `0003_school_registry_rbac_transport`. Apply them only when the installed code includes these migrations and no conflicting migration number exists. Do not combine this branch blindly with an unrelated migration also numbered `0003`; reconcile migration branches first.

Run locally:

```bat
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --plan
python manage.py migrate
python manage.py test
```

The package has been syntax/static checked. Django's database-backed tests were not executable in the build environment, so local tests remain required.

The default weighting ratio is 1.00. Leave it blank or set it to 1 for one paper. For multiple papers, enter relative weights such as 3, 4 and 4. Existing assessments with recorded paper marks are migrated to paper-by-paper mode; other existing assessments retain the single-score default. Configure achievement names and interpretation text using your school's approved CBE assessment policy. This workflow is CBE-oriented, but does not yet implement every learner-level competency/strand/rubric reporting requirement.
