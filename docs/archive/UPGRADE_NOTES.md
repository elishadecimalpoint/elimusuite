# Upgrade notes — ElimuSuite workspace UI

This update layers a green navigation and dashboard layout over the existing ElimuSuite screens. The goal is consistent navigation and a compact school-analytics view, inspired by the user's reference screenshot without copying the external service's logo or branding.

## Changed files
- `school/templates/school/base.html` — shared school header, green left navigation, horizontal quick-navigation, mobile menu, locally served Bootstrap files.
- `school/templates/school/dashboard.html` — summary cards, admissions chart, finance summary, class ratio summary, attendance summary, recent students and announcements.
- `school/templates/school/modules.html` — denser responsive all-modules grid.
- `school/views.py` — optimized dashboard count aggregation and new attendance/class summary values.
- `school/context_processors.py` — cached school identity for the header.
- `config/settings.py` — add context processor and make `STATIC_URL` absolute.
- `school/static/school/vendor/` — Bootstrap v5.3.6 assets and MIT license notice.

The archive also carries forward the previous source-only operational-module upgrade, including its URLs, forms, views and templates, so it can be extracted as a complete update over the project source.

No new database models or migrations are included. Keep the existing database, `.env` and `.venv`. Run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `python manage.py test` in the local project before using the update with real records.

## Examination subject paper ratios (added in this build)

- Added `SubjectPaper` configuration: subject, paper name, `Paper Out Of` maximum mark, and decimal weighting ratio.
- Added `PaperMark` for student scores for each paper in an examination.
- Added `/examinations/subject-paper-ratios/`, guarded by the `exams.create` RBAC permission.
- Mark entry now switches to paper-specific inputs when the selected subject has configured papers.
- Once every configured paper for a student is marked, ElimuSuite calculates the ratio-weighted subject percentage, scales it to the exam maximum, and writes the result to the existing `Mark` record. Existing result sheets/CSV use the resulting aggregate.
- Prevented deleting a paper with recorded marks and prevented changing its maximum/ratio after recorded marks exist.
- Migration `0004_subject_papers` depends on the combined multi-school/RBAC/transport migration `0003_school_registry_rbac_transport`.

This code is not an IPSAS compliance claim. Django's DB-backed tests must be run locally.
