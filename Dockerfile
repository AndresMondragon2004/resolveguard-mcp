# Single-Container Production Image: FastAPI Orchestrator + Mounted SafePG-MCP
# Designed for $0 free-tier cloud hosting (Render Free 512MB / Koyeb / HF Spaces)
# with zero double cold-start latency between FastAPI and SafePG-MCP.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

WORKDIR /app

# Create non-root user for hardened container execution
RUN useradd --create-home --shell /bin/bash appuser

COPY pyproject.toml README.md ./
COPY backend ./backend
COPY mcp_server ./mcp_server
COPY db ./db
COPY data ./data

RUN pip install --upgrade pip && \
    pip install ".[app]" && \
    chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=3)" || exit 1

CMD ["sh", "-c", "uvicorn backend.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
