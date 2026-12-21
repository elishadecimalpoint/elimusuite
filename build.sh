#!/usr/bin/env bash
# Render build command: ./build.sh
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
# First deploy: create the owner (platform administrator) from DJANGO_SUPERUSER_* if that user does not exist yet.
# Needed on Render's free plan, which has no Shell. Safe to leave set: it never changes an existing user.
if [ -n "${DJANGO_SUPERUSER_USERNAME:-}" ] && [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
  python manage.py shell -c "
import os
from django.contrib.auth import get_user_model
U = get_user_model(); name = os.environ['DJANGO_SUPERUSER_USERNAME'].strip()
if not U.objects.filter(username=name).exists():
    U.objects.create_superuser(name, os.environ.get('DJANGO_SUPERUSER_EMAIL', '').strip(), os.environ['DJANGO_SUPERUSER_PASSWORD'])
    print('Owner account created:', name)
else:
    print('Owner account already exists:', name)
"
fi
