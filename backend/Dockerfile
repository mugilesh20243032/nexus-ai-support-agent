# Build context: the repository root (so the knowledge base in data/ can be copied).
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 LITELLM_LOCAL_MODEL_COST_MAP=True FASTEMBED_CACHE=/models/fastembed KB_DIR=/data/knowledge_base

WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
# dev group included so `docker compose run --rm api pytest` works against the same image CI builds
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-project --group dev

# bake the embedding model into the image: no download at runtime, works offline
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/models/fastembed')"

COPY backend/ ./
COPY data/ /data/
RUN useradd -m -u 10001 app && chown -R app /app /models
USER app

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=4s --start-period=40s --retries=6 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3).status == 200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
