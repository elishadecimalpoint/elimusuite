"""Small SMS adapter. Real sending requires Africa's Talking credentials in environment."""
import json
import os
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from django.utils import timezone
from .models import SMSMessage


def send_sms(*, recipient, message, user=None):
    record = SMSMessage.objects.create(recipient=recipient, message=message, sent_by=user, status='QUEUED')
    username = os.environ.get('AT_USERNAME', '').strip()
    api_key = os.environ.get('AT_API_KEY', '').strip()
    sender_id = os.environ.get('AT_SENDER_ID', '').strip()
    if not username or not api_key:
        record.status = 'SIMULATED'
        record.provider_response = 'SMS not sent: configure AT_USERNAME and AT_API_KEY to enable Africa\'s Talking.'
        record.save(update_fields=['status', 'provider_response', 'updated_at'])
        return record
    data = {'username': username, 'to': recipient, 'message': message}
    if sender_id:
        data['from'] = sender_id
    req = Request('https://api.africastalking.com/version1/messaging', data=urlencode(data).encode(), headers={
        'apiKey': api_key, 'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded'
    }, method='POST')
    try:
        with urlopen(req, timeout=15) as response:
            payload = response.read().decode('utf-8', errors='replace')
            record.provider_response = payload[:4000]
            result = json.loads(payload) if payload else {}
            recipients = result.get('SMSMessageData', {}).get('Recipients', [])
            successful = bool(recipients) and any(int(r.get('statusCode', 0)) == 101 for r in recipients)
            record.status = 'SENT' if successful else 'FAILED'
            record.provider_reference = ','.join(str(r.get('messageId','')) for r in recipients)[:120]
            if successful: record.sent_at = timezone.now()
    except Exception as exc:  # store failure for operational follow-up; never pretend it sent
        record.status = 'FAILED'
        record.provider_response = f'{type(exc).__name__}: {exc}'[:4000]
    record.save(update_fields=['status','provider_reference','provider_response','sent_at','updated_at'])
    return record
