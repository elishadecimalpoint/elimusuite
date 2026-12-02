"""Messages to parents: information, exam results and fee balances, for one learner, a stream, a class/grade or the whole school."""
from django.conf import settings
from django.db import models

from school.models import TenantModel, Student, Stream, ClassLevel, Guardian, Examination, StaffMember, SMSMessage


class ParentNotice(TenantModel):
    SCOPE = [('STUDENT', 'One learner'), ('STREAM', 'A stream / class'), ('CLASS', 'A whole grade (all streams)'), ('CLUB', 'A club / society'),
             ('HOSTEL', 'A hostel (boarders)'), ('SCHOOL', 'Whole school')]
    title = models.CharField(max_length=140)
    include_info = models.BooleanField('Information', default=True)
    info_text = models.TextField(blank=True)
    event_date = models.DateTimeField(null=True, blank=True, help_text='For meetings, e.g. Academic day.')
    venue = models.CharField(max_length=120, blank=True)
    include_results = models.BooleanField('Exam results', default=False)
    exam = models.ForeignKey(Examination, on_delete=models.SET_NULL, null=True, blank=True)
    include_fees = models.BooleanField('Fee balance', default=False)
    fees_note = models.CharField(max_length=200, blank=True)
    scope = models.CharField(max_length=8, choices=SCOPE, default='STREAM')
    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    stream = models.ForeignKey(Stream, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    class_level = models.ForeignKey(ClassLevel, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    club = models.ForeignKey('welfare.Club', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    hostel = models.ForeignKey('boarding.Hostel', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    by_sms = models.BooleanField('SMS', default=True)
    by_portal = models.BooleanField('Parent portal', default=True)
    by_email = models.BooleanField('Email', default=False)
    tag_staff = models.BooleanField('Tag class teachers and school admins', default=True)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    recipients_count = models.PositiveIntegerField(default=0)
    sms_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    @property
    def kinds(self):
        return [label for flag, label in ((self.include_info, 'Information'), (self.include_results, 'Results'), (self.include_fees, 'Fee balance')) if flag]

    @property
    def audience(self):
        return {'STUDENT': str(self.student.full_name if self.student else ''), 'STREAM': str(self.stream or ''),
                'CLASS': str(self.class_level or ''), 'SCHOOL': 'Whole school'}[self.scope]


class NoticeRecipient(TenantModel):
    notice = models.ForeignKey(ParentNotice, on_delete=models.CASCADE, related_name='recipients')
    guardian = models.ForeignKey(Guardian, on_delete=models.SET_NULL, null=True, related_name='notices')
    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True, related_name='notices')
    phone = models.CharField(max_length=30, blank=True)
    body = models.TextField()
    sms = models.ForeignKey(SMSMessage, on_delete=models.SET_NULL, null=True, blank=True)
    emailed = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['student__last_name']


class NoticeTag(TenantModel):
    """Staff automatically tagged on an information message (class teachers of the classes concerned and school admins)."""
    notice = models.ForeignKey(ParentNotice, on_delete=models.CASCADE, related_name='tags')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name='notice_tags')
    staff = models.ForeignKey(StaffMember, on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=160)
    reason = models.CharField(max_length=160)
    sms = models.ForeignKey(SMSMessage, on_delete=models.SET_NULL, null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['reason', 'name']


class FeeReminderSettings(TenantModel):
    """Automatic fee-balance reminders. By default they go out on the last day of every month to parents of learners with a balance."""
    SCHEDULE = [('LAST_DAY', 'Last day of every month'), ('DAY', 'A fixed day of every month')]
    DEFAULT_TEMPLATE = ('{school}: Dear {parent}, {learner} ({adm}) has a fee balance of KES {balance}. {paybill_line}'
                        'Kindly clear it. Ignore if already paid. Thank you.')
    enabled = models.BooleanField('Send fee reminders automatically', default=True)
    schedule = models.CharField(max_length=8, choices=SCHEDULE, default='LAST_DAY')
    day_of_month = models.PositiveSmallIntegerField(default=28, help_text='Used when the schedule is a fixed day (1–28).')
    minimum_balance = models.DecimalField('Only when the balance is at least (KES)', max_digits=10, decimal_places=2, default=1)
    template = models.TextField('Message', default=DEFAULT_TEMPLATE,
                                help_text='Placeholders: {school} {parent} {learner} {adm} {class} {balance} {paybill} {paybill_line}')
    also_portal = models.BooleanField('Also show in the parent portal notices', default=True)

    @classmethod
    def for_school(cls, school_id=None):
        from school.tenant import get_current_school_id
        sid = school_id or get_current_school_id()
        obj = cls.all_objects.filter(school_id=sid).first()
        return obj or cls.all_objects.create(school_id=sid)

    def due_on(self, day):
        import calendar
        last = calendar.monthrange(day.year, day.month)[1]
        target = last if self.schedule == 'LAST_DAY' else min(max(self.day_of_month, 1), 28)
        return day.day == target


class FeeReminderRun(TenantModel):
    TRIGGER = [('AUTO', 'Automatic'), ('MANUAL', 'Sent now by staff')]
    period = models.CharField(max_length=7, db_index=True, help_text='YYYY-MM for automatic runs.')
    trigger = models.CharField(max_length=6, choices=TRIGGER, default='AUTO')
    learners = models.PositiveIntegerField(default=0)
    sms_sent = models.PositiveIntegerField(default=0)
    total_balance = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    notice = models.ForeignKey(ParentNotice, on_delete=models.SET_NULL, null=True, blank=True)
    run_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['-created_at']
