"""Limites determinísticos de upload e extração multimodal (zero dependências externas).

Mantido separado de `extractors.py` para permitir importação em ambientes leves
(ex.: CI sem `pymupdf`, `whisper`, `pytesseract` ou `Pillow`).
"""

from __future__ import annotations


class ExtractionValidationError(ValueError):
    """Erro determinístico de validação de arquivo/conteúdo (mapeado para HTTP 422)."""


# Limites realistas por tipo de arquivo (compatíveis com teto de 4,5 MB da Vercel Hobby)
MAX_UPLOAD_BYTES_BY_EXT: dict[str, int] = {
    ".txt": 1 * 1024 * 1024,
    ".docx": 3 * 1024 * 1024,
    ".pdf": 4 * 1024 * 1024,
    ".png": 4 * 1024 * 1024,
    ".jpg": 4 * 1024 * 1024,
    ".jpeg": 4 * 1024 * 1024,
    ".ogg": 4 * 1024 * 1024,
    ".mp3": 4 * 1024 * 1024,
    ".wav": 4 * 1024 * 1024,
    ".webm": 4 * 1024 * 1024,
    ".m4a": 4 * 1024 * 1024,
}

MAX_CHARS_BY_EXT: dict[str, int] = {
    ".txt": 60_000,
    ".docx": 80_000,
    ".pdf": 100_000,
    ".png": 20_000,
    ".jpg": 20_000,
    ".jpeg": 20_000,
    ".ogg": 15_000,
    ".mp3": 15_000,
    ".wav": 15_000,
    ".webm": 15_000,
    ".m4a": 15_000,
}

MAX_CHUNKS_BY_EXT: dict[str, int] = {
    ".txt": 150,
    ".docx": 150,
    ".pdf": 200,
    ".png": 60,
    ".jpg": 60,
    ".jpeg": 60,
    ".ogg": 60,
    ".mp3": 60,
    ".wav": 60,
    ".webm": 60,
    ".m4a": 60,
}

MAX_PRIVATE_DOCUMENTS = 10
MAX_PRIVATE_CHUNKS = 500

MAX_PDF_PAGES = 25
MAX_PDF_OCR_PAGES = 10

MAX_IMAGE_PIXELS = 16_000_000
MAX_IMAGE_SIDE = 4500
MAX_IMAGE_UPSCALED_SIDE = 3200

MIN_AUDIO_SECONDS = 0.8
MAX_AUDIO_SECONDS = 120.0

MAX_DOCX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
MAX_DOCX_COMPRESSION_RATIO = 20.0
