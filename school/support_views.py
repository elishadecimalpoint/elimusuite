"""Help & support page: WhatsApp and phone call buttons."""
from urllib.parse import quote

from django.conf import settings
from django.shortcuts import render


def help_page(request):
    school = getattr(request, 'current_school', None)
    who = (request.user.get_full_name() or request.user.username) if request.user.is_authenticated else ''
    text = f'Hello ElimuSuite support, I need help{" — " + who if who else ""}{" at " + school.name if school else ""}.'
    num = ''.join(c for c in settings.SUPPORT_WHATSAPP if c.isdigit())
    return render(request, 'school/help.html', {'wa_url': f'https://wa.me/{num}?text={quote(text)}', 'tel': settings.SUPPORT_PHONE,
                                                'tel_link': 'tel:' + settings.SUPPORT_PHONE.replace(' ', ''), 'wa_number': settings.SUPPORT_WHATSAPP})
