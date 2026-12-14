FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_NO_CACHE=1 UV_PYTHON_DOWNLOADS=never PATH="/srv/.venv/bin:$PATH"
WORKDIR /srv

# OCR for scanned pages. English is included in the main package.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-tur \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock .python-version ./
# "--extra docling" adds the optional Docling parser (about 1.5 GB). Its models are part of the
# image, so that the worker never downloads anything while processing.
ARG UV_SYNC_OPTIONS=""
RUN uv sync --locked --no-dev $UV_SYNC_OPTIONS
RUN if [ -x .venv/bin/docling-tools ]; then \
        docling-tools models download --output-dir /opt/docling-models layout tableformer; \
    fi

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

# A named volume mounted here inherits this owner, so the app can write to it.
RUN useradd --system --no-create-home docgauge \
    && mkdir -p /data/storage && chown docgauge /data/storage
USER docgauge

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
