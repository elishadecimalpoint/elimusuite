"""Sign-in with an optional second step (SMS code)."""
import time

from django.contrib import messages
from django.contrib.auth import get_user_model, login as auth_login
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from school.subscription import TRIAL_DAYS
from school.usernames import stored_username
from . import throttle, twofactor

PENDING = 'es_2fa_pending'
PENDING_SECONDS = 600
RESEND_GAP = 60
MAX_SENDS = 4


class TwoStepLoginView(LoginView):
    template_name = 'school/login.html'
    extra_context = {'trial_days': TRIAL_DAYS}

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if 'data' in kwargs:
            data = kwargs['data'].copy()
            data['username'] = stored_username(data.get('username', ''))
            kwargs['data'] = data
        return kwargs

    def post(self, request, *args, **kwargs):
        username = request.POST.get('username', '')
        if throttle.locked(request, username):
            return self.render_to_response(self.get_context_data(form=self.get_form(), locked_message=throttle.MESSAGE), status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        throttle.failed(self.request, self.request.POST.get('username', ''))
        return super().form_invalid(form)

    def form_valid(self, form):
        user = form.get_user()
        throttle.reset(self.request, self.request.POST.get('username', ''))
        required, phone = twofactor.needs_code(user, self.request)
        if not required:
            return super().form_valid(form)
        twofactor.send_code(user, phone)
        self.request.session[PENDING] = {'uid': user.pk, 'next': self.get_success_url(), 'at': int(time.time()), 'sent': int(time.time()), 'sends': 1,
                                         'backend': getattr(user, 'backend', 'django.contrib.auth.backends.ModelBackend')}
        return redirect('login_verify')


def _pending(request):
    p = request.session.get(PENDING)
    if not p or time.time() - p.get('at', 0) > PENDING_SECONDS:
        request.session.pop(PENDING, None)
        return None, None
    user = get_user_model().objects.filter(pk=p['uid'], is_active=True).first()
    return p, user


def verify(request):
    p, user = _pending(request)
    if not user:
        messages.info(request, 'Please sign in again.')
        return redirect('login')
    phone = twofactor.phone_for(user)
    interval = twofactor.interval_for(user)
    error = ''
    if request.method == 'POST':
        if request.POST.get('resend'):
            if time.time() - p.get('sent', 0) < RESEND_GAP:
                error = 'Please wait a minute before asking for another code.'
            elif p.get('sends', 0) >= MAX_SENDS:
                error = 'Too many codes sent. Sign in again later.'
            elif phone and not twofactor.can_send(user)[0]:
                error = twofactor.can_send(user)[1]
            elif phone:
                twofactor.issue(user, phone)
                p['sent'], p['sends'] = int(time.time()), p.get('sends', 0) + 1
                request.session[PENDING] = p
                messages.success(request, 'A new code has been sent.')
                return redirect('login_verify')
        else:
            ok, error = twofactor.check(user, request.POST.get('code', ''))
            if ok:
                nxt = p.get('next') or '/'
                if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
                    nxt = '/'
                auth_login(request, user, backend=p.get('backend'))
                request.session.pop(PENDING, None)
                resp = redirect(nxt)
                if request.POST.get('trust') and twofactor.interval_for(user):
                    resp.set_cookie(twofactor.TRUST_COOKIE, twofactor.trust_value(user), max_age=twofactor.TRUST_COOKIE_DAYS * 86400,
                                    httponly=True, secure=request.is_secure(), samesite='Lax')
                return resp
            if 'Sign in again' in error:
                request.session.pop(PENDING, None)
                messages.error(request, error)
                return redirect('login')
    return render(request, 'safeguard/verify.html', {'hint': twofactor.hint(phone) if phone else '', 'error': error,
                                                     'minutes': twofactor.CODE_MINUTES, 'login_url': reverse('login'),
                                                     'can_trust': bool(interval), 'trust_for': twofactor.describe(interval)})
