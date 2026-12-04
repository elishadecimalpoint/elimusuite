"""A fresh SMS code for every financial transaction by the roles that need it (default: Principal).

Applies to the POST of the listed finance pages (receiving or reversing fees, expenses, vouchers, journals, payroll
runs and loans, M-Pesa and bank settings). After the code is confirmed the original form is sent on automatically;
the confirmation covers that one transaction only and expires after five minutes."""
import time

from django.contrib import messages
from django.middleware.csrf import get_token
from django.shortcuts import redirect, render

from . import twofactor

FINANCIAL_URLS = {
    'payment_create', 'payment_allocate', 'payment_reverse', 'expense_create', 'cashbook_adjustment_create',
    'supplier_invoice_post', 'purchase_order_action', 'voucher_action', 'petty_cash_create', 'petty_cash_approve',
    'journal_post', 'approval_limits', 'payroll_run', 'payroll_home', 'payroll_loans', 'payroll_loan', 'payroll_settings',
    'mpesa_home', 'bank_channels', 'bank_txn_match', 'bank_import',
}
PENDING = 'es_stepup_pending'
GRANT = 'es_stepup_grant'
WINDOW = 300
MONEY_PERMS = {'finance.manage', 'payroll.manage', 'payroll.approve', 'mpesa.manage', 'budgets.manage', 'school.settings'}


class StepUpMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, args, kwargs):
        if request.method != 'POST' or not request.user.is_authenticated:
            return None
        match = getattr(request, 'resolver_match', None)
        if not match or match.url_name not in FINANCIAL_URLS:
            return None
        perms = getattr(request, 'school_permissions', None) or set()
        if not request.user.is_superuser and not (MONEY_PERMS & set(perms)):
            return None  # the page itself will refuse; don't spend an SMS
        phone = twofactor.stepup_phone(request.user, getattr(request, 'current_school', None))
        if not phone:
            return None
        grant = request.session.get(GRANT)
        if grant and grant.get('path') == request.path and time.time() - grant.get('t', 0) < WINDOW:
            request.session.pop(GRANT, None)  # one confirmation, one transaction
            return None
        request.session[PENDING] = {
            'path': request.get_full_path(), 'multipart': bool(request.FILES), 't': int(time.time()),
            'back': request.META.get('HTTP_REFERER') or request.get_full_path(),
            'data': [] if request.FILES else [[k, v] for k, vs in request.POST.lists() if k != 'csrfmiddlewaretoken' for v in vs],
        }
        twofactor.send_code(request.user, phone, purpose='transaction')
        return redirect('stepup_verify')


def verify(request):
    if not request.user.is_authenticated:
        return redirect('login')
    pending = request.session.get(PENDING)
    if not pending or time.time() - pending.get('t', 0) > 900:
        request.session.pop(PENDING, None)
        messages.info(request, 'Nothing is waiting for confirmation.')
        return redirect('dashboard')
    phone = twofactor.phone_for(request.user)
    error = ''
    if request.method == 'POST':
        if request.POST.get('resend'):
            sent, msg = twofactor.send_code(request.user, phone, purpose='transaction')
            if sent:
                messages.success(request, 'A new code has been sent.')
            else:
                messages.error(request, msg)
            return redirect('stepup_verify')
        if request.POST.get('cancel'):
            request.session.pop(PENDING, None)
            messages.info(request, 'The transaction was cancelled.')
            return redirect(pending.get('back') or 'dashboard')
        ok, error = twofactor.check(request.user, request.POST.get('code', ''))
        if ok:
            request.session.pop(PENDING, None)
            request.session[GRANT] = {'path': pending['path'].split('?')[0], 't': int(time.time())}
            if pending.get('multipart'):
                messages.success(request, 'Confirmed. Submit the form again within 5 minutes to complete it.')
                return redirect(pending.get('back') or pending['path'])
            return render(request, 'safeguard/stepup_resend.html', {'action': pending['path'], 'fields': pending['data'], 'csrf': get_token(request)})
    return render(request, 'safeguard/stepup.html', {'hint': twofactor.hint(phone), 'error': error, 'minutes': twofactor.CODE_MINUTES})
