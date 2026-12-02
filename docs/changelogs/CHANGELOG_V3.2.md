# ElimuSuite v3.2: transport fares, IPSAS annual report, reports centre

Upgrade: replace the code, then run `python manage.py migrate` and `python manage.py collectstatic --noinput`. No data is lost.

## Transport: routes and fares
* **Transport setup** page (`/transport/setup/`): every route with its vehicle, stops, learner count and fares in one place.
* **Routes** now record vehicle, distance, and morning and evening departure times.
* **Pickup stops** in order, each with its own fare.
* **Fare grid** per route (`/transport/routes/<id>/fares/`): one amount per term for the whole route or per stop, separately for *morning and evening*, *morning only* and *evening only*. Includes a due date and "copy fares from another term".
* **Learner assignment** records the pickup stop and trip type. Invoicing looks for the fare in this order: stop fare → route fare → the stop's default price → the old route rate. Learners with no fare are listed, not silently skipped.
* **Vehicles** register: driver, capacity, and insurance / inspection / licence expiry dates, with warnings 30 days ahead.
* **Route manifest** (printable): learners per route and stop, with parent phone numbers.

## Finance: IPSAS annual report (PSASB format)
* **Financial year** defaults to 1 July – 30 June, as PSASB prescribes for public secondary schools. Change it in *Reporting settings*.
* **Annual report** (`/accounts/annual-report/`). On screen, PDF and Excel. All figures have **prior-year comparatives**:
  cover · contents · key entity information · statement of management responsibilities (signature blocks) · financial position · financial performance · changes in net assets (split by reserve) · cash flows (direct) · budget vs actual (IPSAS 24) · notes · fixed-asset register annex.
* **Notes**: accounting policies (editable); a breakdown of every statement line by account; PPE movement schedule; receivables ageing and impairment; grants (IPSAS 23); reconciliation of surplus to operating cash flow (indirect method); budget basis.
* **"Before you submit" checks**: position balances, cash reconciles, net assets reconcile, surplus-to-cash reconciles, budget exists, depreciation run to year end, impairment up to date, signatories set.
* **Fixed asset register (IPSAS 17)**: 7 categories with default useful lives. Each acquisition posts to the ledger according to how it was funded: bank, on credit, donated (IPSAS 23 revenue), opening balance, or already posted. Depreciation is straight-line, pro-rata by month, and can't be charged twice. Disposals and write-offs bring depreciation up to date first, then post the gain or loss.
* **Grants and capitation (IPSAS 23)**: unconditional receipts are revenue when received. Conditional receipts are held as *unspent conditional grants* (a liability) until you click "Conditions met". The cash flow shows them under government grants.
* **Receivables impairment**: the allowance comes from the ageing of fee balances, using rates you set (0–30, 31–90, 91–180, over 180 days). One click posts the increase or release.
* Statements now default to the current financial year. The cash flow classifies disposal proceeds as investing and conditional grants as grant receipts.

## Reports centre (`/reports/`)
36 reports in 9 groups, each viewable and downloadable as CSV, Excel or PDF, and filtered by class, term, dates and other fields as relevant. New in this release: fixed asset register, grants register, receivables ageing with impairment.

## Note on compliance
The system produces statements in the IPSAS / PSASB format from your ledger. Whether a given year's statements *comply* is decided by your accountant and the auditors. That depends on correct account mapping, complete posting, opening balances and asset records.
