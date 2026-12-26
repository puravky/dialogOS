FROM python:3.12-slim-bookworm

WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FASTEMBED_CACHE_PATH=/home/dialogos/.cache/fastembed \
    TIKTOKEN_CACHE_DIR=/home/dialogos/.cache/tiktoken

# Keep the dependency layer reusable when only application code changes.
COPY pyproject.toml uv.lock ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.11.7,source=/uv,target=/bin/uv \
    uv sync --locked --no-dev --no-install-project --no-cache

RUN useradd --create-home --uid 10001 dialogos \
    && install -d -o dialogos -g dialogos /home/dialogos/.cache
USER dialogos

# Cache public model files in the image. Runtime processes still load them lazily.
COPY app/embeddings.py app/budget.py app/config.py app/tracing.py app/
RUN python -c "from app.budget import tokenizer; from app.embeddings import _model; tokenizer(); _model()"
ENV HF_HUB_OFFLINE=1
COPY app/ app/

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
    CMD ["python", "-c", "import json, sys, urllib.request as u; sys.exit(not json.load(u.urlopen('http://127.0.0.1:8000/ready', timeout=3))['ready'])"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
