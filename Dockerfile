# Vezo Backend API (FastAPI + RAG Multimodal + Motor Determinístico)
# Runtime obrigatório: Python 3.11.x (conforme pyproject.toml e docs/MEMORY.md)

FROM python:3.11-slim

ARG GIT_SHA=dev

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/.cache/huggingface \
    XDG_CACHE_HOME=/app/.cache \
    VEZO_OCR_MODEL_DIR=/app/.cache/rapidocr \
    VEZO_DB_PATH=/data/vezo.db \
    VEZO_GIT_SHA=${GIT_SHA} \
    PORT=8000

WORKDIR /app

# Dependência de sistema para transcrição de áudio (FFmpeg para Whisper)
# OCR de imagens usa RapidOCR (ONNX Runtime + modelo latin), sem Tesseract no sistema
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Instala PyTorch CPU-only antes de sentence-transformers/whisper para imagem enxuta
RUN python -m pip install --upgrade pip && \
    python -m pip install --index-url https://download.pytorch.org/whl/cpu torch

COPY requirements.txt pyproject.toml ./
RUN python -m pip install -r requirements.txt \
    "fastapi>=0.110.0" \
    "uvicorn[standard]>=0.28.0" \
    "pydantic>=2.6.0" \
    "python-multipart>=0.0.9" \
    "mlflow>=2.11.0"

COPY src ./src
COPY scripts ./scripts
COPY data/samples ./data/samples

# Usuário não-root (UID 1000 — compatível com Hugging Face Spaces Docker SDK)
# e diretórios graváveis para SQLite (/data) e caches de modelos (HF + Whisper)
RUN useradd -m -u 1000 --shell /bin/bash vezo && \
    mkdir -p /data /app/.cache/huggingface /app/.cache/whisper /app/.cache/rapidocr && \
    chown -R vezo:vezo /app /data

USER vezo

# Pré-baixa embeddings multilíngues, Cross-Encoder (reranker), Whisper tiny e RapidOCR latin
# no build para evitar timeout no 1º acesso (ex.: proxy da Vercel). Em builds locais rápidos,
# use `--build-arg PRELOAD_MODELS=false`.
ARG PRELOAD_MODELS=true
RUN if [ "$PRELOAD_MODELS" = "true" ]; then \
      python -c "from sentence_transformers import CrossEncoder, SentenceTransformer; SentenceTransformer('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'); CrossEncoder('cross-encoder/mmarco-mMiniLMv2-L12-H384-v1', device='cpu'); import whisper; whisper.load_model('tiny'); from src.data_pipeline.extractors import preaquecer_motor_ocr; preaquecer_motor_ocr()"; \
    fi

EXPOSE 8000 8080

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=5 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/health', timeout=3)"

CMD ["sh", "-c", "uvicorn src.api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
