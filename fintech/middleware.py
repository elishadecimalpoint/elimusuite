from django.contrib import messages
from django.shortcuts import redirect

from school.gl_services import LedgerPostingError


class LedgerErrorMiddleware:
    """Show ledger posting problems (e.g. closed period, unbalanced entry) as a message instead of a server error."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, LedgerPostingError):
            messages.error(request, f'Not posted: {exception}')
            return redirect(request.META.get('HTTP_REFERER') or '/')
        return None
