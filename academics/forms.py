import os

from django import forms

ALLOWED_UPLOADS = {'.pdf', '.doc', '.docx', '.ppt', '.pptx', '.xls', '.xlsx', '.txt', '.jpg', '.jpeg', '.png', '.odt'}


def validate_upload(f):
    if not f:
        return f
    if os.path.splitext(f.name)[1].lower() not in ALLOWED_UPLOADS:
        raise forms.ValidationError('Allowed files: PDF, Word, PowerPoint, Excel, text and images.')
    if getattr(f, 'size', 0) > 10 * 1024 * 1024:
        raise forms.ValidationError('Files must be 10 MB or smaller.')
    return f

from school.models import ClassLevel, Stream, Subject, Term, Examination, StaffMember
from .models import (
    OnlineExam, Question, ClassTeacher, Strand, SubStrand, LearningOutcome, LessonPlan, ClassWork,
)


class StyledModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            w = field.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault('class', 'form-check-input')
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs.setdefault('class', 'form-select')
            else:
                w.attrs.setdefault('class', 'form-control')
            if isinstance(w, forms.Textarea):
                w.attrs.setdefault('rows', 3)
        # Restrict FK choices to the active school (managers are tenant-scoped).
        for name, field in self.fields.items():
            if hasattr(field, 'queryset') and field.queryset is not None:
                field.queryset = field.queryset.model.objects.all()
                if name == 'stream':
                    field.queryset = field.queryset.select_related('class_level')


class OnlineExamForm(StyledModelForm):
    class Meta:
        model = OnlineExam
        fields = ['title', 'class_level', 'stream', 'subject', 'term', 'time_allowed', 'is_practice',
                  'shuffle_questions', 'show_answers_after', 'learning_outcome', 'instructions',
                  'opens_at', 'closes_at', 'linked_examination']
        widgets = {
            'opens_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'closes_at': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'instructions': forms.Textarea(attrs={'rows': 2}),
            'time_allowed': forms.NumberInput(attrs={'style': 'max-width:70px;text-align:center', 'min': 1}),
        }

    def clean(self):
        data = super().clean()
        level, stream, linked = data.get('class_level'), data.get('stream'), data.get('linked_examination')
        if stream and level and stream.class_level_id != level.pk:
            self.add_error('stream', 'This stream belongs to a different class.')
        if linked and level and linked.class_level_id != level.pk:
            self.add_error('linked_examination', 'The linked assessment must be for the same class.')
        if data.get('opens_at') and data.get('closes_at') and data['closes_at'] <= data['opens_at']:
            self.add_error('closes_at', 'Closing time must be after opening time.')
        if linked and data.get('is_practice'):
            self.add_error('linked_examination', 'Practice exams cannot feed official marks.')
        return data


class QuestionForm(StyledModelForm):
    options_text = forms.CharField(
        label='Answer options (one per line)', required=False, widget=forms.Textarea(attrs={'rows': 4}))
    correct_text = forms.CharField(
        label='Correct answer', required=False,
        help_text='Choice questions: option number(s), e.g. 2 or 1,3. Short answer: accepted answers separated by |. '
                  'Numeric: value or value±tolerance, e.g. 3.5±0.1. Leave empty to mark it yourself.')

    class Meta:
        model = Question
        fields = ['kind', 'text', 'marks', 'explanation']
        widgets = {'text': forms.Textarea(attrs={'rows': 2}), 'explanation': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        q = self.instance
        if q and q.pk:
            self.fields['options_text'].initial = '\n'.join(str(o) for o in q.options)
            self.fields['correct_text'].initial = format_correct(q)

    def clean(self):
        data = super().clean()
        kind = data.get('kind')
        opts = [o.strip() for o in (data.get('options_text') or '').splitlines() if o.strip()]
        if kind == 'TRUE_FALSE':
            opts = ['True', 'False']
        raw = (data.get('correct_text') or '').strip()
        correct = []
        try:
            if raw and kind in ('SINGLE', 'MULTI'):
                correct = [int(x) - 1 for x in raw.replace(' ', '').split(',') if x]
            elif raw and kind == 'TRUE_FALSE':
                low = raw.lower()
                correct = [0] if low in ('1', 'true', 't', 'yes') else [1] if low in ('2', 'false', 'f', 'no') else None
                if correct is None:
                    raise ValueError
            elif raw and kind == 'SHORT':
                correct = [x.strip() for x in raw.split('|') if x.strip()]
            elif raw and kind == 'NUMBER':
                parts = raw.replace('+/-', '±').split('±')
                correct = [float(parts[0])] + ([float(parts[1])] if len(parts) > 1 else [])
        except ValueError:
            self.add_error('correct_text', 'Could not read the correct answer in this format.')
        self.instance.options = opts if kind in ('SINGLE', 'MULTI', 'TRUE_FALSE') else []
        self.instance.correct = [] if kind == 'ESSAY' else correct
        return data


def format_correct(q):
    if not q.correct:
        return ''
    if q.kind in ('SINGLE', 'MULTI'):
        return ','.join(str(int(i) + 1) for i in q.correct)
    if q.kind == 'TRUE_FALSE':
        return 'True' if q.correct[0] == 0 else 'False'
    if q.kind == 'SHORT':
        return ' | '.join(q.correct)
    if q.kind == 'NUMBER':
        return f'{q.correct[0]}' + (f'±{q.correct[1]}' if len(q.correct) > 1 else '')
    return ''


class ClassTeacherForm(StyledModelForm):
    class Meta:
        model = ClassTeacher
        fields = ['stream', 'teacher']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['teacher'].queryset = StaffMember.objects.filter(active=True).order_by('full_name')


class StrandForm(StyledModelForm):
    class Meta:
        model = Strand
        fields = ['subject', 'class_level', 'name', 'order']


class SubStrandForm(StyledModelForm):
    class Meta:
        model = SubStrand
        fields = ['strand', 'name', 'suggested_lessons', 'order']


class OutcomeForm(StyledModelForm):
    class Meta:
        model = LearningOutcome
        fields = ['sub_strand', 'code', 'description']


class LessonPlanForm(StyledModelForm):
    class Meta:
        model = LessonPlan
        fields = ['subject', 'class_level', 'stream', 'lesson_date', 'duration_minutes', 'sub_strand', 'title',
                  'learning_outcomes', 'key_inquiry_question', 'resources', 'introduction', 'development',
                  'conclusion', 'assessment', 'reflection']
        widgets = {'lesson_date': forms.DateInput(attrs={'type': 'date'})}

    def clean(self):
        data = super().clean()
        if data.get('stream') and data.get('class_level') and data['stream'].class_level_id != data['class_level'].pk:
            self.add_error('stream', 'This stream belongs to a different class.')
        return data


class ClassWorkForm(StyledModelForm):
    class Meta:
        model = ClassWork
        fields = ['title', 'kind', 'subject', 'class_level', 'stream', 'instructions', 'attachment', 'due_date',
                  'max_marks', 'accepts_submissions']
        widgets = {'due_date': forms.DateInput(attrs={'type': 'date'}), 'instructions': forms.Textarea(attrs={'rows': 4})}

    def clean_attachment(self):
        return validate_upload(self.cleaned_data.get('attachment'))

    def clean(self):
        data = super().clean()
        if data.get('stream') and data.get('class_level') and data['stream'].class_level_id != data['class_level'].pk:
            self.add_error('stream', 'This stream belongs to a different class.')
        return data
