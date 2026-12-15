# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install .

RUN useradd --create-home --uid 10001 dr \
    && mkdir -p /data /config \
    && chown -R dr:dr /data /config

USER dr
VOLUME ["/data"]
EXPOSE 8765

ENTRYPOINT ["dr"]
CMD ["ui", "-c", "/config/run.yaml", "--data-dir", "/data", "--host", "0.0.0.0", "--port", "8765"]
