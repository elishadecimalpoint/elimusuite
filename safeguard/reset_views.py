"""Password reset with a 6-digit code sent by email or SMS."""
import secrets
import time

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db.models import Q
from django.shortcuts import redirect, render

from school.portal_services import send_sms
from . import throttle
from .twofactor import phone_for

KEY = 'es_reset'
# Limits are counted in the database, so a new browser session or another server process cannot get round them.
SENDS_PER_HOUR = 3
TRIES_PER_DAY = 10


def password_reset(request):
    state = request.session.get(KEY)
    if request.method == 'POST' and request.POST.get('step') == 'send':
        ident = request.POST.get('email', '').strip()
        user = get_user_model().objects.filter(Q(username__iexact=ident) | Q(email__iexact=ident), is_active=True).first() if ident else None
        code = f'{secrets.randbelow(10**6):06d}'
        sent = False
        if user:
            if (throttle.hit(f'reset-send:{user.pk}', 3600) <= SENDS_PER_HOUR
                    and throttle.hit(f'reset-ip:{throttle.client_ip(request)}', 3600) <= throttle.IP_LIMIT):
                text = f'Your Esedu password reset code is {code}. It expires in 10 minutes.'
                if request.POST.get('by') == 'sms':
                    phone = phone_for(user)
                    if phone:
                        send_sms(recipient=phone, message=text)
                        sent = True
                elif user.email:
                    send_mail('Esedu password reset', text, None, [user.email], fail_silently=True)
                    sent = True
        request.session[KEY] = {'uid': user.pk if user else 0, 'code': make_password(code if sent else None), 'at': time.time()}
        messages.info(request, 'If the account exists, a code has been sent.')
        return redirect('password_reset')
    if request.method == 'POST' and state:
        user = get_user_model().objects.filter(pk=state['uid'], is_active=True).first()
        ok = user is not None and throttle.hit(f'reset-try:{user.pk}', 86400) <= TRIES_PER_DAY and time.time() - state['at'] < 600 and check_password(request.POST.get('code', ''), state['code'])
        password = request.POST.get('password', '')
        if not (ok and user):
            messages.error(request, 'That code is wrong or has expired.')
        else:
            try:
                validate_password(password, user)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            else:
                user.set_password(password)
                user.save(update_fields=['password'])
                del request.session[KEY]
                messages.success(request, 'Password changed. You can now sign in.')
                return redirect('login')
    if request.GET.get('again'):
        request.session.pop(KEY, None)
        state = None
    return render(request, 'school/password_reset.html', {'sent': bool(state)})
