# syntax=docker/dockerfile:1
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
RUN python -m pip install --no-cache-dir --only-binary ':all:' "pipenv==2026.14.3"
COPY Pipfile Pipfile.lock ./
RUN pipenv requirements --hash > requirements.txt \
 && python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --require-hashes --no-deps --only-binary ':all:' -r requirements.txt

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
RUN groupadd --gid 10001 ppwa \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin ppwa \
 && mkdir -p /var/lib/pp-wa-sync \
 && chown 10001:10001 /var/lib/pp-wa-sync
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY *.py ./
# Credentials (WA_API_KEY, PAYPAL_CLIENT_ID, PAYPAL_CLIENT_SECRET, PAYPAL_MODE) come from the
# environment at run time; nothing secret is baked into the image.
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PPWA_DATABASE_URL=sqlite:////var/lib/pp-wa-sync/database
USER 10001:10001
VOLUME ["/var/lib/pp-wa-sync"]
CMD ["python", "sync.py"]
