from django.contrib import admin
from .models import (SchoolProfile, AcademicYear, Term, ClassLevel, Stream, Subject, SubjectPaper, PaperMark, Guardian, Student, StaffMember, FeeItem, FeeCharge, Payment, Expense, Examination, Mark, GradeBand, AttendanceRecord, Lesson, Book, BookCopy, Loan, LibraryReservation, Announcement, AuditEvent, StudentPromotion, ClassProgressionRule, AdmissionNumberConfig, FeeStructure, FeeStructureLine, PaymentAllocation, ReceiptSequence, CashbookAdjustment, Supplier, FinanceApprovalLimit, PurchaseOrder, PurchaseOrderLine, PaymentVoucher, PettyCashTransaction, BankAccount, BankStatementLine, LedgerAccount, JournalEntry, JournalLine, SupplierInvoice)
admin.site.site_header = 'School Management System'
admin.site.site_title = 'School Administration'
admin.site.index_title = 'Manage school operations'
# The Django admin site is reserved for platform super administrators. School-level access is managed through ElimuSuite RBAC.
admin.site.has_permission = lambda request: bool(request.user.is_active and request.user.is_superuser)

@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ('admission_number','first_name','last_name','class_level','stream','status')
    list_filter = ('status','class_level','stream','gender')
    search_fields = ('admission_number','first_name','middle_name','last_name','guardians__full_name','guardians__phone')
    filter_horizontal = ('guardians',)
    list_per_page = 50

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('receipt_number','student','term','amount','payment_date','method','status','reversed_by')
    list_filter = ('payment_date','method','term','status')
    search_fields = ('receipt_number','student__admission_number','student__first_name','student__last_name','reference')
    date_hierarchy = 'payment_date'

@admin.register(FeeCharge)
class FeeChargeAdmin(admin.ModelAdmin):
    list_display = ('student','fee_item','academic_year','term','amount','due_date')
    list_filter = ('academic_year','term','fee_item')
    search_fields = ('student__admission_number','student__first_name','student__last_name')

@admin.register(Book)
class BookAdmin(admin.ModelAdmin):
    list_display = ('title','author','isbn','category')
    list_filter = ('category','publisher')
    search_fields = ('title','author','isbn','publisher')

@admin.register(BookCopy)
class BookCopyAdmin(admin.ModelAdmin):
    list_display = ('accession_number','book','status','shelf_location')
    list_filter = ('status','book__category')
    search_fields = ('accession_number','book__title','book__isbn')
    @admin.display(description='Shelf')
    def shelf_location(self, obj): return obj.book.shelf_location

@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
    list_display = ('copy','student','issued_at','due_date','returned_at','fine_amount','overdue')
    list_filter = ('issued_at','returned_at')
    search_fields = ('copy__accession_number','copy__book__title','student__admission_number','student__first_name','student__last_name')
    @admin.display(boolean=True, description='Overdue')
    def overdue(self, obj): return obj.is_overdue

@admin.register(Mark)
class MarkAdmin(admin.ModelAdmin):
    list_display = ('examination','student','subject','score','teacher')
    list_filter = ('examination','subject')
    search_fields = ('student__admission_number','student__first_name','student__last_name','subject__name')

@admin.register(AttendanceRecord)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ('date','student','status','reason','recorded_by')
    list_filter = ('date','status','student__class_level','student__stream')
    search_fields = ('student__admission_number','student__first_name','student__last_name')
    date_hierarchy = 'date'

for model in [SchoolProfile, AcademicYear, Term, ClassLevel, Stream, Subject, SubjectPaper, PaperMark, Guardian, StaffMember, FeeItem, Expense, Examination, GradeBand, Lesson, LibraryReservation, Announcement, AuditEvent, StudentPromotion, ClassProgressionRule, AdmissionNumberConfig, FeeStructure, FeeStructureLine, PaymentAllocation, ReceiptSequence, CashbookAdjustment]:
    try: admin.site.register(model)
    except admin.sites.AlreadyRegistered: pass

from .models import (Supplier, PurchaseOrder, PurchaseOrderLine, PaymentVoucher,
    PettyCashTransaction, BankAccount, BankStatementLine, LedgerAccount,
    JournalEntry, JournalLine, FinanceApprovalLimit)

class PurchaseOrderLineInline(admin.TabularInline):
    model = PurchaseOrderLine
    extra = 1

@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ('order_number','supplier','order_date','status','created_by','approved_by')
    list_filter = ('status','order_date')
    search_fields = ('order_number','supplier__name')
    inlines = [PurchaseOrderLineInline]

@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    list_display = ('entry_number','entry_date','description','status','created_by','posted_by')
    list_filter = ('status','entry_date')
    search_fields = ('entry_number','description','source_reference')

for model in [Supplier, PaymentVoucher, PettyCashTransaction, BankAccount, BankStatementLine, JournalLine, FinanceApprovalLimit]:
    try: admin.site.register(model)
    except admin.sites.AlreadyRegistered: pass


@admin.register(SupplierInvoice)
class SupplierInvoiceAdmin(admin.ModelAdmin):
    list_display = ('invoice_number','supplier','invoice_date','due_date','amount','status','posted_by')
    list_filter = ('status','invoice_date','supplier')
    search_fields = ('invoice_number','supplier__name','description')

@admin.register(LedgerAccount)
class LedgerAccountAdmin(admin.ModelAdmin):
    list_display = ('code','name','account_type','active','system_account')
    list_filter = ('account_type','active','system_account')
    search_fields = ('code','name')

for model in (Supplier, FinanceApprovalLimit, PurchaseOrder, PurchaseOrderLine, PaymentVoucher, PettyCashTransaction, BankAccount, BankStatementLine, JournalLine):
    try: admin.site.register(model)
    except admin.sites.AlreadyRegistered: pass

from .models import SMSMessage
@admin.register(SMSMessage)
class SMSMessageAdmin(admin.ModelAdmin):
    list_display = ('created_at','recipient','status','sent_by','sent_at')
    list_filter = ('status','created_at')
    search_fields = ('recipient','message','provider_reference')
    readonly_fields = ('created_at','updated_at','status','provider_response','provider_reference','sent_at')

from .models import SchoolRole, SchoolMembership, TransportRoute, StudentTransportAssignment, TransportRouteRate, TransportInvoice, TransportPayment
for model in [SchoolRole, SchoolMembership, TransportRoute, StudentTransportAssignment, TransportRouteRate, TransportInvoice, TransportPayment]:
    try: admin.site.register(model)
    except admin.sites.AlreadyRegistered: pass
