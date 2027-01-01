import json

from django import forms
from django.contrib import messages
from django.http import JsonResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from school.access_control import permission_required
from school.models import Student, AuditEvent
from school.tenant import set_current_school_id, reset_current_school_id
from . import banks
from .models import BankChannel, BankTransaction, MpesaConfig


class ChannelForm(forms.ModelForm):
    consumer_key = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False), help_text='Leave blank to keep the saved value.')
    consumer_secret = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False))
    api_key = forms.CharField(label='API key', required=False, widget=forms.PasswordInput(render_value=False))
    ipn_secret = forms.CharField(label='IPN shared secret (optional)', required=False, widget=forms.PasswordInput(render_value=False),
                                 help_text='If set, the bank must send it in X-IPN-Secret or sign the body (X-Signature, HMAC-SHA256).')

    class Meta:
        model = BankChannel
        fields = ['bank', 'account_name', 'account_number', 'branch', 'purpose', 'paybill', 'kcb_bill_account', 'parent_instructions', 'show_to_parents', 'api_enabled',
                  'environment', 'merchant_code', 'consumer_key', 'consumer_secret', 'api_key', 'ipn_secret',
                  'auto_receipt', 'active']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['purpose'].required = False
        self.fields['kcb_bill_account'].required = False
        for f in self.fields.values():
            f.widget.attrs['class'] = 'form-check-input' if isinstance(f.widget, forms.CheckboxInput) else ('form-select' if isinstance(f.widget, forms.Select) else 'form-control')

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.purpose = self.cleaned_data.get('purpose') or 'FEES'
        if obj.bank == 'KCB' and obj.paybill and obj.paybill.strip() != '522533':
            raise forms.ValidationError({'paybill': 'Mt Olives Academy KCB Paybill must be 522533.'})
        if obj.bank == 'KCB' and obj.purpose == 'FEES' and obj.kcb_bill_account and obj.kcb_bill_account.strip() != '8074935':
            raise forms.ValidationError({'kcb_bill_account': 'Fees bill account identifier should be 8074935.'})
        if obj.bank == 'KCB' and obj.purpose == 'TRANSPORT' and obj.kcb_bill_account and obj.kcb_bill_account.strip() != '8074997':
            raise forms.ValidationError({'kcb_bill_account': 'Transport bill account identifier should be 8074997.'})
        for f in ('consumer_key', 'consumer_secret', 'api_key', 'ipn_secret'):
            obj.set_secret(f, self.cleaned_data.get(f))
        if commit:
            obj.save()
        return obj


@permission_required('mpesa.manage')
def channels(request):
    edit = BankChannel.objects.filter(pk=request.GET.get('edit') or request.POST.get('pk') or 0).first()
    form = ChannelForm(request.POST or None, instance=edit)
    if request.method == 'POST' and form.is_valid():
        ch = form.save()
        messages.success(request, f'{ch} saved.')
        return redirect('bank_channels')
    chans = BankChannel.objects.all()
    base = request.build_absolute_uri('/')[:-1]
    for c in chans:
        c.ipn_url = f'{base}/payments/callback/bank/{c.ipn_token}/'
        c.stk_callback_url = f'{base}/payments/callback/bank/{c.ipn_token}/stk/'
    return render(request, 'fintech/bank_channels.html', {'form': form, 'edit': edit, 'channels': chans, 'mpesa': MpesaConfig.objects.first(),
                                                          'txns': BankTransaction.objects.select_related('student', 'channel', 'payment')[:50]})


@permission_required('finance.manage')
@require_POST
def match(request, pk):
    txn = get_object_or_404(BankTransaction, pk=pk)
    if request.POST.get('action') == 'ignore':
        txn.status, txn.matched_by = 'IGNORED', request.user
        txn.save(update_fields=['status', 'matched_by', 'updated_at'])
        return redirect('bank_channels')
    q = (request.POST.get('admission') or '').strip()
    student = Student.objects.filter(admission_number__iexact=q).first() or banks.match_student(q)
    if not student:
        messages.error(request, f'No learner with admission number "{q}".')
    elif banks.receipt(txn, student, request.user):
        messages.success(request, f'Receipted KSh {txn.amount:,.2f} to {student.full_name}.')
    else:
        messages.error(request, 'Could not receipt (duplicate reference or no term set up).')
    return redirect('bank_channels')


@csrf_exempt
@require_POST
def kcb_stk_callback(request, token):
    """KCB STK outcome callback; URL token identifies the configured school channel."""
    tok = set_current_school_id(None)
    try:
        channel = BankChannel.all_objects.filter(ipn_token=token, bank="KCB", active=True, api_enabled=True).first()
    finally:
        reset_current_school_id(tok)
    if not channel:
        raise Http404
    try:
        payload = json.loads(request.body.decode() or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ResultCode": 1, "ResultDesc": "Bad JSON"}, status=400)
    tok = set_current_school_id(channel.school_id)
    try:
        from . import kcb
        kcb.handle_stk_callback(channel, payload)
    except kcb.KCBError as exc:
        AuditEvent.objects.create(school_id=channel.school_id, action="KCB_STK_CALLBACK_REJECTED",
                                  model_name="StkPushRequest", details=str(exc)[:2000])
        return JsonResponse({"ResultCode": 1, "ResultDesc": str(exc)[:255]}, status=400)
    finally:
        reset_current_school_id(tok)
    return JsonResponse({"ResultCode": 0, "ResultDesc": "Accepted"})


@csrf_exempt
def ipn(request, token):
    """Endpoint the bank calls with each payment into the school account. Authenticated by the secret URL token (+ optional secret)."""
    if request.method != 'POST':
        return JsonResponse({'status': 'ok'})
    tok = set_current_school_id(None)
    try:
        channel = BankChannel.all_objects.filter(ipn_token=token, active=True, api_enabled=True).first()
    finally:
        reset_current_school_id(tok)
    if not channel:
        raise Http404
    if not banks.verify_signature(channel, request):
        return JsonResponse({'statusCode': '1', 'statusMessage': 'Invalid signature'}, status=403)
    try:
        payload = json.loads(request.body.decode() or '{}')
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'statusCode': '1', 'statusMessage': 'Bad JSON'}, status=400)
    tok = set_current_school_id(channel.school_id)
    try:
        txn, created = banks.handle_ipn(channel, payload)
        ref = txn.reference
    except banks.BankError as exc:
        AuditEvent.objects.create(school_id=channel.school_id, action='BANK_IPN_REJECTED', model_name='BankTransaction', details=str(exc)[:2000])
        # Do not acknowledge an invalid/unprocessable notification as successful:
        # KCB may otherwise treat it as delivered and stop retrying.
        return JsonResponse({'transactionID': '', 'statusCode': '1',
                             'statusMessage': f'Notification rejected: {exc}'}, status=400)
    finally:
        reset_current_school_id(tok)
    # Acknowledge in a shape each bank accepts (KCB expects transactionID/statusCode; others accept any 200).
    return JsonResponse({'transactionID': ref, 'statusCode': '0', 'statusMessage': 'Notification received', 'status': 'SUCCESS'})
