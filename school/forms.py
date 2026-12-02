from .tenant import get_current_school
from django import forms
from .models import Student, Guardian, Stream, ClassLevel, AcademicYear, SchoolProfile

class DateInput(forms.DateInput):
    input_type = 'date'

TRIP_CHOICES = [('TWO_WAY', 'Morning and evening'), ('MORNING', 'Morning only'), ('EVENING', 'Evening only')]


def phone_key(phone):
    """Last 9 digits of a Kenyan number, so 0712…, +254712… and 254712… match."""
    d = ''.join(ch for ch in str(phone or '') if ch.isdigit())
    return d[-9:] if len(d) >= 9 else d


def find_guardian_by_phone(phone):
    key = phone_key(phone)
    if len(key) < 9:
        return None
    for g in Guardian.objects.filter(phone__endswith=key[-4:]):
        if phone_key(g.phone) == key:
            return g
    return None


class StudentForm(forms.ModelForm):
    g_name = forms.CharField(required=False, max_length=160, label="Parent / guardian's full name")
    g_phone = forms.CharField(required=False, max_length=30, label='Phone number', help_text='e.g. 0712 345 678. If this number is already registered, the learner is linked to that parent (siblings share one parent record).')
    g_relationship = forms.ChoiceField(required=False, label='Relationship', choices=[('', '—'), ('Mother', 'Mother'), ('Father', 'Father'), ('Guardian', 'Guardian'), ('Grandparent', 'Grandparent'), ('Sponsor', 'Sponsor'), ('Other', 'Other')])
    g_email = forms.EmailField(required=False, label='Email (optional)')
    GUARDIAN_FIELDS = ('g_name', 'g_phone', 'g_relationship', 'g_email')
    uses_transport = forms.BooleanField(required=False, label='Uses school vehicle')
    transport_route = forms.ModelChoiceField(queryset=Stream.objects.none(), required=False, label='Route')
    transport_trip = forms.ChoiceField(choices=TRIP_CHOICES, required=False, initial='TWO_WAY', label='Trips')
    class Meta:
        model = Student
        fields = ['admission_number','first_name','middle_name','last_name','date_of_birth','gender','admission_date','class_level','stream','status','guardians','photo','notes']
        widgets = {'date_of_birth': DateInput(), 'admission_date': DateInput(), 'guardians': forms.SelectMultiple(attrs={'class':'form-select','size':4}), 'notes': forms.Textarea(attrs={'rows':3})}
        labels = {'admission_number':'Admission number','class_level':'Class / grade','date_of_birth':'Date of birth','admission_date':'Date of admission','guardians':'Parents / guardians','notes':'Additional notes (restricted access)'}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget,(forms.CheckboxInput,forms.SelectMultiple,forms.ClearableFileInput)):
                field.widget.attrs.setdefault('class','form-control')
        self.fields['admission_number'].required = False
        self.fields['admission_number'].help_text = 'Leave blank to generate the next admission number automatically.'
        # Show only grades allowed for the configured school type.
        profile = get_current_school()
        from .cbc import allowed_grades as _allowed
        allowed_grades = _allowed(profile)

        self.fields['class_level'].queryset = ClassLevel.objects.filter(
            name__in=allowed_grades
        ).order_by('id')
        # A stream is only selectable after a class/grade is chosen. This is also
        # enforced by clean(), so posting a mismatched stream cannot bypass the UI.
        selected_level_id = (self.data.get('class_level') if self.is_bound else
                             (self.instance.class_level_id if self.instance and self.instance.pk else self.initial.get('class_level')))
        if selected_level_id:
            try:
                selected_level_id = int(getattr(selected_level_id, 'pk', selected_level_id))
                self.fields['stream'].queryset = Stream.objects.filter(class_level_id=selected_level_id).order_by('name')
            except (TypeError, ValueError):
                self.fields['stream'].queryset = Stream.objects.none()
        else:
            self.fields['stream'].queryset = Stream.objects.none()
        self.fields['stream'].required = False
        self.fields['guardians'].queryset = Guardian.objects.order_by('full_name')
        self.fields['photo'].required = False
        from .models import TransportRoute, StudentTransportAssignment
        self.fields['transport_route'].queryset = TransportRoute.objects.filter(active=True).order_by('name')
        self.fields['transport_route'].label_from_instance = lambda r: f'{r.name}' + (f' — KES {r.one_way_charge:,.0f} one way' if r.one_way_charge is not None else '')
        self.fields['transport_route'].widget.attrs['class'] = 'form-select'
        self.fields['transport_trip'].widget.attrs['class'] = 'form-select'
        self.fields['uses_transport'].widget.attrs['class'] = 'form-check-input'
        if self.instance and self.instance.pk and not self.is_bound:
            a = StudentTransportAssignment.objects.filter(student=self.instance, status='ACTIVE').order_by('-start_date').first()
            if a:
                self.initial.update(uses_transport=True, transport_route=a.route_id, transport_trip=a.trip_type)
    TRANSPORT_FIELDS = ('uses_transport', 'transport_route', 'transport_trip')
    def save_transport(self, student, user=None):
        """Apply the transport tick after the student is saved. Returns a message or ''."""
        from transport.services import set_student_transport, active_assignment
        cd = self.cleaned_data
        current = active_assignment(student)
        route = cd.get('transport_route') if cd.get('uses_transport') else None
        trip = cd.get('transport_trip') or 'TWO_WAY'
        if (current.route_id if current else None) == (route.pk if route else None) and (not current or current.trip_type == trip):
            return ''
        return set_student_transport(student, route, trip, user)
    def clean(self):
        cleaned = super().clean(); level=cleaned.get('class_level'); stream=cleaned.get('stream')
        if cleaned.get('uses_transport') and not cleaned.get('transport_route'): self.add_error('transport_route', 'Choose the route this learner uses.')
        if stream and level and stream.class_level_id != level.id: self.add_error('stream','The selected stream does not belong to the selected class / grade.')
        dob=cleaned.get('date_of_birth'); admitted=cleaned.get('admission_date')
        if dob and admitted and dob > admitted: self.add_error('date_of_birth','Date of birth cannot be after the admission date.')
        adm = (cleaned.get('admission_number') or '').strip()
        if adm and Student.objects.filter(admission_number__iexact=adm).exclude(pk=self.instance.pk or 0).exists():
            self.add_error('admission_number', f'Admission number {adm} is already used by another learner.')
        first, last = (cleaned.get('first_name') or '').strip(), (cleaned.get('last_name') or '').strip()
        if first and last and dob and not self.instance.pk and not self.data.get('confirm_duplicate'):
            twin = Student.objects.filter(first_name__iexact=first, last_name__iexact=last, date_of_birth=dob).first()
            if twin:
                self.add_error(None, f'{twin.full_name} ({twin.admission_number}, born {dob:%d %b %Y}) is already registered. '
                                     'Tick "This is a different learner" below if this is not the same child.')
                self.duplicate_warning = True
        name, phone = (cleaned.get('g_name') or '').strip(), (cleaned.get('g_phone') or '').strip()
        if phone and len(phone_key(phone)) < 9:
            self.add_error('g_phone', 'Enter a full phone number, e.g. 0712 345 678.')
        if phone and not name and not find_guardian_by_phone(phone):
            self.add_error('g_name', "Enter the parent's name (this number is not registered yet).")
        if name and not phone:
            self.add_error('g_phone', "Enter the parent's phone number.")
        return cleaned

    def save_guardian(self, student):
        """Create or link the parent typed on the form. Returns a message or ''."""
        cd = self.cleaned_data
        name, phone = (cd.get('g_name') or '').strip(), (cd.get('g_phone') or '').strip()
        if not phone:
            return ''
        g = find_guardian_by_phone(phone)
        if g:
            changed = False
            if cd.get('g_email') and not g.email:
                g.email, changed = cd['g_email'], True
            if cd.get('g_relationship') and not g.relationship:
                g.relationship, changed = cd['g_relationship'], True
            if changed:
                g.save()
            student.guardians.add(g)
            others = g.students.exclude(pk=student.pk).count()
            return f'Linked to existing parent {g.full_name} ({g.phone})' + (f', who has {others} other learner(s) in the school.' if others else '.')
        g = Guardian.objects.create(full_name=name, phone=phone, relationship=cd.get('g_relationship') or '', email=cd.get('g_email') or '')
        student.guardians.add(g)
        return f'Parent {g.full_name} registered and linked.'

class GuardianForm(forms.ModelForm):
    class Meta:
        model = Guardian
        fields = ['full_name','relationship','phone','email','address']
        widgets = {'address': forms.Textarea(attrs={'rows':3})}
        labels = {'full_name':'Full name','relationship':'Relationship to student','phone':'Primary phone number','email':'Email address','address':'Postal / physical address'}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault('class','form-control')
        self.fields['phone'].help_text = 'Use a reachable number, preferably with country code, e.g. +2547XXXXXXXX.'

class PromotionForm(forms.Form):
    current_class = forms.ModelChoiceField(queryset=ClassLevel.objects.none(), required=False, label='Current class / grade')
    students = forms.ModelMultipleChoiceField(queryset=Student.objects.none(), widget=forms.CheckboxSelectMultiple, required=True, label='Students to promote')
    to_class = forms.ModelChoiceField(queryset=ClassLevel.objects.none(), label='Promote to class / grade')
    to_stream = forms.ModelChoiceField(queryset=Stream.objects.none(), required=False, label='Destination stream (optional)')
    effective_date = forms.DateField(widget=DateInput(), label='Effective date')
    academic_year = forms.ModelChoiceField(queryset=AcademicYear.objects.none(), required=False, label='Academic year (optional)')
    notes = forms.CharField(required=False, max_length=255, widget=forms.TextInput(attrs={'class':'form-control','placeholder':'e.g. End of year promotion'}))
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        profile = get_current_school()
        from .cbc import allowed_grades as _allowed
        allowed_grades = _allowed(profile)
        allowed_levels = ClassLevel.objects.filter(name__in=allowed_grades).order_by('id')
        self.fields['current_class'].queryset = allowed_levels
        selected_class = None
        raw_class = (self.data.get('current_class') if self.is_bound else self.initial.get('current_class'))
        if raw_class:
            try: selected_class = ClassLevel.objects.get(pk=raw_class)
            except (ClassLevel.DoesNotExist, ValueError, TypeError): pass
        students = Student.objects.filter(status='ACTIVE').select_related('class_level').order_by('class_level__name','last_name','first_name')
        if selected_class:
            students = students.filter(class_level=selected_class)
        self.fields['students'].queryset = students
        self.fields['to_class'].queryset = allowed_levels
        self.fields['to_stream'].queryset = Stream.objects.filter(class_level__in=allowed_levels).select_related('class_level').order_by('class_level__name','name')
        self.fields['academic_year'].queryset = AcademicYear.objects.order_by('-start_date')
        for name,field in self.fields.items():
            if name != 'students' and not isinstance(field.widget, forms.CheckboxSelectMultiple): field.widget.attrs.setdefault('class','form-control')
    def clean(self):
        cleaned=super().clean(); level=cleaned.get('to_class'); stream=cleaned.get('to_stream')
        if level and stream and stream.class_level_id != level.id: self.add_error('to_stream','The destination stream must belong to the destination class / grade.')
        source = cleaned.get('current_class')
        if source and level and source.id == level.id: self.add_error('to_class','Destination class must differ from the current class.')
        return cleaned

class StreamForm(forms.ModelForm):
    class Meta:
        model = Stream
        fields = ['class_level', 'name']
        labels = {
            'class_level': 'Class / Grade',
            'name': 'Stream Name',
        }
        widgets = {
            'class_level': forms.Select(attrs={'class': 'form-control'}),
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. North, East, Blue'
            }),
        }

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        class_level = self.cleaned_data.get('class_level')

        if class_level and Stream.objects.filter(
            class_level=class_level,
            name__iexact=name
        ).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(
                'This stream already exists under the selected class / grade.'
            )

        return name
