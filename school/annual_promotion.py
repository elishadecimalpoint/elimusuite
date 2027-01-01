"""Idempotent, school-scoped promotion for the manual button and annual scheduler."""
from datetime import date

from django.db import transaction
from django.utils import timezone

from .models import AuditEvent, SchoolProfile
from .tenant import set_current_school_id, reset_current_school_id


def run_school_promotion_once(profile, year, effective_date, user=None, academic_year=None):
    """Run at most once per school and calendar year; marker and moves commit together."""
    from . import autopromote

    with transaction.atomic():
        locked = SchoolProfile.objects.select_for_update().get(pk=profile.pk)
        marker = AuditEvent.objects.filter(
            action="AUTO_PROMOTION_RUN", model_name="SchoolProfile",
            object_reference=str(int(year)),
        ).first()
        if marker:
            return {"already_run": True, "moved": 0, "graduated": 0, "streams_created": 0,
                    "alumni": autopromote.alumni_name(year)}
        result = autopromote.run(locked, int(year), effective_date, user, academic_year=academic_year)
        AuditEvent.objects.create(
            user=user, action="AUTO_PROMOTION_RUN", model_name="SchoolProfile",
            object_reference=str(int(year)),
            details=(f"Annual promotion completed for {locked.name}: "
                     f"{result['moved']} moved, {result['graduated']} completed."),
        )
        return {**result, "already_run": False}


def run_annual_promotions(today=None):
    """Called by daily jobs; does nothing except on 1 January in Africa/Nairobi."""
    today = today or timezone.localdate()
    if (today.month, today.day) != (1, 1):
        return {"status": "skipped", "reason": "Annual promotion runs on 1 January only.",
                "date": today.isoformat()}

    year = today.year
    schools = list(SchoolProfile.objects.filter(status="ACTIVE").order_by("pk"))
    results, errors = [], []
    for school in schools:
        context_token = set_current_school_id(school.pk)
        try:
            scoped_school = SchoolProfile.objects.get(pk=school.pk)
            from .cbc import final_grade_for
            if not final_grade_for(scoped_school):
                results.append({"school": school.name, "skipped": True,
                                "reason": "Senior-most class is not configured."})
                continue
            result = run_school_promotion_once(scoped_school, year, date(year, 1, 1), user=None)
            results.append({"school": school.name, **result})
        except Exception as exc:
            errors.append({"school": school.name, "error": str(exc)[:500]})
        finally:
            reset_current_school_id(context_token)

    return {"status": "completed" if not errors else "partial_failure", "year": year,
            "schools_checked": len(schools), "results": results, "errors": errors}
