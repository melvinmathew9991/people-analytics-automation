# Image for the read-only API. It serves the published, aggregated outputs only.
FROM python:3.13-slim
WORKDIR /app
COPY requirements-api.lock .
RUN pip install --no-cache-dir --no-compile --require-hashes -r requirements-api.lock
COPY src/ src/
COPY config/ config/
COPY data/outputs/ data/outputs/
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PA_OUTPUTS=/app/data/outputs PORT=8080
RUN useradd --create-home appuser
USER appuser
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ['PORT']}/health\", timeout=4)"]
CMD ["sh", "-c", "exec uvicorn pa.api:app --host 0.0.0.0 --port ${PORT} --no-server-header"]
