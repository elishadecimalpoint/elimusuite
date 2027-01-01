from decimal import Decimal
from datetime import date as date_type
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.utils import timezone
from django.core.exceptions import ValidationError
from .tenant import SchoolScopedManager, get_current_school_id

class TimeStamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta: abstract = True


class TenantModel(TimeStamped):
    """Base for school-owned records. Ordinary queries are tenant-scoped."""
    school = models.ForeignKey(
        'school.SchoolProfile', on_delete=models.CASCADE,
        related_name='%(app_label)s_%(class)s_records', db_index=True,
    )
    objects = SchoolScopedManager()
    all_objects = models.Manager()

    class Meta:
        abstract = True

    def ensure_school(self):
        # Existing single-school workflows/tests can still create records without
        # supplying school explicitly. Multi-school jobs must set it deliberately.
        if not getattr(self, 'school_id', None):
            active_school_id = get_current_school_id()
            if active_school_id is not None:
                if active_school_id > 0:
                    self.school_id = active_school_id
                else:
                    raise ValidationError('An active school must be selected before saving this record.')
            else:
                # Compatibility for a trusted single-school shell/test setup only.
                profile = SchoolProfile.objects.order_by('id').first()
                if profile and SchoolProfile.objects.count() == 1:
                    self.school_id = profile.pk
                else:
                    raise ValidationError('A school must be selected before saving this record.')

    def save(self, *args, **kwargs):
        self.ensure_school()
        # Defend against cross-school foreign-key IDs submitted in a forged POST.
        for field in self._meta.fields:
            if not isinstance(field, models.ForeignKey) or field.name == 'school':
                continue
            target_id = getattr(self, field.attname, None)
            target_model = field.remote_field.model
            if not target_id or not any(f.name == 'school' for f in target_model._meta.fields):
                continue
            manager = getattr(target_model, 'all_objects', target_model._base_manager)
            target_school_id = manager.filter(pk=target_id).values_list('school_id', flat=True).first()
            if target_school_id is not None and target_school_id != self.school_id:
                raise ValidationError({field.name: 'This record belongs to a different school.'})
        return super().save(*args, **kwargs)


class SchoolProfile(TimeStamped):
    SCHOOL_TYPE_CHOICES = [
        ('COMPREHENSIVE', 'Comprehensive School'),
        ('SENIOR', 'Senior School'),
    ]

    name = models.CharField(max_length=180, default='My School')
    school_type = models.CharField(
        max_length=20,
        choices=SCHOOL_TYPE_CHOICES,
        default='COMPREHENSIVE',
    )
    code = models.CharField(max_length=30, blank=True)
    address = models.TextField(blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    motto = models.CharField(max_length=255, blank=True)
    currency = models.CharField(max_length=10, default='KES')
    county = models.CharField(max_length=60, blank=True)
    knec_code = models.CharField('KNEC centre code', max_length=20, blank=True)
    OWNERSHIP_CHOICES = [('PUBLIC', 'Public'), ('PRIVATE', 'Private')]
    ownership = models.CharField('The school is', max_length=8, choices=OWNERSHIP_CHOICES, default='PRIVATE')
    registered_name = models.CharField('Registered name', max_length=180, blank=True, help_text='As on the registration certificate, if it differs from the school name.')
    moe_registration_number = models.CharField('MoE registration number', max_length=40, blank=True, help_text='Ministry of Education registration number, e.g. MOE/NKR/P/0456.')
    kra_pin = models.CharField("School's KRA PIN", max_length=15, blank=True, help_text='Optional. Goes on esedu invoices to the school and on tax documents.')
    REGISTRANT_ROLES = [('OWNER', 'Owner or director'), ('PRINCIPAL', 'Principal / head teacher'), ('DEPUTY', 'Deputy principal'), ('BURSAR', 'Bursar / accountant'),
                        ('ADMIN', 'School administrator'), ('ICT', 'ICT officer'), ('OTHER', 'Other')]
    registrant_role = models.CharField('Your role', max_length=10, choices=REGISTRANT_ROLES, blank=True)
    registrant_job_title = models.CharField('Job title', max_length=100, blank=True)
    head_teacher_name = models.CharField(max_length=120, blank=True)
    logo = models.ImageField(upload_to='school_logos/', blank=True)
    library_fine_per_day = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal('0.00'),
                                               help_text='Suggested library fine per overdue day (0 = no automatic fine).')
    offers_early = models.BooleanField('Pre-primary (Baby Class – PP2)', default=True)
    offers_primary = models.BooleanField('Primary school (Grade 1 – Grade 6)', default=True)
    offers_junior = models.BooleanField('Junior school (Grade 7 – Grade 9)', default=True)
    offers_senior = models.BooleanField('Senior school (Grade 10 – Grade 12)', default=False)
    offers_tertiary = models.BooleanField('Tertiary: TVET / college / TVC (Year 1 – Year 4)', default=False)
    final_grade = models.CharField('Senior-most class', max_length=20, blank=True, choices=[('Grade 6', 'Grade 6 (end of primary school)'), ('Grade 9', 'Grade 9 (end of junior school)'), ('Grade 12', 'Grade 12 (end of senior school)')],
                                   help_text='The last class of the school. In automatic promotion its learners become "Class of <year>" instead of moving up. Blank means the highest class the school offers.')
    TERTIARY_TYPES = [('TVET', 'TVET institution'), ('COLLEGE', 'College'), ('TVC', 'Technical and Vocational College (TVC)'), ('OTHER', 'Other')]
    tertiary_type = models.CharField('Type of tertiary institution', max_length=8, choices=TERTIARY_TYPES, blank=True)
    tertiary_type_other = models.CharField('Other (please say)', max_length=80, blank=True)
    tertiary_semesters = models.PositiveSmallIntegerField('Semesters in a year', choices=[(2, 'Two semesters a year'), (3, 'Three semesters a year')], default=2)
    STATUS_CHOICES = [('PENDING', 'Awaiting approval'), ('ACTIVE', 'Active'), ('SUSPENDED', 'Suspended')]
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='ACTIVE', db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_school_profiles')
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='reviewed_school_profiles')
    approved_at = models.DateTimeField(null=True, blank=True)
    PAYMENT_STATUS_CHOICES = [
        ('UNVERIFIED', 'Payment not verified'),
        ('VERIFIED', 'Payment verified'),
    ]
    payment_status = models.CharField(max_length=12, choices=PAYMENT_STATUS_CHOICES, default='UNVERIFIED', db_index=True)
    payment_reference = models.CharField(max_length=100, blank=True)
    payment_verified_at = models.DateTimeField(null=True, blank=True)
    payment_verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='verified_school_payments')
    trial_ends_on = models.DateField(null=True, blank=True, help_text='Free trial end. After it, an unpaid school waits for payment and approval.')
    PENDING_REASONS = [('', '—'), ('NEW', 'New registration'), ('TRIAL_ENDED', 'Free trial ended — awaiting payment')]
    pending_reason = models.CharField(max_length=12, choices=PENDING_REASONS, blank=True, default='')
    payment_submitted_at = models.DateTimeField(null=True, blank=True)

    @property
    def on_trial(self):
        return bool(self.trial_ends_on and self.payment_status != 'VERIFIED' and self.status == 'ACTIVE')

    @property
    def trial_days_left(self):
        from django.utils import timezone as _tz
        return (self.trial_ends_on - _tz.localdate()).days if self.trial_ends_on else None

    def __str__(self):
        return self.name

    @property
    def categories(self):
        from .cbc import categories_for
        return categories_for(self)

    @property
    def allowed_grades(self):
        from .cbc import allowed_grades
        return allowed_grades(self)

    @property
    def period_name(self):
        """'Semester' for a tertiary-only institution, otherwise 'Term'."""
        return 'Semester' if self.offers_tertiary and not (self.offers_early or self.offers_primary or self.offers_junior or self.offers_senior) else 'Term'

    def tertiary_label(self):
        if not self.offers_tertiary:
            return ''
        return self.tertiary_type_other if self.tertiary_type == 'OTHER' and self.tertiary_type_other else self.get_tertiary_type_display() or 'Tertiary'

    @property
    def category_labels(self):
        from .cbc import CATEGORY_CHOICES
        cats = set(self.categories)
        return [label.split(' (')[0] for c, label in CATEGORY_CHOICES if c in cats]

    def save(self, *args, **kwargs):
        if self._state.adding and self.school_type == 'SENIOR' and not self.offers_senior:
            self.offers_early, self.offers_primary, self.offers_junior, self.offers_senior = False, False, False, True
        # keep the legacy type in step with the categories offered
        only_senior = self.offers_senior and not (self.offers_early or self.offers_primary or self.offers_junior or self.offers_tertiary)
        self.school_type = 'SENIOR' if only_senior else 'COMPREHENSIVE'
        super().save(*args, **kwargs)



class SchoolRole(TimeStamped):
    """A reusable set of permissions inside one school."""
    school = models.ForeignKey(SchoolProfile, on_delete=models.CASCADE, related_name='roles')
    name = models.CharField(max_length=80)
    code = models.SlugField(max_length=80)
    permissions = models.JSONField(default=list, blank=True)
    is_system = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'code'], name='uq_school_role_code')]
        ordering = ['name']

    def __str__(self):
        return f'{self.school.name}: {self.name}'


class SchoolMembership(TimeStamped):
    """A user's active access and roles for a single school."""
    school = models.ForeignKey(SchoolProfile, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='school_memberships')
    roles = models.ManyToManyField(SchoolRole, blank=True, related_name='memberships')
    is_active = models.BooleanField(default=True)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='school_memberships_created')
    extra_permissions = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'user'], name='uq_school_member_user')]
        ordering = ['user__username']

    def __str__(self):
        return f'{self.user} @ {self.school}'


class AcademicYear(TenantModel):
    name = models.CharField(max_length=30, unique=False)
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(default=False)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_year_school_name')]

    def __str__(self): return self.name

class Term(TenantModel):
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name='terms')
    name = models.CharField(max_length=30)
    start_date = models.DateField()
    end_date = models.DateField()
    half_term_start = models.DateField(null=True, blank=True)
    half_term_end = models.DateField(null=True, blank=True)
    is_current = models.BooleanField(default=False)
    class Meta: unique_together = [('academic_year','name')]
    def __str__(self): return f'{self.academic_year} - {self.name}'

class ClassLevel(TenantModel):
    name = models.CharField(max_length=60, unique=False)
    level_type = models.CharField(max_length=30, choices=[('PP','Pre-primary'),('PRIMARY','Primary'),('JUNIOR','Junior school'),('SENIOR','Senior school'),('TERTIARY','Tertiary'),('OTHER','Other'),('ALUMNI','Alumni (Class of year)')], default='SENIOR')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_class_school_name')]

    def __str__(self): return self.name

class Stream(TenantModel):
    name = models.CharField(max_length=40)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='streams')
    class Meta: unique_together = [('name','class_level')]
    def __str__(self): return f'{self.class_level} {self.name}'

class Subject(TenantModel):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=20, blank=True)
    class_level = models.ManyToManyField(ClassLevel, blank=True, related_name='subjects')
    DEPARTMENTS = [('SCIENCE', 'Science'), ('ARTS', 'Arts'), ('TECHNICAL', 'Technical'), ('OTHER', 'Others')]
    is_compulsory = models.BooleanField('Compulsory subject', default=True, help_text='Untick for an optional subject.')
    department = models.CharField(max_length=10, choices=DEPARTMENTS, default='OTHER')
    def __str__(self): return self.name

class SubjectPaper(TenantModel):
    """A paper within a subject, including its raw maximum and weighting ratio."""
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='papers')
    name = models.CharField(max_length=60)
    maximum_marks = models.PositiveSmallIntegerField(
        default=100,
        validators=[MinValueValidator(1)],
        help_text='Highest raw mark possible for this paper.',
    )
    ratio = models.DecimalField(
        max_digits=6, decimal_places=2, default=Decimal('1.00'),
        validators=[MinValueValidator(Decimal('0.01'))],
        help_text='Weight of this paper when calculating the subject score.',
    )

    class Meta:
        ordering = ['subject__name', 'name']
        constraints = [models.UniqueConstraint(
            fields=['school', 'subject', 'name'], name='uq_subject_paper_school_name'
        )]

    def __str__(self):
        return f'{self.subject.name} — {self.name}'


class Guardian(TenantModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='school_guardian_profile')
    full_name = models.CharField(max_length=160)
    relationship = models.CharField(max_length=40, blank=True)
    phone = models.CharField(max_length=30)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    def __str__(self): return f'{self.full_name} ({self.phone})'

class Student(TenantModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='school_student_profile')
    STATUS = [('ACTIVE','Active'),('TRANSFERRED','Transferred'),('COMPLETED','Completed'),('INACTIVE','Inactive')]
    admission_number = models.CharField(max_length=40, unique=False)
    first_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=20, choices=[('F','Female'),('M','Male'),('OTHER','Other')], blank=True)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='students')
    stream = models.ForeignKey(Stream, on_delete=models.PROTECT, related_name='students', null=True, blank=True)
    admission_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=20, choices=STATUS, default='ACTIVE')
    guardians = models.ManyToManyField(Guardian, blank=True, related_name='students')
    photo = models.ImageField(upload_to='student_photos/', blank=True)
    notes = models.TextField(blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'admission_number'], name='uq_student_school_adm')]

    def __str__(self): return f'{self.admission_number} - {self.first_name} {self.last_name}'
    @property
    def full_name(self): return ' '.join(x for x in [self.first_name,self.middle_name,self.last_name] if x)

    @property
    def age(self):
        if not self.date_of_birth:
            return None
        today = timezone.localdate()
        return today.year - self.date_of_birth.year - ((today.month, today.day) < (self.date_of_birth.month, self.date_of_birth.day))

class StaffMember(TenantModel):
    full_name = models.CharField(max_length=160)
    staff_number = models.CharField(max_length=40, unique=False)
    role = models.CharField(max_length=80)
    department = models.CharField(max_length=80, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    date_joined = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'staff_number'], name='uq_staff_school_number')]

    def __str__(self): return f'{self.staff_number} - {self.full_name}'

class FeeItem(TenantModel):
    name = models.CharField(max_length=100, unique=False)
    description = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_feeitem_school_name')]

    def __str__(self): return self.name

class FeeCharge(TenantModel):
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='fee_charges')
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT)
    term = models.ForeignKey(Term, on_delete=models.PROTECT)
    fee_item = models.ForeignKey(FeeItem, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    due_date = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    structure = models.ForeignKey('FeeStructure', on_delete=models.SET_NULL, null=True, blank=True, related_name='charges')
    def __str__(self): return f'{self.student} - {self.fee_item}: {self.amount}'

class Payment(TenantModel):
    STATUS = [('ACTIVE', 'Active'), ('REVERSED', 'Reversed')]
    METHOD = [('CASH','Cash'),('MPESA','M-Pesa'),('BANK','Bank'),('CHEQUE','Cheque'),('OTHER','Other'),('BURSARY','Bursary / fee waiver'),('SPONSOR','Sponsor remittance')]
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='payments')
    term = models.ForeignKey(Term, on_delete=models.PROTECT)
    fund = models.CharField('Paying for', max_length=10, choices=[('FEES', 'School fees'), ('TRANSPORT', 'Transport'), ('OTHERS', 'Others')], default='FEES')
    receipt_number = models.CharField(max_length=60, unique=False)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    payment_date = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=20, choices=METHOD, default='MPESA')
    reference = models.CharField(max_length=100, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default='ACTIVE', db_index=True)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='reversed_school_payments')
    reversal_reason = models.TextField(blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'receipt_number'], name='uq_payment_school_receipt')]

    def __str__(self): return f'{self.receipt_number} - {self.amount} ({self.status})'

class Expense(TenantModel):
    date = models.DateField(default=timezone.localdate)
    category = models.CharField(max_length=100)
    description = models.TextField()
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    reference = models.CharField(max_length=100, blank=True)
    PAYMENT_METHOD = [('BANK', 'Bank'), ('CASH', 'Cash'), ('MPESA', 'M-Pesa'), ('CHEQUE', 'Cheque')]
    payment_method = models.CharField(max_length=10, choices=PAYMENT_METHOD, default='BANK',
                                      help_text='Which account the money left from; drives the ledger posting.')
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    # Vehicle running costs: set when the expense is fuel, a repair, a service, tyres, insurance etc. for one of the school's vehicles.
    VEHICLE_COST = [('FUEL', 'Fuel'), ('REPAIR', 'Repair'), ('SERVICE', 'Service / maintenance'), ('TYRES', 'Tyres and batteries'),
                    ('INSURANCE', 'Insurance'), ('LICENCE', 'Licence, inspection and permits'), ('PARKING', 'Parking, tolls and fines'), ('OTHER', 'Other vehicle cost')]
    vehicle = models.ForeignKey('school.Vehicle', on_delete=models.SET_NULL, null=True, blank=True, related_name='cost_entries')
    vehicle_cost_type = models.CharField(max_length=10, choices=VEHICLE_COST, blank=True)
    litres = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal('0.01'))])
    odometer_km = models.PositiveIntegerField('Odometer reading (km)', null=True, blank=True)
    supplier_name = models.CharField('Supplier / garage / station', max_length=120, blank=True)
    def __str__(self): return f'{self.date} {self.category}: {self.amount}'

class CashbookAdjustment(TenantModel):
    DIRECTION = [('IN', 'Money in'), ('OUT', 'Money out')]
    date = models.DateField(default=timezone.localdate)
    direction = models.CharField(max_length=3, choices=DIRECTION)
    description = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    reference = models.CharField(max_length=100, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_cashbook_adjustments')
    def __str__(self): return f'{self.date} {self.get_direction_display()}: {self.amount} — {self.description}'

class Examination(TenantModel):
    # School-based assessment categories used by the CBC/CBE workflow.
    ASSESSMENT_TYPE_CHOICES = [
        ('CAT', 'Continuous Assessment Task / Test'),
        ('SBA', 'School-Based Assessment'),
        ('SUMMATIVE', 'Summative Assessment'),
        ('PRACTICAL', 'Practical / Performance Task'),
        ('PROJECT', 'Project / Portfolio'),
        ('OBSERVATION', 'Observation / Checklist'),
        ('ORAL', 'Oral / Presentation'),
        ('OTHER', 'Other Competency-Based Assessment'),
    ]
    SCORING_MODE_CHOICES = [
        ('OVERALL', 'One overall score per subject'),
        ('PAPERS', 'Paper-by-paper scores with optional ratios'),
    ]

    SERIES_CHOICES = [
        ('OPENER', 'Opener'), ('MIDTERM', 'Mid-term'), ('ENDTERM', 'End-term'),
        ('CAT', 'CAT / test'), ('MOCK', 'Mock'), ('OTHER', 'Other'),
    ]
    name = models.CharField(max_length=100)
    series = models.CharField('Exam', max_length=10, choices=SERIES_CHOICES, default='OTHER', db_index=True,
                              help_text='Opener, mid-term or end-term exam of the term (used to compare like with like).')
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT)
    term = models.ForeignKey(Term, on_delete=models.PROTECT)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT)
    date = models.DateField(null=True, blank=True)
    maximum_marks = models.PositiveSmallIntegerField(default=100, validators=[MinValueValidator(1)])
    assessment_type = models.CharField(
        max_length=20, choices=ASSESSMENT_TYPE_CHOICES, default='SUMMATIVE',
        help_text='Choose the school-based CBE assessment activity.',
    )
    scoring_mode = models.CharField(
        max_length=12, choices=SCORING_MODE_CHOICES, default='OVERALL',
        help_text='Use one score for ordinary assessments, or paper-by-paper scoring when papers are configured for subjects.',
    )
    COMPONENT_CHOICES = [
        ('WRITTEN', 'One written exam per subject'),
        ('PROJECT', 'Project marks only'),
        ('BOTH', 'Written exam and project (weighted)'),
    ]
    component_mode = models.CharField('What is assessed', max_length=8, choices=COMPONENT_CHOICES, default='WRITTEN')
    written_weight = models.PositiveSmallIntegerField('Written exam weight %', default=70, validators=[MaxValueValidator(100)])
    project_weight = models.PositiveSmallIntegerField('Project weight %', default=30, validators=[MaxValueValidator(100)])
    project_maximum = models.PositiveSmallIntegerField('Project marked out of', default=100, validators=[MinValueValidator(1)])

    def clean(self):
        super().clean()
        if self.component_mode == 'BOTH' and (self.written_weight or 0) + (self.project_weight or 0) != 100:
            raise ValidationError({'project_weight': 'Written and project weights must add up to 100%.'})

    def __str__(self): return f'{self.name} - {self.class_level}'

class Mark(TenantModel):
    examination = models.ForeignKey(Examination, on_delete=models.CASCADE, related_name='marks')
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='marks')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    score = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(0)])
    teacher = models.ForeignKey(StaffMember, on_delete=models.SET_NULL, null=True, blank=True)
    remarks = models.CharField(max_length=255, blank=True)
    STATUS = [('', 'Sat'), ('X', 'X – absent'), ('Y', 'Y – irregularity')]
    status = models.CharField(max_length=1, choices=STATUS, blank=True, default='')
    class Meta: unique_together = [('examination','student','subject')]
    def __str__(self): return f'{self.student} {self.subject}: {self.score}'

class PaperMark(TenantModel):
    """Raw score recorded for one learner in one configured subject paper."""
    examination = models.ForeignKey(Examination, on_delete=models.CASCADE, related_name='paper_marks')
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='paper_marks')
    subject_paper = models.ForeignKey(SubjectPaper, on_delete=models.PROTECT, related_name='marks')
    score = models.DecimalField(max_digits=7, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
    teacher = models.ForeignKey(StaffMember, on_delete=models.SET_NULL, null=True, blank=True)
    remarks = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['student_id', 'subject_paper__name']
        constraints = [models.UniqueConstraint(
            fields=['school', 'examination', 'student', 'subject_paper'],
            name='uq_papermark_school_exam_student_paper',
        )]

    def __str__(self):
        return f'{self.student} {self.subject_paper}: {self.score}/{self.subject_paper.maximum_marks}'


class ComponentMark(TenantModel):
    """Written exam and / or project marks for one learner in one subject; the subject Mark is calculated from these."""
    examination = models.ForeignKey(Examination, on_delete=models.CASCADE, related_name='component_marks')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='component_marks')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    written = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    project = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=1, choices=Mark.STATUS, blank=True, default='')
    teacher = models.ForeignKey(StaffMember, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['examination', 'student', 'subject'], name='uq_component_mark')]


class GradeBand(TenantModel):
    name = models.CharField(max_length=30)
    minimum = models.DecimalField(max_digits=5, decimal_places=2, validators=[MinValueValidator(0),MaxValueValidator(100)])
    maximum = models.DecimalField(max_digits=5, decimal_places=2, validators=[MinValueValidator(0),MaxValueValidator(100)])
    points = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    interpretation = models.CharField(max_length=100, blank=True)
    def __str__(self): return f'{self.name} ({self.minimum}-{self.maximum})'

class AttendanceRecord(TenantModel):
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='attendance_records')
    date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=15, choices=[('PRESENT','Present'),('ABSENT','Absent'),('LATE','Late'),('EXCUSED','Excused')])
    reason = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    class Meta: unique_together = [('student','date')]
    def __str__(self): return f'{self.student} {self.date}: {self.status}'

class Lesson(TenantModel):
    WEEKDAYS = [(0,'Monday'),(1,'Tuesday'),(2,'Wednesday'),(3,'Thursday'),(4,'Friday'),(5,'Saturday'),(6,'Sunday')]
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT)
    stream = models.ForeignKey(Stream, on_delete=models.PROTECT, null=True, blank=True)
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    teacher = models.ForeignKey(StaffMember, on_delete=models.PROTECT)
    day = models.PositiveSmallIntegerField(choices=WEEKDAYS)
    start_time = models.TimeField()
    end_time = models.TimeField()
    room = models.CharField(max_length=50, blank=True)
    from_timetable = models.BooleanField(default=False, help_text='Created by publishing a generated timetable.')
    week = models.CharField(max_length=1, choices=[('', 'Every week'), ('A', 'Week A'), ('B', 'Week B')], blank=True, default='')
    def __str__(self): return f'{self.get_day_display()}{" (" + self.week + ")" if self.week else ""} {self.start_time} {self.class_level} {self.subject}'

class Book(TenantModel):
    title = models.CharField(max_length=240)
    isbn = models.CharField(max_length=30, blank=True, db_index=True)
    author = models.CharField(max_length=180, blank=True)
    publisher = models.CharField(max_length=180, blank=True)
    category = models.CharField(max_length=100, blank=True)
    shelf_location = models.CharField(max_length=60, blank=True)
    description = models.TextField(blank=True)
    def __str__(self): return f'{self.title} — {self.author}'

class BookCopy(TenantModel):
    STATUS = [('AVAILABLE','Available'),('BORROWED','Borrowed'),('LOST','Lost'),('DAMAGED','Damaged'),('WITHDRAWN','Withdrawn')]
    book = models.ForeignKey(Book, on_delete=models.PROTECT, related_name='copies')
    accession_number = models.CharField(max_length=50, unique=False)
    status = models.CharField(max_length=20, choices=STATUS, default='AVAILABLE')
    purchase_date = models.DateField(null=True, blank=True)
    purchase_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'accession_number'], name='uq_bookcopy_school_acc')]

    def __str__(self): return f'{self.accession_number}: {self.book.title}'

class Loan(TenantModel):
    copy = models.ForeignKey(BookCopy, on_delete=models.PROTECT, related_name='loans')
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='library_loans', null=True, blank=True)
    staff = models.ForeignKey('StaffMember', on_delete=models.PROTECT, related_name='library_loans', null=True, blank=True)
    issued_at = models.DateField(default=timezone.localdate)
    due_date = models.DateField()
    returned_at = models.DateField(null=True, blank=True)
    fine_amount = models.DecimalField(max_digits=9, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    notes = models.TextField(blank=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=(models.Q(student__isnull=False, staff__isnull=True) | models.Q(student__isnull=True, staff__isnull=False)),
                                              name='loan_one_borrower')]
    def __str__(self): return f'{self.copy} → {self.borrower_name}'
    @property
    def borrower_name(self): return self.student.full_name if self.student_id else (self.staff.full_name if self.staff_id else '')
    @property
    def borrower_detail(self):
        if self.student_id:
            return f'{self.student.admission_number} · {self.student.class_level}'
        return f'Staff {self.staff.staff_number}' if self.staff_id else ''
    @property
    def is_overdue(self): return self.returned_at is None and self.due_date < timezone.localdate()

class LibraryReservation(TenantModel):
    book = models.ForeignKey(Book, on_delete=models.PROTECT, related_name='reservations')
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='book_reservations')
    reserved_on = models.DateField(default=timezone.localdate)
    expires_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=15, choices=[('ACTIVE','Active'),('FULFILLED','Fulfilled'),('CANCELLED','Cancelled')], default='ACTIVE')
    def __str__(self): return f'{self.book} reserved by {self.student}'

class Announcement(TenantModel):
    title = models.CharField(max_length=180)
    message = models.TextField()
    audience = models.CharField(max_length=20, choices=[('ALL','Everyone'),('PARENTS','Parents'),('STAFF','Staff'),('STUDENTS','Students')], default='ALL')
    publish_from = models.DateTimeField(default=timezone.now)
    publish_until = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    def __str__(self): return self.title

class AuditEvent(TenantModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=100)
    model_name = models.CharField(max_length=100, blank=True)
    object_reference = models.CharField(max_length=100, blank=True)
    details = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    def __str__(self): return f'{self.created_at}: {self.action}'

class StudentPromotion(TenantModel):
    """Immutable record of a student's class/stream placement change."""
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='promotion_history')
    from_class = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='promotions_from')
    from_stream = models.ForeignKey(Stream, on_delete=models.PROTECT, null=True, blank=True, related_name='promotions_from')
    to_class = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='promotions_to')
    to_stream = models.ForeignKey(Stream, on_delete=models.PROTECT, null=True, blank=True, related_name='promotions_to')
    effective_date = models.DateField(default=timezone.localdate)
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    processed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    class Meta:
        ordering = ['-effective_date', '-created_at']
    def __str__(self):
        return f'{self.student.admission_number}: {self.from_class} → {self.to_class} ({self.effective_date})'


class ClassProgressionRule(TenantModel):
    """Configurable next-class mapping used for batch promotion."""
    from_class = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='progression_rules_from')
    to_class = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='progression_rules_to')
    active = models.BooleanField(default=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        unique_together = [('from_class', 'to_class')]
        ordering = ['from_class__name']

    def __str__(self):
        return f'{self.from_class.name} → {self.to_class.name}'


class AdmissionNumberConfig(TenantModel):
    """School-wide admission number sequence; configure from Django admin."""
    name = models.CharField(max_length=40, unique=False, default='Default')
    prefix = models.CharField(max_length=20, default='SCH')
    include_year = models.BooleanField(default=True)
    digits = models.PositiveSmallIntegerField(default=4, validators=[MinValueValidator(2), MaxValueValidator(8)])
    next_number = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_admconfig_school_name')]

    def __str__(self):
        return f'{self.name}: {self.prefix}'

class FeeStructure(TenantModel):
    """Reusable fee schedule for a class, academic year and term."""
    name = models.CharField(max_length=140)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='fee_structures')
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name='fee_structures')
    term = models.ForeignKey(Term, on_delete=models.PROTECT, related_name='fee_structures')
    active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-academic_year__start_date', 'class_level__name', 'name']
        constraints = [models.UniqueConstraint(fields=['name', 'class_level', 'academic_year', 'term'], name='unique_fee_structure_scope')]

    def __str__(self):
        return f'{self.name} — {self.class_level} / {self.term}'

    @property
    def total_amount(self):
        return self.lines.aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')


class FeeStructureReversal(TenantModel):
    """Permanent audit record for reversing a class fee-structure application."""
    structure_name = models.CharField(max_length=140)
    class_name = models.CharField(max_length=60)
    academic_year_name = models.CharField(max_length=30)
    term_name = models.CharField(max_length=30)
    reason = models.TextField()
    charges_reversed = models.PositiveIntegerField(default=0)
    amount_reversed = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    reversed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.structure_name} — {self.class_name} ({self.charges_reversed} charges reversed)'


class FeeStructureLine(TenantModel):
    structure = models.ForeignKey(FeeStructure, on_delete=models.CASCADE, related_name='lines')
    fee_item = models.ForeignKey(FeeItem, on_delete=models.PROTECT, related_name='structure_lines')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    due_date = models.DateField(null=True, blank=True)
    optional = models.BooleanField('Optional (charge selected learners only)', default=False)

    class Meta:
        ordering = ['fee_item__name']
        constraints = [models.UniqueConstraint(fields=['structure', 'fee_item'], name='unique_fee_item_per_structure')]

    def __str__(self):
        return f'{self.structure}: {self.fee_item} KSh {self.amount}'


class PaymentAllocation(TenantModel):
    """Amount of a receipt applied to a particular student fee charge."""
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name='allocations')
    charge = models.ForeignKey(FeeCharge, on_delete=models.PROTECT, related_name='allocations')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])

    class Meta:
        ordering = ['payment__payment_date', 'pk']
        constraints = [models.UniqueConstraint(fields=['payment', 'charge'], name='unique_payment_charge_allocation')]

    
    def clean(self):
        from decimal import Decimal, InvalidOperation
        from django.core.exceptions import ValidationError
        from django.db.models import Sum

        if self.amount is not None:
            try:
                amount = Decimal(str(self.amount))
            except (InvalidOperation, TypeError, ValueError):
                raise ValidationError({
                    'amount': 'Enter a valid monetary amount.'
                })
        else:
            amount = None

        if self.payment_id and self.charge_id:
            if self.payment.student_id != self.charge.student_id:
                raise ValidationError(
                    'A payment can only be allocated to a charge belonging to the same student.'
                )

            from .funds import fund_of_item
            if self.pk is None and self.payment.fund != fund_of_item(self.charge.fee_item.name):
                raise ValidationError('School fees, transport and Others money each pay their own charges only.')

            if self.payment.term_id != self.charge.term_id:
                raise ValidationError(
                    'A payment can only be allocated to a charge in the same term.'
                )

            if amount is not None and amount > Decimal('0.00'):
                try:
                    charge_amount = Decimal(str(self.charge.amount))
                    payment_amount = Decimal(str(self.payment.amount))
                except (InvalidOperation, TypeError, ValueError):
                    raise ValidationError(
                        'The fee charge or receipt contains an invalid monetary amount.'
                    )

                charge_paid = (
                    self.charge.allocations
                    .filter(payment__status='ACTIVE')
                    .exclude(pk=self.pk)
                    .aggregate(v=Sum('amount'))['v']
                    or Decimal('0.00')
                )

                payment_allocated = (
                    self.payment.allocations
                    .exclude(pk=self.pk)
                    .aggregate(v=Sum('amount'))['v']
                    or Decimal('0.00')
                )

                if charge_paid + amount > charge_amount:
                    raise ValidationError({
                        'amount': 'Allocation cannot exceed the outstanding balance of this fee charge.'
                    })

                if payment_allocated + amount > payment_amount:
                    raise ValidationError({
                        'amount': 'Total allocations cannot exceed the receipt amount.'
                    })

        if amount is not None and amount <= Decimal('0.00'):
            raise ValidationError({
                'amount': 'Allocation amount must be greater than zero.'
            })


    def save(self, *args, **kwargs):
        self.ensure_school(); self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.payment.receipt_number} → {self.charge.fee_item}: {self.amount}'

class ReceiptSequence(TenantModel):
    year = models.PositiveSmallIntegerField(unique=False)
    next_number = models.PositiveIntegerField(default=1)
    prefix = models.CharField(max_length=20, default='RCT')
    digits = models.PositiveSmallIntegerField(default=5)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'year'], name='uq_receiptseq_school_year')]

    def __str__(self):
        return f'{self.prefix}/{self.year} — next {self.next_number}'

# Extended purchasing, treasury and double-entry accounting models.
class Supplier(TenantModel):
    name = models.CharField(max_length=180, unique=False)
    contact_person = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    tax_pin = models.CharField(max_length=40, blank=True)
    payment_terms = models.CharField(max_length=120, blank=True)
    active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_supplier_school_name')]

    def __str__(self): return self.name

class FinanceApprovalLimit(TenantModel):
    group_name = models.CharField(max_length=80, unique=False)
    maximum_amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
    may_approve_purchase_orders = models.BooleanField(default=True)
    may_approve_vouchers = models.BooleanField(default=True)
    may_reverse_receipts = models.BooleanField(default=False)
    may_adjust_cashbook = models.BooleanField(default=False)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'group_name'], name='uq_limit_school_group')]

    def __str__(self): return f'{self.group_name}: KSh {self.maximum_amount}'

class PurchaseOrder(TenantModel):
    STATUS = [('DRAFT','Draft'),('SUBMITTED','Submitted'),('APPROVED','Approved'),('REJECTED','Rejected'),('RECEIVED','Received'),('CANCELLED','Cancelled')]
    order_number = models.CharField(max_length=50, unique=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name='purchase_orders')
    order_date = models.DateField(default=timezone.localdate)
    expected_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=15, choices=STATUS, default='DRAFT', db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_purchase_orders')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_purchase_orders')
    approved_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'order_number'], name='uq_po_school_number')]

    def __str__(self): return self.order_number
    @property
    def total(self): return sum((line.line_total for line in self.lines.all()), Decimal('0.00'))

class PurchaseOrderLine(TenantModel):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name='lines')
    description = models.CharField(max_length=220)
    quantity = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
    def __str__(self): return f'{self.purchase_order.order_number}: {self.description}'
    @property
    def line_total(self): return self.quantity * self.unit_price

class PaymentVoucher(TenantModel):
    STATUS = [('DRAFT','Draft'),('SUBMITTED','Submitted'),('APPROVED','Approved'),('REJECTED','Rejected'),('PAID','Paid'),('CANCELLED','Cancelled')]
    METHOD = [('CASH','Cash'),('MPESA','M-Pesa'),('BANK','Bank transfer'),('CHEQUE','Cheque')]
    voucher_number = models.CharField(max_length=50, unique=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name='vouchers', null=True, blank=True)
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name='vouchers', null=True, blank=True)
    supplier_invoice = models.ForeignKey('SupplierInvoice', on_delete=models.PROTECT, related_name='payment_vouchers', null=True, blank=True)
    voucher_date = models.DateField(default=timezone.localdate)
    description = models.TextField()
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    method = models.CharField(max_length=10, choices=METHOD, default='BANK')
    reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=15, choices=STATUS, default='DRAFT', db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_payment_vouchers')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_payment_vouchers')
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='paid_payment_vouchers')
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'voucher_number'], name='uq_voucher_school_no')]

    def __str__(self): return self.voucher_number

class PettyCashTransaction(TenantModel):
    DIRECTION = [('IN','Cash received / replenishment'),('OUT','Cash spent')]
    date = models.DateField(default=timezone.localdate)
    direction = models.CharField(max_length=3, choices=DIRECTION)
    category = models.CharField(max_length=100)
    description = models.CharField(max_length=240)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    receipt_or_voucher = models.CharField(max_length=100, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='recorded_petty_cash')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_petty_cash')
    approved = models.BooleanField(default=False)
    def __str__(self): return f'{self.date} {self.direction} {self.amount} {self.category}'

class BankAccount(TenantModel):
    name = models.CharField(max_length=100)
    institution = models.CharField(max_length=120, blank=True)
    account_number_masked = models.CharField(max_length=40, blank=True, help_text='Store a masked account number only, e.g. ****1234')
    channel = models.CharField(max_length=20, choices=[('BANK','Bank'),('MPESA','M-Pesa')], default='BANK')
    opening_balance = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    active = models.BooleanField(default=True)
    def __str__(self): return f'{self.name} ({self.get_channel_display()})'

class BankStatementLine(TenantModel):
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name='statement_lines')
    transaction_date = models.DateField()
    description = models.CharField(max_length=240)
    reference = models.CharField(max_length=100, blank=True)
    amount_signed = models.DecimalField(max_digits=14, decimal_places=2, help_text='Positive for money in, negative for money out')
    matched_payment = models.ForeignKey(Payment, on_delete=models.PROTECT, null=True, blank=True, related_name='bank_statement_matches')
    matched_voucher = models.ForeignKey(PaymentVoucher, on_delete=models.PROTECT, null=True, blank=True, related_name='bank_statement_matches')
    reconciled = models.BooleanField(default=False)
    reconciled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    reconciled_at = models.DateTimeField(null=True, blank=True)
    class Meta: ordering = ['transaction_date','pk']
    def __str__(self): return f'{self.account} {self.transaction_date} {self.amount_signed}'

class LedgerAccount(TenantModel):
    TYPE = [('ASSET','Asset'),('LIABILITY','Liability'),('EQUITY','Equity'),('INCOME','Income'),('EXPENSE','Expense')]
    code = models.CharField(max_length=20, unique=False)
    name = models.CharField(max_length=140)
    account_type = models.CharField(max_length=12, choices=TYPE)
    active = models.BooleanField(default=True)
    system_account = models.BooleanField(default=False)
    description = models.TextField(blank=True)
    IPSAS_CATEGORY = [
        ('', 'Automatic (from code)'),
        ('CASH', 'Cash and cash equivalents'), ('RECEIVABLE_EXCHANGE', 'Receivables from exchange transactions'),
        ('RECEIVABLE_NONEXCHANGE', 'Receivables from non-exchange transactions'), ('INVENTORY', 'Inventories'),
        ('PREPAYMENT', 'Prepayments'), ('PPE', 'Property, plant and equipment'), ('INTANGIBLE', 'Intangible assets'),
        ('PAYABLE', 'Trade and other payables'), ('DEFERRED_REVENUE', 'Fees received in advance / deferred revenue'), ('UNSPENT_GRANTS', 'Unspent conditional grants and transfers (IPSAS 23)'),
        ('PROVISION', 'Provisions'), ('BORROWING', 'Borrowings'),
        ('ACCUMULATED_SURPLUS', 'Accumulated surplus'), ('RESERVE', 'Reserves'), ('CAPITAL_FUND', 'Capital fund'),
        ('REV_EXCHANGE', 'Revenue from exchange transactions'), ('REV_NONEXCHANGE', 'Revenue from non-exchange transactions (grants, capitation, donations)'),
        ('EXP_EMPLOYEE', 'Employee costs'), ('EXP_DEPRECIATION', 'Depreciation and amortisation'),
        ('EXP_REPAIRS', 'Repairs and maintenance'), ('EXP_GOODS', 'Use of goods and services'),
        ('EXP_FINANCE', 'Finance costs'), ('EXP_OTHER', 'Other expenses'),
    ]
    ipsas_category = models.CharField(max_length=24, choices=IPSAS_CATEGORY, blank=True,
                                      help_text='Line on the IPSAS statements. Leave automatic unless your accountant advises otherwise.')
    class Meta:
        ordering = ['code']
        constraints = [models.UniqueConstraint(fields=['school', 'code'], name='uq_ledger_school_code')]
    def __str__(self): return f'{self.code} — {self.name}'

class JournalEntry(TenantModel):
    STATUS = [('DRAFT','Draft'),('POSTED','Posted'),('REVERSED','Reversed')]
    entry_number = models.CharField(max_length=50, unique=False)
    entry_date = models.DateField(default=timezone.localdate)
    description = models.CharField(max_length=240)
    source_type = models.CharField(max_length=40, blank=True)
    source_reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default='DRAFT', db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_journal_entries')
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='posted_journal_entries')
    posted_at = models.DateTimeField(null=True, blank=True)
    reversal_of = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='reversal_entries')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'entry_number'], name='uq_journal_school_no'), models.UniqueConstraint(fields=['school', 'source_type', 'source_reference'], condition=~models.Q(source_type='') & ~models.Q(source_reference=''), name='uq_gl_school_source_ref')]
    def __str__(self): return self.entry_number
    @property
    def total_debits(self): return sum((line.debit for line in self.lines.all()), Decimal('0.00'))
    @property
    def total_credits(self): return sum((line.credit for line in self.lines.all()), Decimal('0.00'))
    @property
    def is_balanced(self): return self.total_debits == self.total_credits and self.total_debits > 0

class JournalLine(TenantModel):
    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name='lines')
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name='journal_lines')
    description = models.CharField(max_length=240, blank=True)
    debit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'), validators=[MinValueValidator(Decimal('0'))])
    credit = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'), validators=[MinValueValidator(Decimal('0'))])
    def clean(self):
        from django.core.exceptions import ValidationError
        if self.debit < 0 or self.credit < 0: raise ValidationError('Debit and credit values cannot be negative.')
        if (self.debit > 0 and self.credit > 0) or (self.debit == 0 and self.credit == 0):
            raise ValidationError('Each journal line must have either a positive debit or a positive credit, not both.')
        if self.entry_id and self.entry.status != 'DRAFT': raise ValidationError('Posted journal entries cannot be edited; create a reversing entry instead.')
    def save(self, *args, **kwargs): self.ensure_school(); self.full_clean(); return super().save(*args, **kwargs)
    def __str__(self): return f'{self.entry} — {self.account}'

class SupplierInvoice(TenantModel):
    STATUS = [('DRAFT','Draft'),('POSTED','Posted'),('CANCELLED','Cancelled')]
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name='invoices')
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, null=True, blank=True, related_name='invoices')
    invoice_number = models.CharField(max_length=80, unique=False)
    invoice_date = models.DateField(default=timezone.localdate)
    due_date = models.DateField(null=True, blank=True)
    category = models.CharField(max_length=100, default='Administration')
    description = models.TextField()
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    status = models.CharField(max_length=12, choices=STATUS, default='DRAFT', db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_supplier_invoices')
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='posted_supplier_invoices')
    posted_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'invoice_number'], name='uq_invoice_school_no')]

    def __str__(self): return f'{self.supplier} — {self.invoice_number}'


class SMSMessage(TenantModel):
    STATUS = [('QUEUED','Queued'),('SENT','Sent'),('FAILED','Failed'),('SIMULATED','Simulated (not sent)')]
    recipient = models.CharField(max_length=30, db_index=True)
    message = models.TextField()
    status = models.CharField(max_length=15, choices=STATUS, default='QUEUED', db_index=True)
    provider_reference = models.CharField(max_length=120, blank=True)
    provider_response = models.TextField(blank=True)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    def __str__(self): return f'{self.recipient} - {self.status}'

class Vehicle(TenantModel):
    registration = models.CharField(max_length=20)
    make_model = models.CharField('Make / model', max_length=80, blank=True)
    capacity = models.PositiveSmallIntegerField(default=33)
    driver_name = models.CharField(max_length=120, blank=True)
    driver_phone = models.CharField(max_length=30, blank=True)
    driver_licence_expiry = models.DateField(null=True, blank=True)
    conductor_name = models.CharField(max_length=120, blank=True)
    insurance_expiry = models.DateField(null=True, blank=True)
    inspection_expiry = models.DateField('NTSA inspection expiry', null=True, blank=True)
    active = models.BooleanField(default=True)
    TYPE_CHOICES = [('BUS', 'Bus / matatu'), ('VAN', 'Van / minibus'), ('PICKUP', 'Pick-up'), ('TRUCK', 'Lorry / truck'), ('CAR', 'Car / SUV'),
                    ('TRACTOR', 'Tractor'), ('MOTORBIKE', 'Motorbike'), ('OTHER', 'Other')]
    FUEL_CHOICES = [('DIESEL', 'Diesel'), ('PETROL', 'Petrol'), ('ELECTRIC', 'Electric'), ('HYBRID', 'Hybrid'), ('OTHER', 'Other')]
    vehicle_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default='BUS')
    fuel_type = models.CharField(max_length=10, choices=FUEL_CHOICES, default='DIESEL')
    odometer_km = models.PositiveIntegerField('Current odometer (km)', null=True, blank=True)
    earns_income = models.BooleanField('Earns income (hire, goods carried, charter)', default=False,
                                       help_text='Tick for a vehicle that also carries goods or is hired out, so payments received can be recorded against it.')
    used_for_learners = models.BooleanField('Carries learners (school transport)', default=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['registration']
        constraints = [models.UniqueConstraint(fields=['school', 'registration'], name='uq_vehicle_registration')]

    def __str__(self):
        return f'{self.registration} ({self.capacity} seats)'

    def expiring(self, within_days=30):
        soon = timezone.localdate() + timezone.timedelta(days=within_days)
        return [label for label, d in (('Insurance', self.insurance_expiry), ('Inspection', self.inspection_expiry), ('Driver licence', self.driver_licence_expiry)) if d and d <= soon]


class VehicleIncome(TenantModel):
    """Money received for work done by a vehicle that earns income (goods carried, hire, charter, extra trips)."""
    INCOME_TYPE = [('GOODS', 'Goods carried'), ('HIRE', 'Vehicle hire'), ('CHARTER', 'Charter / trip for another school or group'),
                   ('LEARNERS', 'Transport charges (non-fee paying)'), ('OTHER', 'Other vehicle income')]
    METHOD = [('CASH', 'Cash'), ('MPESA', 'M-Pesa'), ('BANK', 'Bank'), ('CHEQUE', 'Cheque')]
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name='income_entries')
    date = models.DateField(default=timezone.localdate)
    income_type = models.CharField(max_length=10, choices=INCOME_TYPE, default='GOODS')
    customer = models.CharField('Paid by (customer)', max_length=140, blank=True)
    description = models.CharField(max_length=240, help_text='E.g. carried 40 bags of maize from Bomet to the school store.')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    payment_method = models.CharField(max_length=8, choices=METHOD, default='MPESA')
    reference = models.CharField(max_length=100, blank=True, help_text='M-Pesa code, cheque or receipt number.')
    distance_km = models.PositiveIntegerField('Distance (km)', null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='vehicle_income_records')

    class Meta:
        ordering = ['-date', '-pk']

    def __str__(self):
        return f'{self.date} {self.vehicle.registration}: {self.amount}'


class TransportRoute(TenantModel):
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=120)
    pickup_points = models.TextField(blank=True, help_text='Pickup areas/stops served by this route.')
    vehicle = models.ForeignKey(Vehicle, on_delete=models.SET_NULL, null=True, blank=True, related_name='routes')
    distance_km = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    one_way_charge = models.DecimalField('One-way charge per day (KES)', max_digits=10, decimal_places=2, null=True, blank=True,
                                         help_text='Term charge = one-way charge × 2 × (term days − 1).')
    morning_departure = models.TimeField(null=True, blank=True)
    evening_departure = models.TimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['school', 'code'], name='uq_transport_school_code')]

    def __str__(self):
        return f'{self.code} — {self.name}'


class TransportStop(TenantModel):
    """A pickup point on a route. If it has a termly amount, that price overrides the route rate."""
    route = models.ForeignKey(TransportRoute, on_delete=models.CASCADE, related_name='stops')
    name = models.CharField(max_length=120)
    order = models.PositiveSmallIntegerField(default=1)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    term_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                      validators=[MinValueValidator(Decimal('0.01'))],
                                      help_text='Leave empty to charge the route rate.')
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['route__name', 'order', 'name']
        constraints = [models.UniqueConstraint(fields=['school', 'route', 'name'], name='uq_transport_stop_name')]

    def __str__(self):
        return f'{self.route.name} › {self.name}'


class StudentTransportAssignment(TenantModel):
    STATUS = [('ACTIVE', 'Active'), ('ENDED', 'Ended'), ('CANCELLED', 'Cancelled')]
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='transport_assignments')
    route = models.ForeignKey(TransportRoute, on_delete=models.PROTECT, related_name='assignments')
    pickup_stop = models.ForeignKey('TransportStop', on_delete=models.PROTECT, null=True, blank=True, related_name='assignments')
    TRIP = [('TWO_WAY', 'Morning and evening'), ('MORNING', 'Morning only'), ('EVENING', 'Evening only')]
    trip_type = models.CharField(max_length=8, choices=TRIP, default='TWO_WAY')
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name='transport_assignments')
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default='ACTIVE')
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['route__name', 'student__last_name', 'student__first_name']
        constraints = [models.UniqueConstraint(fields=['school', 'student', 'academic_year', 'start_date'], name='uq_transport_assign_start')]

    def clean(self):
        super().clean()
        if self.end_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': 'End date cannot be earlier than the start date.'})
        if self.pickup_stop_id and self.route_id and self.pickup_stop.route_id != self.route_id:
            raise ValidationError({'pickup_stop': 'The pickup stop must be on the selected route.'})
        if self.student_id and self.academic_year_id:
            # Treat open-ended assignments as lasting through the maximum date so
            # a future assignment cannot overlap another active route assignment.
            new_end = self.end_date or date_type.max
            overlaps = StudentTransportAssignment.objects.filter(
                student_id=self.student_id, academic_year_id=self.academic_year_id, status='ACTIVE',
                start_date__lte=new_end,
            ).exclude(pk=self.pk).filter(
                models.Q(end_date__isnull=True) | models.Q(end_date__gte=self.start_date)
            )
            if overlaps.exists() and self.status == 'ACTIVE':
                raise ValidationError('This student already has an overlapping active transport assignment for the academic year.')

    def save(self, *args, **kwargs):
        self.ensure_school()
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.student} — {self.route}'


class TransportRouteRate(TenantModel):
    route = models.ForeignKey(TransportRoute, on_delete=models.PROTECT, related_name='rates')
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name='transport_rates')
    term = models.ForeignKey(Term, on_delete=models.PROTECT, related_name='transport_rates')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    due_date = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['-academic_year__start_date', 'term__start_date', 'route__name']
        constraints = [models.UniqueConstraint(fields=['school', 'route', 'academic_year', 'term'], name='uq_transport_rate_scope')]

    def clean(self):
        super().clean()
        if self.term_id and self.academic_year_id and self.term.academic_year_id != self.academic_year_id:
            raise ValidationError({'term': 'The selected term must belong to the selected academic year.'})

    def save(self, *args, **kwargs):
        self.ensure_school()
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.route} — {self.term}: KSh {self.amount}'


class TransportInvoice(TenantModel):
    STATUS = [('OPEN', 'Open'), ('PART_PAID', 'Part paid'), ('PAID', 'Paid'), ('CANCELLED', 'Cancelled')]
    invoice_number = models.CharField(max_length=60)
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='transport_invoices')
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name='transport_invoices')
    term = models.ForeignKey(Term, on_delete=models.PROTECT, related_name='transport_invoices')
    assignment = models.ForeignKey(StudentTransportAssignment, on_delete=models.PROTECT, related_name='invoices')
    route_rate = models.ForeignKey(TransportRouteRate, on_delete=models.PROTECT, related_name='invoices', null=True, blank=True)
    fare = models.ForeignKey('TransportFare', on_delete=models.SET_NULL, related_name='invoices', null=True, blank=True)
    amount_due = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    issued_on = models.DateField(default=timezone.localdate)
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default='OPEN', db_index=True)

    class Meta:
        ordering = ['-issued_on', 'student__last_name', 'student__first_name']
        constraints = [
            models.UniqueConstraint(fields=['school', 'invoice_number'], name='uq_transport_invoice_no'),
            models.UniqueConstraint(fields=['school', 'student', 'term'], name='uq_transport_invoice_term'),
        ]

    def clean(self):
        super().clean()
        if self.assignment_id and self.student_id and self.assignment.student_id != self.student_id:
            raise ValidationError({'student': 'Student must match the assigned transport record.'})
        if self.assignment_id and self.academic_year_id and self.assignment.academic_year_id != self.academic_year_id:
            raise ValidationError({'academic_year': 'Academic year must match the student transport assignment.'})
        if self.assignment_id and self.term_id and self.assignment.school_id != self.school_id:
            raise ValidationError({'assignment': 'Transport assignment must belong to this school.'})
        if self.assignment_id and self.route_rate_id and self.assignment.route_id != self.route_rate.route_id:
            raise ValidationError({'route_rate': 'Route rate must match the assigned route.'})
        if self.route_rate_id and self.term_id and self.route_rate.term_id != self.term_id:
            raise ValidationError({'term': 'Route rate must match the selected term.'})
        if self.route_rate_id and self.academic_year_id and self.route_rate.academic_year_id != self.academic_year_id:
            raise ValidationError({'academic_year': 'Route rate must match the selected academic year.'})

    def save(self, *args, **kwargs):
        self.ensure_school()
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def paid_amount(self):
        return self.payments.filter(status='ACTIVE').aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')

    @property
    def balance(self):
        return max(self.amount_due - self.paid_amount, Decimal('0.00'))

    def refresh_status(self, save=True):
        paid = self.paid_amount
        new_status = 'PAID' if paid >= self.amount_due else ('PART_PAID' if paid > 0 else 'OPEN')
        if self.status != 'CANCELLED':
            self.status = new_status
            if save:
                self.save(update_fields=['status', 'updated_at'])
        return self.status

    def __str__(self):
        return self.invoice_number


class TransportPayment(TenantModel):
    METHOD = [('CASH', 'Cash'), ('MPESA', 'M-Pesa'), ('BANK', 'Bank'), ('CHEQUE', 'Cheque'), ('OTHER', 'Other')]
    STATUS = [('ACTIVE', 'Active'), ('REVERSED', 'Reversed')]
    invoice = models.ForeignKey(TransportInvoice, on_delete=models.PROTECT, related_name='payments')
    receipt_number = models.CharField(max_length=60)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    payment_date = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=12, choices=METHOD, default='MPESA')
    reference = models.CharField(max_length=100, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default='ACTIVE')
    reversed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='reversed_transport_payments')
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.TextField(blank=True)

    class Meta:
        ordering = ['-payment_date', '-pk']
        constraints = [models.UniqueConstraint(fields=['school', 'receipt_number'], name='uq_transport_receipt_no')]

    def clean(self):
        super().clean()
        if self.amount is None or self.amount <= 0:
            raise ValidationError({'amount': 'Payment must be greater than zero.'})
        if self.invoice_id and self.status == 'ACTIVE':
            invoice = TransportInvoice.all_objects.get(pk=self.invoice_id)
            already_paid = invoice.payments.filter(status='ACTIVE').exclude(pk=self.pk).aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')
            if already_paid + self.amount > invoice.amount_due:
                raise ValidationError({'amount': 'This payment exceeds the outstanding transport balance.'})

    def save(self, *args, **kwargs):
        self.ensure_school()
        self.full_clean()
        result = super().save(*args, **kwargs)
        self.invoice.refresh_status()
        return result

    def __str__(self):
        return f'{self.receipt_number} — KSh {self.amount}'



class TransportFare(TenantModel):
    """Termly fare for a route, optionally for one pickup point and one trip type."""
    route = models.ForeignKey(TransportRoute, on_delete=models.CASCADE, related_name='fares')
    stop = models.ForeignKey(TransportStop, on_delete=models.CASCADE, null=True, blank=True, related_name='fares',
                             help_text='Leave empty for the whole route.')
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name='transport_fares')
    term = models.ForeignKey(Term, on_delete=models.PROTECT, related_name='transport_fares')
    trip_type = models.CharField(max_length=8, choices=StudentTransportAssignment.TRIP, default='TWO_WAY')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    due_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['route__name', 'stop__order', 'trip_type']

    def clean(self):
        if self.stop_id and self.route_id and self.stop.route_id != self.route_id:
            raise ValidationError({'stop': 'This pickup point is on another route.'})
        if self.term_id and self.academic_year_id and self.term.academic_year_id != self.academic_year_id:
            raise ValidationError({'term': 'The term must belong to the academic year.'})
        dup = TransportFare.objects.filter(route_id=self.route_id, stop_id=self.stop_id, term_id=self.term_id,
                                           trip_type=self.trip_type).exclude(pk=self.pk)
        if dup.exists():
            raise ValidationError('A fare for this route, pickup point, term and trip already exists.')

    def save(self, *args, **kwargs):
        self.ensure_school()
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.route.code} {self.stop.name if self.stop_id else "(whole route)"} {self.get_trip_type_display()}: {self.amount}'



class FeeStructureDeletion(TenantModel):
    """The record kept when a fee structure is deleted: a PDF of the affected learners as they stood at that moment."""
    name = models.CharField(max_length=140)
    scope = models.CharField(max_length=200)
    learners = models.PositiveIntegerField(default=0)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    pdf = models.BinaryField()

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name
