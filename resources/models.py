"""Resource library: exams, notes, schemes, lesson plans, past papers and more, with paid memberships.

Collections with no school are the shared platform library (managed by the platform owner and sold by
membership). Collections with a school are that school's own uploads, visible only to its users.
"""
import os
import secrets
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from fintech.models import encrypt, decrypt

LEVEL_GROUPS = [
    ('senior', 'Senior School (Grades 10–12)', [('G12', 'Grade 12'), ('G11', 'Grade 11'), ('G10', 'Grade 10')]),
    ('junior', 'Junior School (Grades 7–9)', [('G9', 'Grade 9'), ('G8', 'Grade 8'), ('G7', 'Grade 7')]),
    ('primary', 'Primary School (Grades 1–6)', [('G6', 'Grade 6'), ('G5', 'Grade 5'), ('G4', 'Grade 4'), ('G3', 'Grade 3'), ('G2', 'Grade 2'), ('G1', 'Grade 1')]),
    ('early', 'PP1, PP2 & Playgroup', [('PP2', 'PP2'), ('PP1', 'PP1'), ('PLAYGROUP', 'Playgroup')]),
    ('kcse', 'KCSE / Form 1–4', [('F4', 'Form 4'), ('F3', 'Form 3'), ('F2', 'Form 2'), ('F1', 'Form 1')]),
    ('general', 'All levels', [('ALL', 'All levels')]),
]
LEVELS = [lv for _, _, lvls in LEVEL_GROUPS for lv in lvls]
LEVEL_LABEL = dict(LEVELS)
LEVEL_GROUP_OF = {code: g for g, _, lvls in LEVEL_GROUPS for code, _ in lvls}

TYPES = [
    ('EXAM', 'Exams', 'Exams & marking schemes', 'Browse exam collections by level, term and subject.'),
    ('NOTES', 'Notes', 'Revision notes', 'Revision notes by grade and form.'),
    ('LESSON_PLAN', 'Lesson Plans', 'Lesson plans', 'Classroom planning resources.'),
    ('SCHEME', 'Schemes of Work', 'Schemes of work', 'Schemes of work for your grade or form.'),
    ('TOPICAL', 'Topicals', 'Topical questions', 'Topic-by-topic questions and answers.'),
    ('MOCK', 'Mocks', 'County mocks', 'Form 4 county mocks and marking schemes.'),
    ('ASSIGNMENT', 'Assignments', 'Holiday assignments', 'Holiday and term assignments for every class.'),
    ('PAST_PAPER', 'Past Papers', 'KNEC past papers', 'KCSE, KJSEA and KPSEA past papers and reports.'),
    ('GUIDE', 'Guides / Mwongozo', 'Setbook guides', 'English setbook guides and Kiswahili miongozo.'),
    ('BOOKLET', 'Revision Booklets', 'Revision booklets', 'Questions and answers booklets.'),
    ('CURRICULUM', 'Curriculum Designs', 'Curriculum designs', 'KICD curriculum designs and syllabuses.'),
    ('RECORD', 'Records of Work', 'Records of work', 'Records of work by grade and term.'),
    ('ASSESSMENT', 'Assessment Tools', 'SBA & assessment books', 'SBA tasks, rubrics, score sheets and report books.'),
    ('POWERPOINT', 'PowerPoint Notes', 'PowerPoint notes', 'Slide notes for teaching.'),
    ('OTHER', 'More', 'Other resources', 'Timetables, guidance and other useful documents.'),
]
TYPE_CHOICES = [(c, n) for c, n, _, _ in TYPES]
TYPE_INFO = {c: {'code': c, 'name': n, 'short': s, 'blurb': b} for c, n, s, b in TYPES}
def current_year():
    return timezone.localdate().year


TERMS = [(0, 'Terms 1, 2 & 3'), (1, 'Term 1'), (2, 'Term 2'), (3, 'Term 3')]


class TimeStamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Collection(TimeStamped):
    ACCESS = [('FREE', 'Free for everyone'), ('MEMBERS', 'Members only')]
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    rtype = models.CharField('Resource type', max_length=12, choices=TYPE_CHOICES, db_index=True)
    level = models.CharField(max_length=10, choices=LEVELS, db_index=True)
    year = models.PositiveSmallIntegerField(default=current_year, db_index=True)
    term = models.PositiveSmallIntegerField(choices=TERMS, default=0)
    subject = models.CharField(max_length=80, blank=True, help_text='Leave blank if the collection covers all subjects.')
    summary = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    access = models.CharField(max_length=8, choices=ACCESS, default='MEMBERS')
    school = models.ForeignKey('school.SchoolProfile', on_delete=models.CASCADE, null=True, blank=True, related_name='resource_collections',
                               help_text='Empty = shared platform library. Set = visible only to this school.')
    featured = models.BooleanField(default=False, help_text='Show under "Popular collections".')
    published = models.BooleanField(default=True)
    view_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-year', 'rtype', 'level', 'title']
        indexes = [models.Index(fields=['rtype', 'level', 'year'])]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title)[:200] or 'collection'
            slug, n = base, 2
            while Collection.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f'{base}-{n}', n + 1
            self.slug = slug
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('resource_collection', args=[self.slug])

    @property
    def type_info(self):
        return TYPE_INFO[self.rtype]

    @property
    def level_label(self):
        return LEVEL_LABEL.get(self.level, self.level)

    @property
    def is_new(self):
        return self.updated_at and self.updated_at > timezone.now() - timedelta(days=21)


class ResourceFile(TimeStamped):
    KIND = [('PAPER', 'Questions / paper'), ('SCHEME', 'Marking scheme / answers'), ('NOTES', 'Notes / document'), ('OTHER', 'Other')]
    collection = models.ForeignKey(Collection, on_delete=models.CASCADE, related_name='files')
    title = models.CharField(max_length=200)
    subject = models.CharField(max_length=80, blank=True)
    kind = models.CharField(max_length=8, choices=KIND, default='NOTES')
    file = models.FileField(upload_to='resources/%Y/%m/', blank=True)
    external_url = models.URLField('External link', blank=True, help_text='Use instead of uploading, e.g. a Google Drive download link.')
    size = models.PositiveIntegerField(default=0)
    order = models.PositiveSmallIntegerField(default=0)
    free_preview = models.BooleanField(default=False, help_text='Allow anyone to download this file even in a members-only collection.')
    download_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order', 'subject', 'title']

    def __str__(self):
        return self.title

    @property
    def extension(self):
        if self.file:
            return os.path.splitext(self.file.name)[1].lstrip('.').upper() or 'FILE'
        return 'LINK'


class MembershipPlan(TimeStamped):
    name = models.CharField(max_length=60)
    days = models.PositiveSmallIntegerField(help_text='Access period in days (1 = 24 hours).')
    price = models.DecimalField(max_digits=9, decimal_places=2)
    active = models.BooleanField(default=True)
    highlight = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['order', 'days']

    def __str__(self):
        return f'{self.name} – KSh {self.price:,.0f}'


class Membership(TimeStamped):
    SOURCE = [('MPESA', 'M-Pesa'), ('MANUAL', 'Recorded by admin'), ('TRIAL', 'Trial')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='resource_memberships')
    plan = models.ForeignKey(MembershipPlan, on_delete=models.PROTECT, null=True, blank=True)
    starts_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    amount = models.DecimalField(max_digits=9, decimal_places=2, default=Decimal('0'))
    phone = models.CharField(max_length=15, blank=True)
    mpesa_receipt = models.CharField(max_length=20, blank=True, db_index=True)
    source = models.CharField(max_length=8, choices=SOURCE, default='MPESA')
    notes = models.CharField(max_length=200, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-expires_at']

    @property
    def active(self):
        return self.starts_at <= timezone.now() < self.expires_at

    @classmethod
    def current_for(cls, user):
        if not user or not user.is_authenticated:
            return None
        now = timezone.now()
        return cls.objects.filter(user=user, starts_at__lte=now, expires_at__gt=now).order_by('-expires_at').first()

    @classmethod
    def grant(cls, user, plan, *, amount=None, phone='', receipt='', source='MPESA', recorded_by=None, notes=''):
        """Add a plan's days to the user's access, extending from the current expiry if still active (renewal)."""
        now = timezone.now()
        latest = cls.objects.filter(user=user, expires_at__gt=now).order_by('-expires_at').first()
        start = latest.expires_at if latest else now
        return cls.objects.create(user=user, plan=plan, starts_at=start, expires_at=start + timedelta(days=plan.days),
                                  amount=plan.price if amount is None else amount, phone=phone, mpesa_receipt=receipt,
                                  source=source, recorded_by=recorded_by, notes=notes)


class MembershipPayment(TimeStamped):
    STATUS = [('PENDING', 'Waiting for M-Pesa PIN'), ('SUCCESS', 'Paid'), ('FAILED', 'Cancelled / failed'), ('ERROR', 'Could not send')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='resource_payments')
    plan = models.ForeignKey(MembershipPlan, on_delete=models.PROTECT)
    phone = models.CharField(max_length=15)
    amount = models.DecimalField(max_digits=9, decimal_places=2)
    merchant_request_id = models.CharField(max_length=60, blank=True)
    checkout_request_id = models.CharField(max_length=60, blank=True, db_index=True)
    status = models.CharField(max_length=8, choices=STATUS, default='PENDING')
    result_code = models.CharField(max_length=10, blank=True)
    result_desc = models.CharField(max_length=255, blank=True)
    mpesa_receipt = models.CharField(max_length=20, blank=True, db_index=True)
    membership = models.ForeignKey(Membership, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


class SchoolLicence(TimeStamped):
    """Gives every user of a school (staff, learners, parents) member access to the platform library."""
    school = models.ForeignKey('school.SchoolProfile', on_delete=models.CASCADE, related_name='resource_licences')
    starts_on = models.DateField(default=timezone.localdate)
    expires_on = models.DateField()
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0'))
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['-expires_on']

    @property
    def active(self):
        return self.starts_on <= timezone.localdate() <= self.expires_on


class LibrarySettings(TimeStamped):
    """Platform-wide settings: branding, support contacts and the platform's own M-Pesa till / paybill."""
    ENV = [('sandbox', 'Sandbox (testing)'), ('production', 'Production (live)')]
    TYPE = [('PAYBILL', 'Paybill'), ('TILL', 'Buy Goods (Till)')]
    library_name = models.CharField(max_length=80, default='ElimuSuite Repository')
    tagline = models.CharField(max_length=120, default='CBC · CBE · 8-4-4 learning resources')
    whatsapp = models.CharField('WhatsApp number', max_length=20, blank=True, help_text='e.g. 0722 000 000')
    support_email = models.EmailField(blank=True)
    environment = models.CharField(max_length=12, choices=ENV, default='sandbox')
    shortcode = models.CharField(max_length=12, blank=True)
    shortcode_type = models.CharField(max_length=8, choices=TYPE, default='PAYBILL')
    store_number = models.CharField(max_length=12, blank=True)
    consumer_key_enc = models.TextField(blank=True)
    consumer_secret_enc = models.TextField(blank=True)
    passkey_enc = models.TextField(blank=True)
    callback_token = models.CharField(max_length=48, default=secrets.token_urlsafe, editable=False)
    mpesa_active = models.BooleanField(default=False)
    free_membership = models.BooleanField('Resources are free for registered members', default=True,
                                          help_text='Anyone who creates a free account can download every collection. Untick to charge membership plans again.')
    free_for_school_staff = models.BooleanField('Free for teachers registered by their school', default=True,
                                                help_text='Teachers and staff registered by a school (principal, deputy, DOS, exam officer or administrator) get member access free.')

    def set_secret(self, field, value):
        if value:
            setattr(self, f'{field}_enc', encrypt(value))

    def get_secret(self, field):
        return decrypt(getattr(self, f'{field}_enc'))

    @classmethod
    def load(cls):
        obj = cls.objects.order_by('pk').first()
        return obj or cls.objects.create()

    @property
    def whatsapp_link(self):
        digits = ''.join(c for c in self.whatsapp if c.isdigit())
        if digits.startswith('0'):
            digits = '254' + digits[1:]
        return f'https://wa.me/{digits}' if digits else ''


class DownloadLog(models.Model):
    file = models.ForeignKey(ResourceFile, on_delete=models.CASCADE, related_name='downloads')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    ip = models.GenericIPAddressField(null=True, blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)
