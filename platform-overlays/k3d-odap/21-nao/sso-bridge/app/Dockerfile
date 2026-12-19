# nao SSO bridge — see app.py docstring and ../../sso-bridge.yaml.
# Build + import: ../build-and-load.sh
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
RUN pip install "fastapi==0.115.6" "httpx==0.28.1" "uvicorn==0.34.0" "psycopg[binary]==3.2.3"
COPY app.py /srv/app.py
RUN useradd --system --uid 1000 --no-create-home --shell /usr/sbin/nologin app
USER 1000:1000
EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080", "--no-server-header", "--proxy-headers", "--forwarded-allow-ips", "*"]
