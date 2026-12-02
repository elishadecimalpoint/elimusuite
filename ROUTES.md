# ElimuSuite v4.2 — URL routes

243 routes (plus Django admin at /admin/). Angle brackets are values, e.g. <int:pk> is a record number.

## Public (no login) (13)

| URL | Name |
|---|---|
| `/favicon.ico` | favicon |
| `/favicon.svg` | favicon_svg |
| `/accounts/login/` | login |
| `/accounts/logout/` | logout |
| `/schools/register/` | school_register |
| `/schools/pending/` | school_pending |
| `/health/` | health_check |
| `/manifest.webmanifest` | web_manifest |
| `/sw.js` | service_worker |
| `/.well-known/assetlinks.json` | assetlinks |
| `/verify/<str:code>/` | report_card_verify |
| `/apply/<int:school_id>/` | public_apply |
| `/payments/callback/(?P<token>[\w-]+)/(?P<kind>c2b/confirm|c2b/validate|stk)/` | mpesa_callback |

## Platform & school admin (8)

| URL | Name |
|---|---|
| `/schools/no-access/` | school_no_access |
| `/schools/select/` | school_select |
| `/platform/schools/` | platform_school_list |
| `/platform/schools/new/` | platform_school_create |
| `/platform/schools/<int:pk>/<str:action>/` | platform_school_action |
| `/school/users/` | school_user_access |
| `/school/users/<int:pk>/edit/` | school_user_edit |
| `/school/details/` | school_details |

## Learners, guardians, staff (21)

| URL | Name |
|---|---|
| `/students/` | student_list |
| `/students/new/` | student_create |
| `/streams/options/` | stream_options |
| `/streams/` | stream_management |
| `/students/<int:pk>/` | student_detail |
| `/students/<int:pk>/edit/` | student_edit |
| `/students/<int:pk>/delete/` | student_delete |
| `/students/<int:pk>/admission-record/` | student_print_admission |
| `/students/import/` | student_import |
| `/students/import/template.xlsx` | student_import_template |
| `/students/promote/` | student_promotion |
| `/students/admission-register/` | admission_register |
| `/guardians/` | guardian_list |
| `/guardians/new/` | guardian_create |
| `/guardians/<int:pk>/` | guardian_detail |
| `/guardians/<int:pk>/edit/` | guardian_edit |
| `/staff/` | staff_list |
| `/staff/new/` | staff_create |
| `/staff/<int:pk>/edit/` | staff_edit |
| `/staff/<int:pk>/toggle/` | staff_toggle |
| `/search/people/` | people_search |

## Teaching & assessment (32)

| URL | Name |
|---|---|
| `/academic/` | academic_setup |
| `/academic/<str:entity>/new/` | academic_record_create |
| `/academic/<str:entity>/<int:pk>/edit/` | academic_record_edit |
| `/timetable/new/` | timetable_manage |
| `/timetable/<int:pk>/edit/` | timetable_edit |
| `/timetable/<int:pk>/delete/` | timetable_delete |
| `/timetable/subject-options/` | lesson_subject_options |
| `/examinations/subject-paper-ratios/` | subject_paper_ratio_list |
| `/examinations/subject-paper-ratios/<int:pk>/edit/` | subject_paper_ratio_edit |
| `/examinations/subject-paper-ratios/<int:pk>/delete/` | subject_paper_ratio_delete |
| `/examinations/new/` | examination_create |
| `/examinations/<int:pk>/edit/` | examination_edit |
| `/examinations/<int:pk>/results/` | examination_results |
| `/examinations/` | examination_list |
| `/examinations/<int:pk>/marks/` | examination_marks |
| `/attendance/` | attendance_register |
| `/attendance/report/` | attendance_report |
| `/timetable/` | timetable |
| `/ai-drafting/` | ai_drafting |
| `/curriculum/` | curriculum_home |
| `/curriculum/import/` | curriculum_import |
| `/curriculum/<str:kind>/add/` | curriculum_add |
| `/curriculum/<str:kind>/<int:pk>/delete/` | curriculum_delete |
| `/lesson-plans/` | lessonplan_list |
| `/lesson-plans/new/` | lessonplan_create |
| `/lesson-plans/<int:pk>/` | lessonplan_detail |
| `/lesson-plans/<int:pk>/edit/` | lessonplan_edit |
| `/class-work/` | classwork_list |
| `/class-work/<int:pk>/` | classwork_detail |
| `/class-work/<int:pk>/delete/` | classwork_delete |
| `/class-work/<int:pk>/file/` | classwork_file |
| `/class-work/submissions/<int:pk>/file/` | submission_file |

## Exam analytics & planner (9)

| URL | Name |
|---|---|
| `/analytics/` | analytics_home |
| `/assessments/<int:pk>/enter/` | marks_entry |
| `/analytics/exam/<int:pk>/` | analytics_exam |
| `/analytics/exam/<int:pk>/slip/<int:sid>/` | analytics_slip |
| `/analytics/student/<int:sid>/` | analytics_student |
| `/analytics/trends/` | analytics_trends |
| `/analytics/planner/` | analytics_planner |
| `/analytics/settings/` | analytics_settings |
| `/portal/performance/` | portal_performance |

## Report cards & online exams (17)

| URL | Name |
|---|---|
| `/report-cards/` | report_card_list |
| `/report-cards/generate/` | report_card_generate |
| `/report-cards/class-teacher/` | class_teacher_assign |
| `/report-cards/bulk-publish/` | report_card_bulk_publish |
| `/report-cards/<int:pk>/` | report_card_edit |
| `/report-cards/<int:pk>/pdf/` | report_card_pdf |
| `/online-exams/` | exam_list |
| `/online-exams/new/` | exam_create |
| `/online-exams/<int:pk>/edit/` | exam_edit |
| `/online-exams/<int:pk>/status/` | exam_status |
| `/online-exams/<int:pk>/json/` | exam_json_import |
| `/online-exams/<int:pk>/ai-draft/` | exam_ai_draft |
| `/online-exams/<int:pk>/results/` | exam_results |
| `/online-exams/<int:exam_pk>/questions/new/` | question_create |
| `/online-exams/<int:exam_pk>/questions/<int:pk>/` | question_save |
| `/online-exams/<int:exam_pk>/questions/<int:pk>/<str:action>/` | question_action |
| `/online-exams/attempts/<int:pk>/mark/` | attempt_mark |

## Admissions, leave, messages, facilities, calendar (23)

| URL | Name |
|---|---|
| `/announcements/` | announcement_list |
| `/announcements/new/` | announcement_create |
| `/announcements/<int:pk>/edit/` | announcement_edit |
| `/announcements/<int:pk>/delete/` | announcement_delete |
| `/communications/sms/` | sms_compose |
| `/admissions/` | admission_list |
| `/admissions/new/` | admission_create |
| `/admissions/<int:pk>/` | admission_detail |
| `/admissions/<int:pk>/action/` | admission_action |
| `/admissions/<int:pk>/file/<str:which>/` | admission_file |
| `/leave/` | leave_list |
| `/leave/<int:pk>/decide/` | leave_decide |
| `/leave/<int:pk>/cancel/` | leave_cancel |
| `/leave/types/` | leave_type_add |
| `/leave/<int:pk>/document/` | leave_file |
| `/messages/` | message_inbox |
| `/messages/new/` | message_new |
| `/messages/<int:pk>/` | message_thread |
| `/facilities/` | facility_list |
| `/facilities/bookings/<int:pk>/cancel/` | booking_cancel |
| `/facilities/issues/<int:pk>/` | facility_issue_update |
| `/calendar/` | calendar_home |
| `/calendar/events/<int:pk>/delete/` | event_delete |

## Fees & finance (43)

| URL | Name |
|---|---|
| `/finance/` | finance_dashboard |
| `/finance/fee-structures/` | fee_structure_list |
| `/finance/fee-structures/new/` | fee_structure_create |
| `/finance/fee-structures/<int:pk>/` | fee_structure_detail |
| `/finance/fee-structures/<int:pk>/apply/` | fee_structure_apply |
| `/finance/charges/` | fee_charge_list |
| `/finance/payments/` | payment_list |
| `/finance/payments/new/` | payment_create |
| `/finance/payments/<int:pk>/receipt/` | payment_receipt |
| `/finance/payments/<int:pk>/allocate/` | payment_allocate |
| `/finance/statements/<int:pk>/` | student_statement |
| `/finance/arrears/` | arrears_report |
| `/finance/reconciliation/` | finance_reconciliation |
| `/finance/expenses/` | expense_list |
| `/finance/expenses/new/` | expense_create |
| `/finance/cashbook/` | cashbook |
| `/finance/cashbook/adjustment/` | cashbook_adjustment_create |
| `/finance/payments/<int:pk>/reverse/` | payment_reverse |
| `/finance/suppliers/` | supplier_list |
| `/finance/suppliers/new/` | supplier_create |
| `/finance/supplier-invoices/` | supplier_invoice_list |
| `/finance/supplier-invoices/new/` | supplier_invoice_create |
| `/finance/supplier-invoices/<int:pk>/post/` | supplier_invoice_post |
| `/finance/purchase-orders/` | purchase_order_list |
| `/finance/purchase-orders/new/` | purchase_order_create |
| `/finance/purchase-orders/<int:pk>/<str:action>/` | purchase_order_action |
| `/finance/vouchers/` | voucher_list |
| `/finance/vouchers/new/` | voucher_create |
| `/finance/vouchers/<int:pk>/<str:action>/` | voucher_action |
| `/finance/petty-cash/` | petty_cash_list |
| `/finance/petty-cash/new/` | petty_cash_create |
| `/finance/petty-cash/<int:pk>/approve/` | petty_cash_approve |
| `/finance/accounts/` | bank_account_list |
| `/finance/accounts/new/` | bank_account_create |
| `/finance/ledger/accounts/` | ledger_account_list |
| `/finance/ledger/accounts/new/` | ledger_account_create |
| `/finance/ledger/accounts/<int:pk>/activity/` | ledger_account_activity |
| `/finance/ledger/journals/` | journal_list |
| `/finance/ledger/journals/new/` | journal_create |
| `/finance/ledger/journals/<int:pk>/post/` | journal_post |
| `/finance/ledger/trial-balance/` | trial_balance |
| `/finance/ledger/financial-statements/` | financial_statements |
| `/finance/approval-limits/` | approval_limits |

## Accounts (IPSAS annual report, assets, grants, budgets, periods) (10)

| URL | Name |
|---|---|
| `/accounts/statements/` | ipsas_statements |
| `/accounts/budgets/` | budget_list |
| `/accounts/budgets/<int:pk>/` | budget_detail |
| `/accounts/periods/` | period_list |
| `/accounts/annual-report/` | annual_report |
| `/accounts/reporting-settings/` | reporting_settings |
| `/accounts/assets/` | asset_register |
| `/accounts/assets/<int:pk>/` | asset_detail |
| `/accounts/grants/` | grant_list |
| `/accounts/impairment/` | impairment |

## M-Pesa & bank (5)

| URL | Name |
|---|---|
| `/finance/bank-reconciliation/` | statement_line_list |
| `/finance/bank-reconciliation/new/` | statement_line_create |
| `/finance/bank-reconciliation/<int:pk>/reconcile/` | statement_line_reconcile |
| `/finance/mpesa/` | mpesa_home |
| `/finance/bank-import/` | bank_import |

## Transport (16)

| URL | Name |
|---|---|
| `/transport/` | transport_home |
| `/transport/routes/` | transport_routes |
| `/transport/routes/<int:pk>/edit/` | transport_route_edit |
| `/transport/rates/` | transport_rates |
| `/transport/rates/<int:pk>/edit/` | transport_rate_edit |
| `/transport/assignments/` | transport_assignments |
| `/transport/generate-invoices/` | transport_generate_invoices |
| `/transport/invoices/` | transport_invoices |
| `/transport/invoices/<int:pk>/` | transport_invoice_detail |
| `/transport/payments/<int:pk>/reverse/` | transport_payment_reverse |
| `/transport/stops/` | transport_stops |
| `/transport/setup/` | transport_setup |
| `/transport/vehicles/` | transport_vehicles |
| `/transport/vehicles/<int:pk>/` | transport_vehicle_edit |
| `/transport/routes/<int:pk>/fares/` | transport_route_fares |
| `/transport/manifest/` | transport_manifest |

## Library (13)

| URL | Name |
|---|---|
| `/library/` | library_home |
| `/library/books/new/` | book_create |
| `/library/books/<int:pk>/edit/` | book_edit |
| `/library/copies/new/` | book_copy_create |
| `/library/copies/<int:pk>/edit/` | book_copy_edit |
| `/library/loans/` | library_loans |
| `/library/loans/issue/` | loan_issue |
| `/library/loans/<int:pk>/return/` | loan_return |
| `/library/reservations/` | reservation_list |
| `/library/reservations/new/` | reservation_create |
| `/library/reservations/<int:pk>/cancel/` | reservation_cancel |
| `/library/reservations/<int:pk>/fulfill/` | reservation_fulfill |
| `/library/fines/` | library_fines |

## Reports centre (2)

| URL | Name |
|---|---|
| `/reports/` | reports_home |
| `/reports/<str:key>/` | report_view |

## Resource library & membership (17)

| URL | Name |
|---|---|
| `/resources/` | resource_home |
| `/resources/browse/` | resource_browse |
| `/resources/type/<str:rtype>/` | resource_type |
| `/resources/level/<str:level>/` | resource_level |
| `/resources/level/<str:level>/<str:rtype>/` | resource_level_type |
| `/resources/c/<slug:slug>/` | resource_collection |
| `/resources/file/<int:pk>/download/` | resource_download |
| `/resources/manage/` | resource_manage |
| `/resources/manage/new/` | resource_manage_new |
| `/resources/manage/<int:pk>/` | resource_manage_edit |
| `/resources/manage/members/` | resource_members |
| `/membership/` | resource_account |
| `/membership/join/` | resource_join |
| `/membership/payment/<int:pk>/` | resource_payment |
| `/membership/password/` | resource_password |
| `/membership/recover/` | resource_recover |
| `/payments/library/<str:token>/` | resource_mpesa_callback |

## Family portal (11)

| URL | Name |
|---|---|
| `/portal/` | portal_home |
| `/portal/students/<int:pk>/` | portal_student_detail |
| `/portal/report-cards/` | portal_report_cards |
| `/portal/report-cards/<int:pk>/pdf/` | portal_report_card_pdf |
| `/portal/exams/` | learner_exam_list |
| `/portal/exams/<int:pk>/start/` | learner_exam_start |
| `/portal/exams/attempts/<int:pk>/` | learner_exam_take |
| `/portal/exams/attempts/<int:pk>/result/` | learner_exam_result |
| `/portal/class-work/` | portal_classwork |
| `/portal/class-work/<int:pk>/` | portal_classwork_submit |
| `/portal/fees/` | portal_fees |

## System (3)

| URL | Name |
|---|---|
| `/` | dashboard |
| `/modules/` | modules |
| `/media/(?P<path>.+)` | media_file |

## v4.0
| Page | Address |
|---|---|
| Timetable generator | `/timetables/` · `/timetables/<id>/setup/?tab=periods|lessons|teachers|rooms|generate` · `/timetables/<id>/view/?kind=class|teacher|room` · `/timetables/<id>/summary/` · `/timetables/<id>/pdf/?kind=class|teacher|room|summary|summary_teachers` · `/timetables/mine/` |
| Register teachers | `/staff/register-teacher/` |
| Payroll | `/payroll/` · `/payroll/staff/` · `/payroll/settings/` · `/payroll/runs/<id>/` · `/payroll/runs/<id>/payslips|register|excel/` · `/payroll/my-payslips/` |
| Report forms / class lists | `/print/report-forms/` · `/print/class-lists/` |
| Messages to parents | `/parents/messages/` · `/parents/messages/new/` · `/parents/messages/<id>/` · `/notices/` |
| AI question generator | `/ai-questions/` · `/ai-questions/upload/` · `/ai-questions/<id>/` · `/ai-questions/<id>/pdf/` |
| Paybill & banks | `/finance/banks/` · bank IPN `POST /payments/callback/bank/<token>/` |
| Transport | `/transport/route-charges/` · `/transport/riders/` (plus `/transport/setup/` for vehicles, stops, invoices) |
| Trial | `/schools/pending/` (awaiting payment) |

## v4.1
| Page | Address |
|---|---|
| Set-up checklist (trial schools) | `/getting-started/` |
| Timetable drag and drop | `GET /timetables/<id>/slots/?placement=<id>` or `?card=<id>&length=1|2` · `POST /timetables/<id>/move/` (move, swap, lock, unplace) · `POST /timetables/<id>/place/` |
| Timetable constraints | `/timetables/<id>/setup/?tab=rules` · quick days & periods `/timetables/<id>/setup/?tab=periods` |

## v4.2
| Page | Address |
|---|---|
| Boarding & hostels | `/boarding/` · `/boarding/hostels/<id>/` · `/boarding/boarders/` (`?export=xlsx`) · `/boarding/exeats/` · `/boarding/exeats/<id>/gate-pass.pdf` |
| Discipline, health, clubs | `/discipline/` · `/discipline/<id>/` · `/sick-bay/` · `/sick-bay/health-profiles/` · `/clubs/` · `/clubs/<id>/` · `/students/<id>/welfare/` |
| Stores & inventory | `/stores/` (`?export=xlsx`) · `/stores/items/<id>/` · `/stores/movements/` |
| Bursaries & sponsors | `/bursaries/` · `/bursaries/sponsors/` · `/bursaries/sponsors/<id>/` (`?format=pdf|xlsx`) |
| Automatic fee reminders | `/parents/fee-reminders/` · cron `python manage.py daily_jobs` |
| Cover planner | `/timetables/cover/?date=YYYY-MM-DD&absent=<staff id>` · `/timetables/cover/slips.pdf?date=YYYY-MM-DD` |
| Payroll extras | `/payroll/loans/` · `/payroll/loans/<id>/` · `/payroll/p9/?year=YYYY` (`&pdf=1`) · `/payroll/runs/<id>/eft/` · `/payroll/runs/<id>/mpesa/` |
| Group dashboard | `/groups/` · `/groups/<id>/` (`?export=xlsx`) |
| Report card on WhatsApp | public PDF `/verify/<code>/pdf/` |
| Help & support | `/help/` |
| Subject "out of" | `/assessments/<id>/enter/?subject=<id>` (form "… is marked out of") |
| Subscription invoices | `/schools/pending/invoice.pdf` · `/groups/<id>/invoice.pdf` |
