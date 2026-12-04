# Deploying ElimuSuite

Two supported routes. Both use PostgreSQL, Gunicorn, WhiteNoise for static files, and HTTPS.

## Before you deploy (checklist)

- [ ] `python manage.py test` passes on your machine against PostgreSQL.
- [ ] Your v2 data has been migrated to PostgreSQL and **record counts compared** (students, guardians, payments, marks).
- [ ] You have a strong `DJANGO_SECRET_KEY` and a separate `FIELD_ENCRYPTION_KEY` (store both safely — losing the encryption key means re-entering M-Pesa keys).
- [ ] Domain ready (e.g. `www.elimusuite.co.ke`).
- [ ] Uploads storage decided: persistent disk **or** S3-compatible bucket (`USE_S3=1`).
- [ ] Backups configured **and a restore tested**.

---

## Option A — Render (recommended to start)

1. Push this folder to a **private** GitHub repository (the included `.gitignore` excludes `.env`).
2. In Render: **New → Blueprint**, select the repo. `render.yaml` creates:
   - a PostgreSQL database,
   - the web service (`./build.sh` build, Gunicorn start, `/health/` check),
   - a 5 GB persistent disk mounted at `/var/data/media` for uploads.
3. Edit the environment variables Render shows: `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `PUBLIC_BASE_URL` (your real domain).
4. After the first deploy, open the Render **Shell** and run `python manage.py createsuperuser`.
5. Add your custom domain in Render; once HTTPS works, set `DJANGO_HSTS_SECONDS=31536000`.
6. Use **paid** plans for live schools (free instances sleep and free databases expire) and enable database backups.

## Option B — VPS (Ubuntu 24.04)

```bash
sudo apt update && sudo apt install -y python3-venv postgresql nginx certbot python3-certbot-nginx
sudo -u postgres createuser elimusuite -P && sudo -u postgres createdb elimusuite -O elimusuite
sudo useradd -m -d /srv/elimusuite elimu && sudo -u elimu -i
# as elimu:
cd /srv/elimusuite && <copy the project here>
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env && nano .env        # DJANGO_DEBUG=0, DATABASE_URL, secrets, hosts, PUBLIC_BASE_URL, MEDIA_ROOT=/srv/elimusuite/media
python manage.py migrate && python manage.py collectstatic --noinput && python manage.py createsuperuser
exit
sudo cp /srv/elimusuite/deploy/elimusuite.service /etc/systemd/system/ && sudo systemctl enable --now elimusuite
sudo cp /srv/elimusuite/deploy/nginx.conf /etc/nginx/sites-available/elimusuite && sudo ln -s /etc/nginx/sites-available/elimusuite /etc/nginx/sites-enabled/
sudo certbot --nginx -d www.elimusuite.co.ke && sudo systemctl reload nginx
# nightly backups (and copy them off the server!)
sudo -u elimu crontab -e   →   30 1 * * * /srv/elimusuite/deploy/backup_postgres.sh
```

## Option C — Docker

```bash
docker build -t elimusuite .
docker run -p 8000:8000 --env-file .env -v elimu_media:/app/media elimusuite
```
The container runs migrations on start. Put it behind an HTTPS reverse proxy.

---

## M-Pesa go-live

1. Create an app on **developer.safaricom.co.ke** (sandbox), add *Lipa na M-Pesa Sandbox* and *M-Pesa Sandbox* products.
2. In ElimuSuite: **Fees → M-Pesa → Daraja settings**: environment *Sandbox*, shortcode `174379`, consumer key/secret, passkey, tick *Active*.
3. `PUBLIC_BASE_URL` must be a public HTTPS address (Safaricom cannot call `localhost`). Click **Register paybill/till URLs**.
4. Test: STK push from Fees → M-Pesa; C2B with the Daraja simulator using a learner's admission number as the account number. Check the receipt appears and is allocated.
5. Apply for **Go-Live** on the Daraja portal, then switch the environment to *Production* with your live credentials and register URLs again.
6. Optional hardening: set `MPESA_ALLOWED_IPS` to Safaricom's published callback IP addresses.

How payments flow: callback → `MpesaTransaction` (unique M-Pesa code, so retries never double-receipt) → learner matched by account number → normal ElimuSuite receipt (method M-Pesa) → allocated oldest-first → posted to the ledger (Dr M-Pesa collection 1020 / Cr Fees receivable 1100). Unmatched payments wait in **Needs matching** for the bursar.

## Sign-in security settings
- `OWNER_SIGNIN_PHONE` — your (platform owner's) phone, e.g. `0712345678`. Once the SMS gateway (Africa's Talking) is set up,
  the owner account needs an SMS code at every website sign-in and every 12 hours in the app. Set it **before** adding the
  SMS keys if you have no other sign-in phone recorded.
- `TRUSTED_PROXY_HOPS` — how many proxies sit in front of the app (default `1`: Render, or nginx on a VPS). Used to read
  the caller's real address for rate limits and `MPESA_ALLOWED_IPS`. Set `0` only if gunicorn faces the internet directly.
- Wrong-password lock: 8 tries per username (from anywhere) or 50 per address in 15 minutes. Counters are kept in the
  database, so they hold across server processes and deploys; the nightly job clears old ones.
- `/admin/` uses the main sign-in (with the lock and SMS code) and only the platform owner can open it.

## After go-live

* **Close financial periods** after each month-end review (Accounts → Financial periods).
* Run `python manage.py check --deploy` after any settings change.
* Monitor `/health/`; review the audit log under Django admin.
* Restore a backup to a separate database at least once a term.
