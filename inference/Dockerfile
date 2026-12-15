FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_NO_CACHE=1 UV_PYTHON_DOWNLOADS=never PATH="/srv/.venv/bin:$PATH"
WORKDIR /srv

COPY pyproject.toml uv.lock .python-version ./
# "--extra gpu" for NVIDIA cards. An empty value leaves out PyTorch: only fake models work then.
ARG UV_SYNC_OPTIONS="--extra cpu"
RUN uv sync --locked --no-dev $UV_SYNC_OPTIONS

COPY app ./app

# The model is too large for the image (2.3 GB). It is downloaded into this volume once.
# The last variable stops a background request for a file format that we do not need.
ENV MODEL_CACHE_DIR=/models HF_HOME=/models HF_HUB_DISABLE_TELEMETRY=1 DISABLE_SAFETENSORS_CONVERSION=1
RUN useradd --system --no-create-home docgauge && mkdir /models && chown docgauge /models
USER docgauge
VOLUME /models

EXPOSE 8000
CMD ["uvicorn", "app.main:from_environment", "--factory", "--host", "0.0.0.0", "--port", "8000"]
