from django import forms
from django.core.exceptions import ValidationError
from .models import (
    TransportRoute, StudentTransportAssignment, TransportRouteRate,
    TransportInvoice, TransportPayment, Student, AcademicYear, Term,
)


class TransportRouteForm(forms.ModelForm):
    class Meta:
        model = TransportRoute
        fields = ['code', 'name', 'vehicle', 'distance_km', 'morning_departure', 'evening_departure', 'pickup_points', 'notes', 'active']
        widgets = {
            'code': forms.TextInput(attrs={'class': 'form-control'}),
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'vehicle': forms.Select(attrs={'class': 'form-select'}),
            'distance_km': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.1'}),
            'morning_departure': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'evening_departure': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'pickup_points': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_code(self):
        code = self.cleaned_data['code'].strip().upper()
        qs = TransportRoute.objects.filter(code__iexact=code)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError('This route code is already in use at this school.')
        return code

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import Vehicle
        self.fields['vehicle'].queryset = Vehicle.objects.filter(active=True)
        self.fields['vehicle'].required = False



class TransportAssignmentForm(forms.ModelForm):
    class Meta:
        model = StudentTransportAssignment
        fields = ['student', 'route', 'pickup_stop', 'trip_type', 'academic_year', 'start_date', 'end_date', 'status', 'notes']
        widgets = {
            'pickup_stop': forms.Select(attrs={'class': 'form-select'}),
            'trip_type': forms.Select(attrs={'class': 'form-select'}),
            'student': forms.Select(attrs={'class': 'form-select'}),
            'route': forms.Select(attrs={'class': 'form-select'}),
            'academic_year': forms.Select(attrs={'class': 'form-select'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['student'].queryset = Student.objects.filter(status='ACTIVE').order_by('last_name', 'first_name')
        self.fields['route'].queryset = TransportRoute.objects.filter(active=True).order_by('name')
        self.fields['academic_year'].queryset = AcademicYear.objects.order_by('-start_date')
        from .models import TransportStop
        self.fields['pickup_stop'].queryset = TransportStop.objects.filter(active=True).select_related('route')
        self.fields['pickup_stop'].required = False


class TransportRouteRateForm(forms.ModelForm):
    class Meta:
        model = TransportRouteRate
        fields = ['route', 'academic_year', 'term', 'amount', 'due_date', 'active']
        widgets = {
            'route': forms.Select(attrs={'class': 'form-select'}),
            'academic_year': forms.Select(attrs={'class': 'form-select'}),
            'term': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'min': '0.01', 'step': '0.01'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['route'].queryset = TransportRoute.objects.filter(active=True).order_by('name')
        self.fields['academic_year'].queryset = AcademicYear.objects.order_by('-start_date')
        self.fields['term'].queryset = Term.objects.select_related('academic_year').order_by('-start_date')

    def clean(self):
        cleaned = super().clean()
        route, year, term = cleaned.get('route'), cleaned.get('academic_year'), cleaned.get('term')
        if year and term and term.academic_year_id != year.pk:
            self.add_error('term', 'Choose a term within the selected academic year.')
        if route and year and term:
            qs = TransportRouteRate.objects.filter(route=route, academic_year=year, term=term)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error(None, 'A charge rate already exists for this route, year and term. Edit that rate instead.')
        return cleaned


class TransportInvoiceGenerationForm(forms.Form):
    academic_year = forms.ModelChoiceField(queryset=AcademicYear.objects.none(), widget=forms.Select(attrs={'class': 'form-select'}))
    term = forms.ModelChoiceField(queryset=Term.objects.none(), widget=forms.Select(attrs={'class': 'form-select'}))
    route = forms.ModelChoiceField(queryset=TransportRoute.objects.none(), required=False, widget=forms.Select(attrs={'class': 'form-select'}), help_text='Leave blank to bill all routes that have an active charge rate.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['academic_year'].queryset = AcademicYear.objects.order_by('-start_date')
        self.fields['term'].queryset = Term.objects.select_related('academic_year').order_by('-start_date')
        self.fields['route'].queryset = TransportRoute.objects.filter(active=True).order_by('name')

    def clean(self):
        cleaned = super().clean()
        year, term = cleaned.get('academic_year'), cleaned.get('term')
        if year and term and term.academic_year_id != year.pk:
            self.add_error('term', 'The term must belong to the selected academic year.')
        return cleaned


class TransportPaymentForm(forms.ModelForm):
    class Meta:
        model = TransportPayment
        fields = ['amount', 'payment_date', 'method', 'reference']
        widgets = {
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
            'payment_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'method': forms.Select(attrs={'class': 'form-select'}),
            'reference': forms.TextInput(attrs={'class': 'form-control'}),
        }
