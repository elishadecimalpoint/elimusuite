"""Forms for staff, library, academics, timetable and communication workflows."""
from django import forms
from decimal import Decimal
from .tenant import get_current_school
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone
from .models import (
    StaffMember, Book, BookCopy, Loan, LibraryReservation, Lesson,
    Examination, Announcement, AcademicYear, Term, ClassLevel, Subject, GradeBand,
    Student, Stream, SchoolProfile, SubjectPaper, PaperMark,
)


class BootstrapModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple, forms.RadioSelect)):
                field.widget.attrs.setdefault('class', 'form-check-input')
            elif isinstance(field.widget, forms.SelectMultiple):
                field.widget.attrs.setdefault('class', 'form-select')
            elif isinstance(field.widget, forms.Select):
                field.widget.attrs.setdefault('class', 'form-select')
            else:
                field.widget.attrs.setdefault('class', 'form-control')


class StaffMemberForm(BootstrapModelForm):
    class Meta:
        model = StaffMember
        fields = ['full_name', 'staff_number', 'role', 'department', 'phone', 'email', 'date_joined', 'active', 'user']
        widgets = {'date_joined': forms.DateInput(attrs={'type': 'date'})}


class BookForm(BootstrapModelForm):
    class Meta:
        model = Book
        fields = ['title', 'isbn', 'author', 'publisher', 'category', 'shelf_location', 'description']
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}


class BookCopyForm(BootstrapModelForm):
    class Meta:
        model = BookCopy
        fields = ['book', 'accession_number', 'status', 'purchase_date', 'purchase_price']
        widgets = {'purchase_date': forms.DateInput(attrs={'type': 'date'})}

    def clean_status(self):
        status = self.cleaned_data.get('status')
        if self.instance.pk and Loan.objects.filter(copy=self.instance, returned_at__isnull=True).exists() and status != 'BORROWED':
            raise ValidationError('This copy has an open loan. Process the return before changing its status.')
        if self.instance.pk and self.instance.status == 'BORROWED' and status == 'AVAILABLE' and Loan.objects.filter(copy=self.instance, returned_at__isnull=True).exists():
            raise ValidationError('Use the loan return action to release a borrowed copy.')
        return status


class LoanIssueForm(BootstrapModelForm):
    class Meta:
        model = Loan
        fields = ['copy', 'student', 'staff', 'issued_at', 'due_date', 'notes']
        labels = {'student': 'Learner', 'staff': 'Or a staff member'}
        widgets = {
            'issued_at': forms.DateInput(attrs={'type': 'date'}),
            'due_date': forms.DateInput(attrs={'type': 'date'}),
            'notes': forms.Textarea(attrs={'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['copy'].queryset = BookCopy.objects.filter(status='AVAILABLE').select_related('book').order_by('book__title', 'accession_number')
        self.fields['student'].queryset = Student.objects.filter(status='ACTIVE').order_by('last_name', 'first_name')
        from .models import StaffMember
        self.fields['staff'].queryset = StaffMember.objects.filter(active=True).order_by('full_name')
        self.fields['student'].required = False
        self.fields['staff'].required = False

    def clean(self):
        cleaned = super().clean()
        if bool(cleaned.get('student')) == bool(cleaned.get('staff')):
            self.add_error('student', 'Choose either a learner or a staff member as the borrower.')
        copy = cleaned.get('copy')
        issued = cleaned.get('issued_at')
        due = cleaned.get('due_date')
        if issued and due and due < issued:
            self.add_error('due_date', 'The due date cannot be before the issue date.')
        if copy and copy.status != 'AVAILABLE':
            self.add_error('copy', 'This copy is not available to issue.')
        if copy and Loan.objects.filter(copy=copy, returned_at__isnull=True).exists():
            self.add_error('copy', 'This copy already has an open loan.')
        return cleaned


class LibraryReservationForm(BootstrapModelForm):
    class Meta:
        model = LibraryReservation
        fields = ['book', 'student', 'expires_on']
        widgets = {'expires_on': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['student'].queryset = Student.objects.filter(status='ACTIVE').order_by('last_name', 'first_name')
        self.fields['book'].queryset = Book.objects.order_by('title')

    def clean(self):
        cleaned = super().clean()
        book, student = cleaned.get('book'), cleaned.get('student')
        expires_on = cleaned.get('expires_on')
        if expires_on and expires_on < timezone.localdate():
            self.add_error('expires_on', 'Reservation expiry must be today or a future date.')
        if book and student and LibraryReservation.objects.filter(book=book, student=student, status='ACTIVE').exclude(pk=self.instance.pk).exists():
            raise ValidationError('This student already has an active reservation for this book.')
        return cleaned


class LessonForm(BootstrapModelForm):
    class Meta:
        model = Lesson
        fields = ['class_level', 'stream', 'subject', 'teacher', 'day', 'start_time', 'end_time', 'room']
        widgets = {'start_time': forms.TimeInput(attrs={'type': 'time'}), 'end_time': forms.TimeInput(attrs={'type': 'time'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['class_level'].queryset = ClassLevel.objects.order_by('name')
        self.fields['stream'].queryset = Stream.objects.select_related('class_level').order_by('class_level__name', 'name')
        self.fields['subject'].queryset = Subject.objects.order_by('name')
        self.fields['teacher'].queryset = StaffMember.objects.filter(active=True).order_by('full_name')
        level_id = (self.data.get('class_level') if self.is_bound else getattr(self.instance, 'class_level_id', None))
        if level_id:
            try:
                level = ClassLevel.objects.get(pk=level_id)
                self.fields['stream'].queryset = Stream.objects.filter(class_level=level).order_by('name')
                self.fields['subject'].queryset = Subject.objects.filter(Q(class_level__isnull=True) | Q(class_level=level)).distinct().order_by('name')
            except (ClassLevel.DoesNotExist, ValueError, TypeError):
                self.fields['stream'].queryset = Stream.objects.none()
        else:
            self.fields['stream'].queryset = Stream.objects.none()

    def clean(self):
        cleaned = super().clean()
        level, stream = cleaned.get('class_level'), cleaned.get('stream')
        day, start, end = cleaned.get('day'), cleaned.get('start_time'), cleaned.get('end_time')
        teacher, room = cleaned.get('teacher'), (cleaned.get('room') or '').strip()
        if level and stream and stream.class_level_id != level.pk:
            self.add_error('stream', 'Select a stream that belongs to this class / grade.')
        if start and end and end <= start:
            self.add_error('end_time', 'Lesson end time must be later than start time.')
        if day is not None and start and end and end > start:
            overlap = Lesson.objects.filter(day=day, start_time__lt=end, end_time__gt=start)
            if self.instance.pk:
                overlap = overlap.exclude(pk=self.instance.pk)
            if teacher and overlap.filter(teacher=teacher).exists():
                self.add_error('teacher', 'This teacher already has a lesson during that time.')
            if room and overlap.filter(room__iexact=room).exists():
                self.add_error('room', 'This room is already booked during that time.')
            if level:
                class_conflicts = overlap.filter(class_level=level)
                if stream:
                    class_conflicts = class_conflicts.filter(Q(stream=stream) | Q(stream__isnull=True))
                # With no stream selected this is a whole-class lesson, so it
                # conflicts with both whole-class and stream-specific lessons.
                if class_conflicts.exists():
                    self.add_error('class_level', 'This class/stream already has a lesson during that time.')
        return cleaned


class ExaminationForm(BootstrapModelForm):
    class Meta:
        model = Examination
        fields = [
            'name', 'series', 'assessment_type', 'academic_year', 'term', 'class_level',
            'date', 'component_mode', 'maximum_marks', 'project_maximum', 'written_weight', 'project_weight', 'scoring_mode',
        ]
        labels = {
            'name': 'Assessment name',
            'assessment_type': 'CBE assessment type',
            'maximum_marks': 'Written exam marked out of',
            'scoring_mode': 'Scoring method',
        }
        help_texts = {
            'assessment_type': 'Use formative, school-based, summative, practical, project, portfolio, observation or oral assessment as appropriate.',
            'maximum_marks': 'Used for one-score-per-subject assessments and for the calculated aggregate when paper scoring is enabled.',
            'scoring_mode': 'Choose one overall mark for a single-score assessment. Choose paper-by-paper scoring when one or more subjects use configured papers and ratios. Subjects without configured papers remain single-score subjects.',
        }
        widgets = {'date': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['academic_year'].queryset = AcademicYear.objects.order_by('-start_date')
        self.fields['term'].queryset = Term.objects.select_related('academic_year').order_by('-academic_year__start_date', 'start_date')
        self.fields['class_level'].queryset = ClassLevel.objects.order_by('name')

    def clean(self):
        cleaned = super().clean()
        year, term = cleaned.get('academic_year'), cleaned.get('term')
        if year and term and term.academic_year_id != year.pk:
            self.add_error('term', 'The selected term belongs to a different academic year.')

        class_level = cleaned.get('class_level')
        if class_level:
            normalized_level = ' '.join(class_level.name.strip().lower().split())
            required_levels = {'grade 10', 'grade 11', 'grade 12'}
            if normalized_level in required_levels:
                assigned_subject_count = Subject.objects.filter(
                    school=class_level.school, class_level=class_level
                ).distinct().count()
                if assigned_subject_count < 7:
                    self.add_error(
                        'class_level',
                        f'{class_level.name} requires at least 7 subjects before an examination can be created. '
                        f'Only {assigned_subject_count} subject(s) are currently assigned. Add the missing subjects in Academic Setup.'
                    )

        new_mode = cleaned.get('scoring_mode')
        if self.instance.pk and new_mode and new_mode != self.instance.scoring_mode:
            # Switching score models after entry would make existing marks ambiguous.
            if self.instance.marks.exists() or self.instance.paper_marks.exists():
                self.add_error(
                    'scoring_mode',
                    'The scoring method cannot be changed after marks have been entered. Create a new assessment or preserve its existing scoring method.',
                )
        return cleaned


class GradeBandForm(BootstrapModelForm):
    class Meta:
        model = GradeBand
        fields = ['name', 'minimum', 'maximum', 'points', 'interpretation']

    def clean(self):
        cleaned = super().clean()
        minimum, maximum = cleaned.get('minimum'), cleaned.get('maximum')
        if minimum is not None and maximum is not None and minimum > maximum:
            self.add_error('maximum', 'Maximum score must be greater than or equal to the minimum score.')
        return cleaned


class AnnouncementForm(BootstrapModelForm):
    class Meta:
        model = Announcement
        fields = ['title', 'message', 'audience', 'publish_from', 'publish_until']
        widgets = {
            'message': forms.Textarea(attrs={'rows': 5}),
            'publish_from': forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local'}),
            'publish_until': forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local'}),
        }

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('publish_from'), cleaned.get('publish_until')
        if start and end and end < start:
            self.add_error('publish_until', 'The end of the announcement must be after its start.')
        return cleaned


class AcademicYearForm(BootstrapModelForm):
    class Meta:
        model = AcademicYear
        fields = ['name', 'start_date', 'end_date', 'is_current']
        widgets = {'start_date': forms.DateInput(attrs={'type': 'date'}), 'end_date': forms.DateInput(attrs={'type': 'date'})}

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start_date'), cleaned.get('end_date')
        if start and end and end < start:
            self.add_error('end_date', 'The end date must be on or after the start date.')
        return cleaned


class TermForm(BootstrapModelForm):
    class Meta:
        model = Term
        fields = ['academic_year', 'name', 'start_date', 'end_date', 'half_term_start', 'half_term_end', 'is_current']
        widgets = {f: forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d') for f in ('start_date', 'end_date', 'half_term_start', 'half_term_end')}
        labels = {'half_term_start': 'Half-term starts (optional)', 'half_term_end': 'Half-term ends (optional)'}
        help_texts = {'half_term_end': 'Half-term days, first and last included, are not charged for transport. Leave both blank if there is none.'}

    def __init__(self, *args, initial_year=None, **kwargs):
        super().__init__(*args, **kwargs)
        years = AcademicYear.objects.order_by('-is_current', '-start_date')
        field = self.fields['academic_year']
        field.queryset = years
        field.label = 'Academic year'
        field.empty_label = None if years.exists() else '--- add an academic year first ---'
        field.label_from_instance = lambda y: f'{y.name}  ({y.start_date:%d %b %Y} to {y.end_date:%d %b %Y})'
        field.help_text = 'Choose the year this term belongs to. A year that is not in the list must be added first.'
        self.fields['name'].help_text = 'For example Term 1, Term 2 or Term 3.'
        if not self.instance.pk and not self.is_bound:
            year = initial_year or years.filter(is_current=True).first() or years.first()
            if year:
                self.initial['academic_year'] = year.pk
                used = set(Term.objects.filter(academic_year=year).values_list('name', flat=True))
                nxt = next((f'Term {n}' for n in (1, 2, 3) if f'Term {n}' not in used), '')
                self.initial.setdefault('name', nxt)

    def clean(self):
        cleaned = super().clean()
        start, end, year = cleaned.get('start_date'), cleaned.get('end_date'), cleaned.get('academic_year')
        if start and end and end < start:
            self.add_error('end_date', 'The end date must be on or after the start date.')
        if year and start and end and (start < year.start_date or end > year.end_date):
            self.add_error('start_date', 'Term dates must fall within the selected academic year.')
        h1, h2 = cleaned.get('half_term_start'), cleaned.get('half_term_end')
        if bool(h1) != bool(h2):
            self.add_error('half_term_end' if h1 else 'half_term_start', 'Enter both half-term dates, or leave both blank.')
        elif h1 and h2 < h1:
            self.add_error('half_term_end', 'Half-term cannot end before it starts.')
        elif h1 and start and end and (h1 < start or h2 > end):
            self.add_error('half_term_start', 'Half-term must fall within the term.')
        return cleaned


class ClassLevelForm(BootstrapModelForm):
    name = forms.ChoiceField(label='Class / grade', choices=())

    class Meta:
        model = ClassLevel
        fields = ['name']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        profile = get_current_school()
        from .cbc import allowed_grades as _allowed
        grades = _allowed(profile)
        # Keep a pre-existing legacy value editable, but don't offer it for new records.
        if self.instance.pk and self.instance.name not in grades:
            grades.append(self.instance.name)
        self.fields['name'].choices = [('', 'Select class / grade')] + [(grade, grade) for grade in grades]

    def save(self, commit=True):
        obj = super().save(commit=False)
        from .cbc import level_type_for
        obj.level_type = level_type_for((obj.name or '').strip()) if level_type_for((obj.name or '').strip()) != 'OTHER' else obj.level_type
        if commit:
            obj.save()
            self.save_m2m()
        return obj


class SubjectForm(BootstrapModelForm):
    class Meta:
        model = Subject
        fields = ['name', 'code', 'class_level', 'is_compulsory', 'department']
        widgets = {'class_level': forms.SelectMultiple(attrs={'size': 8})}


class SubjectPaperForm(BootstrapModelForm):
    class Meta:
        model = SubjectPaper
        fields = ['subject', 'name', 'maximum_marks', 'ratio']
        labels = {
            'subject': 'Subject',
            'name': 'Paper name',
            'maximum_marks': 'Paper Out Of',
            'ratio': 'Weighting ratio (optional; defaults to 1)',
        }
        widgets = {
            'name': forms.TextInput(attrs={'placeholder': 'e.g. Paper 1, Paper 2, Kar 1'}),
            'maximum_marks': forms.NumberInput(attrs={'min': 1, 'step': 1}),
            'ratio': forms.NumberInput(attrs={'min': '0.01', 'step': '0.01', 'placeholder': '1.00'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['subject'].queryset = Subject.objects.order_by('name')
        self.fields['ratio'].required = False
        self.fields['ratio'].help_text = 'For one paper, leave blank or use 1. For multiple papers, set relative weights such as 3, 4 and 4.'

    def clean_name(self):
        name = (self.cleaned_data.get('name') or '').strip()
        subject = self.cleaned_data.get('subject')
        if subject and SubjectPaper.objects.filter(
            subject=subject, name__iexact=name
        ).exclude(pk=self.instance.pk).exists():
            raise ValidationError('This paper name already exists for this subject.')
        return name

    def clean_ratio(self):
        ratio = self.cleaned_data.get('ratio')
        if ratio in (None, ''):
            return Decimal('1.00')
        if ratio <= 0:
            raise ValidationError('Ratio must be greater than zero.')
        return ratio

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk and PaperMark.objects.filter(subject_paper=self.instance).exists():
            if cleaned.get('maximum_marks') != self.instance.maximum_marks:
                self.add_error('maximum_marks', 'Maximum marks cannot be changed after marks have been recorded.')
            if cleaned.get('ratio') != self.instance.ratio:
                self.add_error('ratio', 'The ratio cannot be changed after marks have been recorded; preserve the historic calculation.')
        return cleaned
