from django import forms

from academics.forms import StyledModelForm, validate_upload
from school.models import ClassLevel, StaffMember
from .models import AdmissionApplication, LeaveRequest, LeaveType, Facility, FacilityBooking, SchoolEvent


class AdmissionForm(StyledModelForm):
    class Meta:
        model = AdmissionApplication
        fields = ['first_name', 'middle_name', 'last_name', 'date_of_birth', 'gender', 'class_applied', 'previous_school',
                  'assessment_number', 'special_needs', 'guardian_name', 'guardian_relationship', 'guardian_phone',
                  'guardian_email', 'birth_certificate', 'report_form']
        widgets = {'date_of_birth': forms.DateInput(attrs={'type': 'date'}), 'special_needs': forms.Textarea(attrs={'rows': 2})}

    def clean_birth_certificate(self):
        return validate_upload(self.cleaned_data.get('birth_certificate'))

    def clean_report_form(self):
        return validate_upload(self.cleaned_data.get('report_form'))

    def clean_guardian_phone(self):
        phone = ''.join(c for c in self.cleaned_data['guardian_phone'] if c.isdigit() or c == '+')
        if len(phone.lstrip('+')) < 9:
            raise forms.ValidationError('Enter a valid phone number.')
        return phone


class PublicAdmissionForm(AdmissionForm):
    """Used on the public form; class choices are limited to the chosen school."""
    website = forms.CharField(required=False, widget=forms.HiddenInput)  # honeypot

    def __init__(self, *args, school=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['class_applied'].queryset = ClassLevel.all_objects.filter(school=school).order_by('name')

    def clean_website(self):
        if self.cleaned_data.get('website'):
            raise forms.ValidationError('Rejected.')
        return ''


class LeaveRequestForm(StyledModelForm):
    class Meta:
        model = LeaveRequest
        fields = ['leave_type', 'start_date', 'end_date', 'reason', 'relief_staff', 'document']
        widgets = {'start_date': forms.DateInput(attrs={'type': 'date'}), 'end_date': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['leave_type'].queryset = LeaveType.objects.filter(active=True)
        self.fields['relief_staff'].queryset = StaffMember.objects.filter(active=True).order_by('full_name')
        self.fields['relief_staff'].required = False

    def clean_document(self):
        return validate_upload(self.cleaned_data.get('document'))


class LeaveTypeForm(StyledModelForm):
    class Meta:
        model = LeaveType
        fields = ['name', 'days_per_year', 'requires_document', 'active']


class FacilityForm(StyledModelForm):
    class Meta:
        model = Facility
        fields = ['name', 'kind', 'capacity', 'location', 'bookable', 'condition', 'notes']
        widgets = {'notes': forms.Textarea(attrs={'rows': 2})}


class BookingForm(StyledModelForm):
    class Meta:
        model = FacilityBooking
        fields = ['facility', 'title', 'start', 'end', 'notes']
        widgets = {'start': forms.DateTimeInput(attrs={'type': 'datetime-local'}), 'end': forms.DateTimeInput(attrs={'type': 'datetime-local'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['facility'].queryset = Facility.objects.filter(bookable=True).exclude(condition='CLOSED')


class EventForm(StyledModelForm):
    class Meta:
        model = SchoolEvent
        fields = ['title', 'kind', 'audience', 'start_date', 'end_date', 'start_time', 'end_time', 'location', 'description']
        widgets = {'start_date': forms.DateInput(attrs={'type': 'date'}), 'end_date': forms.DateInput(attrs={'type': 'date'}),
                   'start_time': forms.TimeInput(attrs={'type': 'time'}), 'end_time': forms.TimeInput(attrs={'type': 'time'}),
                   'description': forms.Textarea(attrs={'rows': 2})}
