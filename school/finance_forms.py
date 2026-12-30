from decimal import Decimal
from django import forms
from .funds import charges_for
from .models import (FeeStructure, FeeStructureLine, FeeItem, Payment, Student,
                     Term, AcademicYear, ClassLevel, FeeCharge, PaymentAllocation)

class FinanceFormMixin:
    def style_fields(self):
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'form-control')

class FeeStructureForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model = FeeStructure
        fields = ['name', 'class_level', 'academic_year', 'term', 'active', 'notes']
        widgets = {'notes': forms.Textarea(attrs={'rows': 2})}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs); self.style_fields()
        self.fields['class_level'].queryset = ClassLevel.objects.order_by('name')
        self.fields['academic_year'].queryset = AcademicYear.objects.order_by('-start_date')
        self.fields['term'].queryset = Term.objects.select_related('academic_year').order_by('-start_date')
    def clean(self):
        cleaned = super().clean()
        year, term = cleaned.get('academic_year'), cleaned.get('term')
        if year and term and term.academic_year_id != year.id:
            self.add_error('term', 'The selected term must belong to the selected academic year.')
        return cleaned

class FeeStructureLineForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model = FeeStructureLine
        fields = ['fee_item', 'amount', 'due_date', 'optional']
        widgets = {'due_date': forms.DateInput(attrs={'type': 'date'})}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs); self.style_fields()
        self.fields['fee_item'].queryset = FeeItem.objects.filter(active=True).exclude(name='Transport').order_by('name')
        self.fields['optional'].widget.attrs['class'] = 'form-check-input'

class PaymentForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model = Payment
        fields = ['student', 'term', 'fund', 'amount', 'payment_date', 'method', 'reference', 'notes']
        widgets = {'payment_date': forms.DateInput(attrs={'type': 'date'}), 'notes': forms.Textarea(attrs={'rows': 2})}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs); self.style_fields()
        self.fields['fund'].required = False
        self.fields['student'].queryset = Student.objects.filter(status='ACTIVE').order_by('last_name','first_name')
        self.fields['term'].queryset = Term.objects.select_related('academic_year').order_by('-start_date')
        self.fields['amount'].widget.attrs.update({'min': '0.01', 'step': '0.01'})
        self.fields['method'].choices = [c for c in self.fields['method'].choices if c[0] not in ('BURSARY', 'SPONSOR')]

    def clean_fund(self):
        return self.cleaned_data.get('fund') or 'FEES'

class AllocationForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model = PaymentAllocation
        fields = ['charge', 'amount']
    def __init__(self, *args, payment=None, **kwargs):
        super().__init__(*args, **kwargs); self.style_fields(); self.payment = payment
        self.fields['charge'].queryset = FeeCharge.objects.none()
        if payment:
            self.fields['charge'].queryset = FeeCharge.objects.filter(student=payment.student, term=payment.term).select_related('fee_item','academic_year').order_by('due_date','pk')
            self.fields['charge'].queryset = charges_for(self.fields['charge'].queryset, payment.fund)
        self.fields['amount'].widget.attrs.update({'min': '0.01', 'step': '0.01'})
    def clean(self):
        cleaned = super().clean(); payment = self.payment; charge = cleaned.get('charge'); amount = cleaned.get('amount')
        if payment and charge and amount:
            from django.db.models import Sum
            if payment.allocations.filter(charge=charge).exclude(pk=self.instance.pk).exists():
                self.add_error('charge', 'This receipt already has an allocation for that fee item. Choose a different outstanding charge.')
            charge_paid = charge.allocations.exclude(pk=self.instance.pk).aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
            receipt_allocated = payment.allocations.exclude(pk=self.instance.pk).aggregate(v=Sum('amount'))['v'] or Decimal('0.00')
            if charge_paid + amount > charge.amount:
                self.add_error('amount', f'Allocation exceeds the charge balance of KSh {charge.amount - charge_paid:.2f}.')
            if receipt_allocated + amount > payment.amount:
                self.add_error('amount', f'Allocation exceeds the unallocated receipt balance of KSh {payment.amount - receipt_allocated:.2f}.')
            if charge.student_id != payment.student_id or charge.term_id != payment.term_id:
                self.add_error('charge', 'Select a charge for the same student and term as this receipt.')
        return cleaned

from .models import Expense, CashbookAdjustment

class ExpenseForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model = Expense
        fields = ['date', 'category', 'description', 'amount', 'payment_method', 'reference']
        widgets = {'date': forms.DateInput(attrs={'type': 'date'}), 'description': forms.Textarea(attrs={'rows': 3})}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs); self.style_fields()
        self.fields['amount'].widget.attrs.update({'min': '0.01', 'step': '0.01'})
        if 'payment_method' in self.fields:
            self.fields['payment_method'].required = False
            self.fields['payment_method'].initial = 'BANK'
    def clean_payment_method(self):
        return self.cleaned_data.get('payment_method') or 'BANK'

class CashbookAdjustmentForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model = CashbookAdjustment
        fields = ['date', 'direction', 'description', 'amount', 'reference']
        widgets = {'date': forms.DateInput(attrs={'type': 'date'})}
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs); self.style_fields()
        self.fields['amount'].widget.attrs.update({'min': '0.01', 'step': '0.01'})

from django.forms import inlineformset_factory
from .models import (Supplier, PurchaseOrder, PurchaseOrderLine, PaymentVoucher,
                     PettyCashTransaction, BankAccount, BankStatementLine,
                     LedgerAccount, JournalEntry, JournalLine, FinanceApprovalLimit)

class SupplierForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model = Supplier
        fields = ['name','contact_person','phone','email','address','tax_pin','payment_terms','active','notes']
        widgets = {'address': forms.Textarea(attrs={'rows':2}), 'notes': forms.Textarea(attrs={'rows':2})}
    def __init__(self,*args,**kwargs): super().__init__(*args,**kwargs); self.style_fields()

class PurchaseOrderForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model = PurchaseOrder
        fields = ['order_number','supplier','order_date','expected_date','notes']
        widgets = {'order_date': forms.DateInput(attrs={'type':'date'}), 'expected_date': forms.DateInput(attrs={'type':'date'}), 'notes': forms.Textarea(attrs={'rows':2})}
    def __init__(self,*args,**kwargs): super().__init__(*args,**kwargs); self.style_fields(); self.fields['supplier'].queryset=Supplier.objects.filter(active=True).order_by('name')

PurchaseOrderLineFormSet = inlineformset_factory(PurchaseOrder, PurchaseOrderLine, fields=['description','quantity','unit_price'], extra=3, can_delete=True, widgets={'description': forms.TextInput(attrs={'class':'form-control'}),'quantity': forms.NumberInput(attrs={'class':'form-control','min':'0.01','step':'0.01'}),'unit_price': forms.NumberInput(attrs={'class':'form-control','min':'0','step':'0.01'})})

class PaymentVoucherForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model = PaymentVoucher
        fields = ['voucher_number','supplier','purchase_order','supplier_invoice','voucher_date','description','amount','method','reference']
        widgets = {'voucher_date': forms.DateInput(attrs={'type':'date'}), 'description': forms.Textarea(attrs={'rows':2})}
    def __init__(self,*args,**kwargs): super().__init__(*args,**kwargs); self.style_fields(); self.fields['supplier'].queryset=Supplier.objects.filter(active=True).order_by('name'); self.fields['purchase_order'].queryset=PurchaseOrder.objects.filter(status__in=['APPROVED','RECEIVED']).order_by('-order_date')
    def clean(self):
        data=super().clean(); po=data.get('purchase_order'); supplier=data.get('supplier'); amount=data.get('amount')
        if po and supplier and po.supplier_id != supplier.id: self.add_error('supplier','Supplier must match the selected purchase order.')
        if po and amount and amount > po.total: self.add_error('amount','Voucher cannot exceed the purchase order total.')
        invoice=data.get('supplier_invoice')
        if invoice and supplier and invoice.supplier_id != supplier.id: self.add_error('supplier_invoice','The selected invoice belongs to a different supplier.')
        if invoice and amount and amount > invoice.amount: self.add_error('amount','Voucher cannot exceed the linked supplier invoice amount.')
        return data

class PettyCashTransactionForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model=PettyCashTransaction
        fields=['date','direction','category','description','amount','receipt_or_voucher']
        widgets={'date':forms.DateInput(attrs={'type':'date'})}
    def __init__(self,*args,**kwargs): super().__init__(*args,**kwargs); self.style_fields()

class BankAccountForm(forms.ModelForm, FinanceFormMixin):
    class Meta: model=BankAccount; fields=['name','institution','account_number_masked','channel','opening_balance','active']
    def __init__(self,*args,**kwargs): super().__init__(*args,**kwargs); self.style_fields()

class BankStatementLineForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model=BankStatementLine
        fields=['account','transaction_date','description','reference','amount_signed','matched_payment','matched_voucher']
        widgets={'transaction_date':forms.DateInput(attrs={'type':'date'})}
    def __init__(self,*args,**kwargs): super().__init__(*args,**kwargs); self.style_fields(); self.fields['matched_payment'].queryset=Payment.objects.filter(status='ACTIVE').order_by('-payment_date'); self.fields['matched_voucher'].queryset=PaymentVoucher.objects.filter(status='PAID').order_by('-voucher_date')
    def clean(self):
        data=super().clean()
        payment=data.get('matched_payment'); voucher=data.get('matched_voucher'); signed=data.get('amount_signed')
        if payment and voucher: raise forms.ValidationError('Match a statement line to either a receipt or a voucher, not both.')
        if payment and signed is not None and signed != payment.amount:
            self.add_error('amount_signed','For a receipt match, the statement amount must equal the receipt amount and be positive.')
        if voucher and signed is not None and signed != -voucher.amount:
            self.add_error('amount_signed','For a voucher match, the statement amount must equal the voucher amount as a negative value.')
        return data

class LedgerAccountForm(forms.ModelForm, FinanceFormMixin):
    class Meta: model=LedgerAccount; fields=['code','name','account_type','active','system_account','description']; widgets={'description':forms.Textarea(attrs={'rows':2})}
    def __init__(self,*args,**kwargs): super().__init__(*args,**kwargs); self.style_fields()

class JournalEntryForm(forms.ModelForm, FinanceFormMixin):
    class Meta:
        model=JournalEntry
        fields=['entry_number','entry_date','description','source_type','source_reference']
        widgets={'entry_date':forms.DateInput(attrs={'type':'date'})}
    def __init__(self,*args,**kwargs): super().__init__(*args,**kwargs); self.style_fields()

JournalLineFormSet = inlineformset_factory(JournalEntry, JournalLine, fields=['account','description','debit','credit'], extra=4, can_delete=True, widgets={'description':forms.TextInput(attrs={'class':'form-control'}),'debit':forms.NumberInput(attrs={'class':'form-control','min':'0','step':'0.01'}),'credit':forms.NumberInput(attrs={'class':'form-control','min':'0','step':'0.01'})})

class FinanceApprovalLimitForm(forms.ModelForm, FinanceFormMixin):
    class Meta: model=FinanceApprovalLimit; fields=['group_name','maximum_amount','may_approve_purchase_orders','may_approve_vouchers','may_reverse_receipts','may_adjust_cashbook']
    def __init__(self,*args,**kwargs): super().__init__(*args,**kwargs); self.style_fields()

from .models import SupplierInvoice
class SupplierInvoiceForm(forms.ModelForm):
    class Meta:
        model = SupplierInvoice
        fields = ['supplier','purchase_order','invoice_number','invoice_date','due_date','category','description','amount']
        widgets = {'invoice_date': forms.DateInput(attrs={'type':'date'}), 'due_date': forms.DateInput(attrs={'type':'date'}), 'description': forms.Textarea(attrs={'rows':3})}
