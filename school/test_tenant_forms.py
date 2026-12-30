from django import forms

from academics.tests import Base
from school.models import ClassLevel, SchoolProfile, Stream
from school.tenant import reset_current_school_id, set_current_school_id


class FrozenDropdownTests(Base):
    """A form class is built once per server process. Its dropdown lists must still follow the school of each request."""

    def make_form_class_while(self, school_id):
        token = set_current_school_id(school_id) if school_id is not None else None
        try:
            class StreamPicker(forms.ModelForm):          # an ordinary form that relies on Django's automatic dropdown
                class Meta:
                    model = Stream
                    fields = ['class_level', 'name']
            return StreamPicker
        finally:
            if token is not None:
                reset_current_school_id(token)

    def classes(self, form_class, school):
        token = set_current_school_id(school.pk)
        try:
            return sorted(c.name for c in form_class().fields['class_level'].queryset)
        finally:
            reset_current_school_id(token)

    def setUp(self):
        super().setUp()
        self.other = SchoolProfile.objects.create(name='Riverside Prep', status='ACTIVE', payment_status='VERIFIED')
        for school, name in ((self.school, 'Mine Grade 1'), (self.other, 'Theirs Grade 1')):
            token = set_current_school_id(school.pk)
            try:
                ClassLevel.objects.create(name=name, level_type='PRIMARY')
            finally:
                reset_current_school_id(token)

    def test_form_built_while_no_school_was_active_shows_the_current_schools_classes(self):
        form_class = self.make_form_class_while(-1)       # e.g. the server's first request was an anonymous health check
        names = self.classes(form_class, self.school)
        self.assertIn('Mine Grade 1', names)
        self.assertNotIn('Theirs Grade 1', names)

    def test_form_built_for_another_school_does_not_leak_or_hide_records(self):
        form_class = self.make_form_class_while(self.other.pk)
        names = self.classes(form_class, self.school)
        self.assertIn('Mine Grade 1', names)
        self.assertNotIn('Theirs Grade 1', names)
        self.assertEqual(self.classes(form_class, self.other), ['Theirs Grade 1'])

    def test_form_built_outside_any_school_context_is_not_unscoped(self):
        form_class = self.make_form_class_while(None)
        names = self.classes(form_class, self.school)
        self.assertNotIn('Theirs Grade 1', names)
        self.assertIn('Mine Grade 1', names)

    def test_queryset_set_explicitly_by_a_form_is_left_alone(self):
        class Explicit(forms.ModelForm):
            class Meta:
                model = Stream
                fields = ['class_level', 'name']

            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self.fields['class_level'].queryset = ClassLevel.objects.none()
        token = set_current_school_id(self.school.pk)
        try:
            self.assertEqual(list(Explicit().fields['class_level'].queryset), [])
        finally:
            reset_current_school_id(token)
