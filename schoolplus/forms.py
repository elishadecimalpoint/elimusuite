from django import forms

from school.models import AcademicYear, ClassLevel, Stream, Subject
from school.simple_page import DateInput, DateTimeInput
from .models import (Homework, AutomationRule, LearnerComment, LearnerDocument, LearnerExtra, LeavingRecord, LearningMaterial, LiveClass, SchoolSite, SitePost, Visitor)


class LearnerExtraForm(forms.ModelForm):
    class Meta:
        model = LearnerExtra
        fields = ['upi_number', 'birth_certificate_no', 'nationality', 'religion', 'blood_group', 'residence', 'house', 'previous_school', 'special_needs']


class DocumentForm(forms.ModelForm):
    class Meta:
        model = LearnerDocument
        fields = ['category', 'title', 'file']

    def clean_file(self):
        f = self.cleaned_data['file']
        if f.size > 8 * 1024 * 1024:
            raise forms.ValidationError('The file is larger than 8 MB.')
        if not f.name.lower().endswith(('.pdf', '.jpg', '.jpeg', '.png', '.doc', '.docx', '.xls', '.xlsx', '.txt')):
            raise forms.ValidationError('Upload a PDF, picture, Word or Excel file.')
        return f


class CommentForm(forms.ModelForm):
    class Meta:
        model = LearnerComment
        fields = ['body']
        labels = {'body': 'Add a comment'}
        widgets = {'body': forms.Textarea(attrs={'placeholder': 'Write a note. Type @username to notify a colleague.'})}


class LeavingForm(forms.ModelForm):
    class Meta:
        model = LeavingRecord
        fields = ['reason', 'leaving_date', 'destination', 'conduct', 'remarks', 'fees_cleared', 'library_cleared', 'property_returned', 'boarding_cleared']
        widgets = {'leaving_date': DateInput()}


class VisitorForm(forms.ModelForm):
    class Meta:
        model = Visitor
        fields = ['name', 'id_number', 'phone', 'organisation', 'purpose', 'person_visited', 'vehicle', 'badge_number']


class SiteForm(forms.ModelForm):
    class Meta:
        model = SchoolSite
        fields = ['published', 'headline', 'about', 'mission', 'programmes', 'facilities', 'contact_note', 'hero_image', 'show_apply_button', 'show_news']


class PostForm(forms.ModelForm):
    class Meta:
        model = SitePost
        fields = ['title', 'body', 'date', 'published']
        widgets = {'date': DateInput()}


class RuleForm(forms.ModelForm):
    class Meta:
        model = AutomationRule
        fields = ['name', 'trigger', 'threshold', 'message', 'repeat_after_days']


class LiveClassForm(forms.ModelForm):
    class Meta:
        model = LiveClass
        fields = ['title', 'class_level', 'stream', 'subject', 'starts_at', 'duration_minutes', 'provider', 'join_url', 'notes']
        widgets = {'starts_at': DateTimeInput()}

    def clean(self):
        d = super().clean()
        if d.get('provider') not in (None, 'JITSI') and not d.get('join_url'):
            self.add_error('join_url', 'Paste the meeting link for this service, or choose Jitsi to have one created for you.')
        return d


class MaterialForm(forms.ModelForm):
    class Meta:
        model = LearningMaterial
        fields = ['title', 'kind', 'class_level', 'subject', 'url', 'file', 'notes']

    def clean(self):
        d = super().clean()
        kind = d.get('kind')
        if kind in ('VIDEO', 'LINK') and not d.get('url'):
            self.add_error('url', 'Paste the link.')
        if kind == 'DOCUMENT' and not d.get('file') and not self.instance.file:
            self.add_error('file', 'Choose the file to upload.')
        if kind == 'NOTES' and not d.get('notes'):
            self.add_error('notes', 'Type the notes.')
        f = d.get('file')
        if f and f.size > 15 * 1024 * 1024:
            self.add_error('file', 'The file is larger than 15 MB.')
        return d


class HomeworkForm(forms.ModelForm):
    class Meta:
        model = Homework
        fields = ['title', 'instructions', 'class_level', 'stream', 'subject', 'due_at', 'max_score', 'allow_text', 'allow_file', 'attachment', 'published']
        widgets = {'due_at': DateTimeInput()}

    def clean_attachment(self):
        f = self.cleaned_data.get('attachment')
        if f and getattr(f, 'size', 0) > 10 * 1024 * 1024:
            raise forms.ValidationError('The file is larger than 10 MB.')
        return f

    def clean(self):
        d = super().clean()
        if d.get('stream') and d.get('class_level') and d['stream'].class_level_id != d['class_level'].pk:
            self.add_error('stream', 'That stream does not belong to the chosen class.')
        if not d.get('allow_text') and not d.get('allow_file'):
            self.add_error('allow_text', 'Allow at least one way to hand in: typing or uploading.')
        return d


class SubmissionForm(forms.Form):
    text = forms.CharField(label='Your answer', required=False, widget=forms.Textarea(attrs={'rows': 6}), max_length=8000)
    file = forms.FileField(label='Upload a file or photo of the work', required=False)

    def __init__(self, *a, homework=None, **kw):
        super().__init__(*a, **kw)
        self.homework = homework
        if homework and not homework.allow_text:
            del self.fields['text']
        if homework and not homework.allow_file:
            del self.fields['file']

    def clean_file(self):
        f = self.cleaned_data.get('file')
        if f:
            if f.size > 8 * 1024 * 1024:
                raise forms.ValidationError('The file is larger than 8 MB.')
            if not f.name.lower().endswith(('.pdf', '.jpg', '.jpeg', '.png', '.doc', '.docx', '.txt', '.xls', '.xlsx')):
                raise forms.ValidationError('Upload a PDF, picture, Word or Excel file.')
        return f

    def clean(self):
        d = super().clean()
        if not (d.get('text') or '').strip() and not d.get('file'):
            raise forms.ValidationError('Type an answer or upload the work before submitting.')
        return d
