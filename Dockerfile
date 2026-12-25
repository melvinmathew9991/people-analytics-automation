# Image for the read-only API. It serves the published, aggregated outputs only.
FROM python:3.13-slim
WORKDIR /app
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY src/ src/
COPY data/outputs/ data/outputs/
ENV PYTHONPATH=/app/src PA_OUTPUTS=/app/data/outputs PORT=8080
RUN useradd --create-home appuser
USER appuser
CMD ["sh", "-c", "uvicorn pa.api:app --host 0.0.0.0 --port ${PORT}"]
