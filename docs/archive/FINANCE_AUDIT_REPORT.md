# ElimuSuite finance audit — execution status

Audit date: 18 October 2026

## What was actually checked in this environment

- Python bytecode compilation: **PASS** (`python -m compileall -q .`).
- Python AST parsing: **PASS** for all Python files.
- Django system checks: **NOT RUN**. Django is not installed in the execution environment and package installation failed because this environment could not reach the package index.
- Database migrations: **NOT RUN**. The project currently contains only `school/migrations/__init__.py`; an initial migration must be generated and reviewed with Django available.
- Django test suite and database-backed finance tests: **NOT RUN** for the same reason. Syntax checks are not substitutes for runtime tests.

## Findings requiring attention before production

1. **Migrations are missing.** Generate and review migrations on a copy of the target database before running them against existing school data.
2. **Bank reconciliation is matching-only.** It marks a statement line reconciled after matching it to an active receipt or paid voucher and validating the amount. It does not import bank feeds, post bank charges/interest, or create transfer journals for M-Pesa-to-bank settlements. Those are separate transaction types that need explicit accounting rules.
3. **Expense payment account mapping is a default.** The current expense posting service credits the bank account by default because the expense form/model does not capture whether the payment came from cash, bank, or M-Pesa. Correct this mapping before relying on balances by payment channel.
4. **Student receipt accounting needs a policy for overpayments/unallocated receipts.** Receipts currently credit fees receivable for the full receipt amount. If a student pays more than their assessed fees, that amount may need to be recorded as a student credit/advance liability rather than a negative receivable.
5. **Supplier invoices are currently category-based expense postings.** Capital purchases, inventory, tax/VAT, partial payments, credit notes, and invoice/PO/receipt matching need explicit accounting treatment if the school uses them.
6. **Approval and audit controls require runtime tests.** Static review shows manager checks and creator/approver separation in key approval workflows, but that does not prove every route is protected. Test with ordinary users, bursars, finance managers, head teachers, and superusers.
7. **Financial statements are ledger-derived.** They will only be reliable after the source transaction mappings, opening balances, all posting paths, reversals, and period cut-offs are verified against a known test dataset.

## Commands to run in a network-enabled local environment

Back up the database first and work on a test copy.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py check
python manage.py makemigrations school
python manage.py migrate --plan
python manage.py migrate
python manage.py test
python manage.py seed_finance_accounts
python manage.py backfill_general_ledger --dry-run
```

Review the generated migration and `migrate --plan` output before applying it to a database containing real data. Run `backfill_general_ledger` only after reviewing the dry-run counts and taking a backup. Then test each transaction in a disposable database and compare the trial balance and financial statements with independently calculated expected totals.

## Acceptance criteria for sign-off

- Every posted journal has at least two lines, positive total debits, and total debits equal total credits.
- Re-saving or retrying a source transaction does not create another posted journal.
- A receipt reversal creates one opposite journal, leaves the original posted journal intact, and cannot be performed twice.
- Supplier invoice posting debits the correct expense/asset account and credits accounts payable; voucher payment debits accounts payable and credits the actual payment account.
- Unapproved vouchers, purchase orders, petty cash, and manual journals cannot be approved/posted by unauthorized users; creators cannot approve their own transactions.
- Reconciled bank statement lines cannot be silently changed or reconciled twice; unmatched bank fees/transfers have their own controlled posting workflow.
- Trial balance totals agree, and income statement / financial position totals agree with the underlying posted journals for a controlled test dataset.
