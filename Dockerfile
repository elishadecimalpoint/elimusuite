# ElimuSuite — production image
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libjpeg62-turbo zlib1g && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
# collectstatic needs settings to import; these placeholders are not used at runtime.
RUN DJANGO_DEBUG=1 DATABASE_URL=postgresql://build:build@localhost/build python manage.py collectstatic --noinput
RUN useradd --create-home elimu && mkdir -p /app/media && chown -R elimu /app
USER elimu
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate --noinput && gunicorn config.wsgi:application -c gunicorn.conf.py"]
