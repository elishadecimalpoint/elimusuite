"""Per-school backups: a ZIP holding every record of one school as JSON (for a full restore by ElimuSuite support)
plus plain CSV lists the school can open in Excel. Uploaded files (photos, portfolio evidence) are not included."""
import csv
import hashlib
import io
import json
import os
import zipfile

from django.apps import apps
from django.core import serializers
from django.db import models
from django.utils import timezone

from school.models import SchoolProfile, SchoolRole, SchoolMembership, AuditEvent
from school.tenant import set_current_school_id, reset_current_school_id
from .models import BackupArchive

SKIP = {('safeguard', 'backuparchive'), ('safeguard', 'logincode')}


def keep_count():
    try:
        return max(1, int(os.environ.get('BACKUP_KEEP', '7')))
    except ValueError:
        return 7


def _school_models():
    for m in apps.get_models():
        key = (m._meta.app_label, m._meta.model_name)
        if key in SKIP or m._meta.proxy or not m._meta.managed:
            continue
        if any(isinstance(f, models.BinaryField) for f in m._meta.concrete_fields):
            continue
        fk = next((f for f in m._meta.concrete_fields if f.name == 'school' and isinstance(f, models.ForeignKey) and f.related_model is SchoolProfile), None)
        if fk:
            yield m


def _csv(rows, header):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(header)
    w.writerows(rows)
    return '﻿' + out.getvalue()


def build(school):
    """Returns (zip bytes, number of records)."""
    buf = io.BytesIO()
    total = 0
    manifest = {'school': school.name, 'school_id': school.pk, 'made_at': timezone.now().isoformat(), 'app': 'ElimuSuite', 'tables': {}}
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('data/school_profile.json', serializers.serialize('json', [school]))
        z.writestr('data/roles.json', serializers.serialize('json', SchoolRole.objects.filter(school=school)))
        members = SchoolMembership.objects.filter(school=school).select_related('user').prefetch_related('roles')
        z.writestr('data/users.json', json.dumps([{'username': m.user.username, 'full_name': m.user.get_full_name(), 'email': m.user.email,
                                                    'active': m.is_active, 'roles': [r.code for r in m.roles.all()]} for m in members], indent=1))
        for m in _school_models():
            mgr = getattr(m, 'all_objects', m._base_manager)
            qs = mgr.filter(school_id=school.pk).order_by('pk')
            n = qs.count()
            if not n:
                continue
            label = f'{m._meta.app_label}.{m._meta.model_name}'
            z.writestr(f'data/{label}.json', serializers.serialize('json', qs.iterator(chunk_size=500)))
            manifest['tables'][label] = n
            total += n
        _readable(z, school)
        manifest['records'] = total
        z.writestr('manifest.json', json.dumps(manifest, indent=1))
        z.writestr('README.txt', 'ElimuSuite backup of ' + school.name + '\n\nlists/ — learners, parents, staff and fee balances as CSV (open in Excel).\n'
                   'data/ — every record as JSON, used by ElimuSuite support to restore the school.\nUploaded photos and documents are not included.\n'
                   'Keep this file private: it contains personal information about learners and parents.\n')
    return buf.getvalue(), total


def _readable(z, school):
    from school.models import Student, Guardian, StaffMember
    token = set_current_school_id(school.pk)
    try:
        studs = Student.objects.select_related('class_level', 'stream').prefetch_related('guardians').order_by('class_level__name', 'admission_number')
        z.writestr('lists/learners.csv', _csv([[s.admission_number, s.first_name, s.middle_name, s.last_name, s.get_gender_display() if s.gender else '',
                                                s.date_of_birth or '', s.class_level, s.stream.name if s.stream else '', s.status,
                                                '; '.join(f'{g.full_name} {g.phone}' for g in s.guardians.all())] for s in studs],
                                              ['Admission no', 'First name', 'Middle name', 'Last name', 'Gender', 'Date of birth', 'Grade', 'Stream', 'Status', 'Parents']))
        z.writestr('lists/parents.csv', _csv([[g.full_name, g.relationship, g.phone, g.email] for g in Guardian.objects.order_by('full_name')],
                                             ['Name', 'Relationship', 'Phone', 'Email']))
        z.writestr('lists/staff.csv', _csv([[s.staff_number, s.full_name, s.role, s.department, s.phone, s.email, 'Yes' if s.active else 'No']
                                            for s in StaffMember.objects.order_by('full_name')],
                                           ['Staff no', 'Name', 'Role', 'Department', 'Phone', 'Email', 'Active']))
        try:
            from parentcomms.services import fee_balance
            z.writestr('lists/fee_balances.csv', _csv([[s.admission_number, s.full_name, s.class_level, f'{fee_balance(s):.2f}']
                                                       for s in studs if s.status == 'ACTIVE'], ['Admission no', 'Learner', 'Grade', 'Balance (KES)']))
        except Exception:
            pass
    finally:
        reset_current_school_id(token)


def store(school, trigger='MANUAL', user=None):
    data, n = build(school)
    token = set_current_school_id(school.pk)
    try:
        arch = BackupArchive.objects.create(trigger=trigger, data=data, size=len(data), records=n, sha256=hashlib.sha256(data).hexdigest(), created_by=user)
        old = list(BackupArchive.objects.order_by('-created_at').values_list('pk', flat=True)[keep_count():])
        if old:
            BackupArchive.objects.filter(pk__in=old).delete()
        AuditEvent.objects.create(user=user, action='BACKUP_CREATED', model_name='BackupArchive', object_reference=str(arch.pk),
                                  details=f'{trigger}: {n} records, {len(data)} bytes')
    finally:
        reset_current_school_id(token)
    return arch


def run_nightly(stdout=None):
    done = []
    for school in SchoolProfile.objects.filter(status='ACTIVE').order_by('id'):
        try:
            arch = store(school, 'NIGHTLY')
            msg = f'{school.name}: backup {arch.records} records, {arch.size // 1024} KB'
        except Exception as exc:  # one school's failure must not stop the others
            msg = f'{school.name}: backup FAILED — {type(exc).__name__}: {exc}'
        done.append(msg)
        if stdout:
            stdout.write(msg)
    return done
