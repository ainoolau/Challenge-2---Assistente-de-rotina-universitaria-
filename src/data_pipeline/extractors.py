# Bibliotecas padrão do Python
from __future__ import annotations

import os
import re
import unicodedata
import zipfile
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any

# Bibliotecas externas
import numpy as np
import pymupdf
import pytesseract
import whisper
from docx import Document
from dotenv import load_dotenv
from PIL import Image, ImageOps, UnidentifiedImageError

# Carrega as configurações do arquivo .env
RAIZ = Path(__file__).resolve().parents[2]
load_dotenv(RAIZ / ".env")

# Configura o caminho do Tesseract
caminho_tesseract = os.getenv("TESSERACT_CMD")

if caminho_tesseract:
    pytesseract.pytesseract.tesseract_cmd = caminho_tesseract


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
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

MIN_AUDIO_SECONDS = 0.8
MAX_AUDIO_SECONDS = 120.0

MAX_DOCX_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
MAX_DOCX_COMPRESSION_RATIO = 20.0

_VALID_OCR_TOKEN_RE = re.compile(
    r"(?:[A-Za-zÀ-ÖØ-öø-ÿ]{3,}|\d{1,2}[:/hH]\d{2}|\d{1,2}/\d{1,2})"
)
_REAL_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]{2,}")

# Alucinações conhecidas do Whisper tiny em silêncio ou chiado (normalizadas)
_WHISPER_HALLUCINATIONS: frozenset[str] = frozenset(
    {
        "obrigado",
        "obrigada",
        "muito obrigado",
        "muito obrigada",
        "obrigado por assistir",
        "obrigada por assistir",
        "muito obrigado por assistir",
        "obrigado por assistir ao video",
        "inscreva se",
        "inscreva se no canal",
        "curta e compartilhe",
        "deixe seu like",
        "ate o proximo video",
        "legendas pela comunidade amara org",
        "legendado por",
        "amara org",
        "musica",
        "aplausos",
        "silencio",
        "thank you",
        "thank you for watching",
        "thanks for watching",
        "subtitles by the amara org community",
        "tchau",
        "ate mais",
    }
)


def _normalize_phrase(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^a-z0-9]+", " ", ascii_only).strip()
    return cleaned


def _is_degenerate_repetition(text: str) -> bool:
    """Detecta loops típicos do Whisper (mesma palavra/frase repetida >= 4x)."""
    words = _normalize_phrase(text).split()
    if len(words) < 6:
        return False
    # Checa repetição consecutiva de unigramas ou bigramas
    for n in (1, 2, 3):
        if len(words) < n * 4:
            continue
        run = 1
        for i in range(n, len(words) - n + 1, n):
            if words[i : i + n] == words[i - n : i]:
                run += 1
                if run >= 4:
                    return True
            else:
                run = 1
    return False


def _ocr_com_metricas(
    imagem_preparada: Image.Image, config: str
) -> tuple[str, int, int, float, float]:
    """Executa Tesseract com image_to_data e calcula métricas de legibilidade."""
    data = pytesseract.image_to_data(
        imagem_preparada,
        lang="por",
        config=config,
        output_type=pytesseract.Output.DICT,
    )
    n_items = len(data.get("text", []))
    lines: dict[tuple[int, int, int], list[str]] = {}
    valid_confs: list[float] = []
    valid_words = 0

    for idx in range(n_items):
        token = str(data["text"][idx] or "").strip()
        if not token:
            continue
        try:
            conf = float(data["conf"][idx])
        except (TypeError, ValueError):
            continue
        if conf < 0:
            continue
        if conf >= 30:
            key = (
                int(data["block_num"][idx]),
                int(data["par_num"][idx]),
                int(data["line_num"][idx]),
            )
            lines.setdefault(key, []).append(token)
        if conf >= 45 and _VALID_OCR_TOKEN_RE.search(token):
            valid_words += 1
            valid_confs.append(conf)

    reconstructed = "\n".join(
        " ".join(tokens) for _, tokens in sorted(lines.items()) if tokens
    ).strip()
    no_spaces = "".join(reconstructed.split())
    alnum_chars = sum(1 for ch in no_spaces if ch.isalnum())
    alnum_ratio = (alnum_chars / len(no_spaces)) if no_spaces else 0.0
    mean_conf = (sum(valid_confs) / len(valid_confs)) if valid_confs else 0.0
    return reconstructed, valid_words, alnum_chars, mean_conf, alnum_ratio


def _ocr_passa_gate(
    valid_words: int, alnum_chars: int, mean_conf: float, alnum_ratio: float
) -> bool:
    return (
        valid_words >= 4
        and alnum_chars >= 20
        and mean_conf >= 50.0
        and alnum_ratio >= 0.55
    )


def extrair_texto_imagem(caminho_imagem: str) -> str:
    """
    Extrai o texto de uma imagem usando Tesseract OCR em português,
    com proteção anti-OOM e gate determinístico de legibilidade (rejeita
    fotos aleatórias sem texto real).
    """
    caminho = Path(caminho_imagem)

    if not caminho.is_file():
        raise FileNotFoundError(f"Imagem não encontrada: {caminho}")

    try:
        with Image.open(caminho) as imagem:
            largura, altura = imagem.size
            if largura <= 0 or altura <= 0:
                raise ExtractionValidationError("Imagem inválida ou vazia.")
            if (
                largura * altura > MAX_IMAGE_PIXELS
                or max(largura, altura) > MAX_IMAGE_SIDE
            ):
                raise ExtractionValidationError(
                    "A imagem tem resolução muito alta (máximo 16 MP ou 4500 px de lado). "
                    "Envie um print ou uma foto redimensionada."
                )
            cinza = imagem.convert("L")
    except Image.DecompressionBombError as exc:
        raise ExtractionValidationError(
            "A imagem tem resolução acima do limite permitido (16 MP)."
        ) from exc
    except UnidentifiedImageError as exc:
        raise ExtractionValidationError(
            "Arquivo de imagem inválido ou corrompido. Envie PNG ou JPG."
        ) from exc

    maior_lado = max(largura, altura)
    if maior_lado < 1400:
        escala = min(3, max(1, MAX_IMAGE_UPSCALED_SIDE // maior_lado))
    elif maior_lado < 2000:
        escala = min(2, max(1, MAX_IMAGE_UPSCALED_SIDE // maior_lado))
    else:
        escala = 1
    if escala > 1:
        cinza = cinza.resize(
            (largura * escala, altura * escala),
            Image.Resampling.LANCZOS,
        )
    preparada = ImageOps.autocontrast(cinza)

    texto, valid_words, alnum_chars, mean_conf, alnum_ratio = _ocr_com_metricas(
        preparada, "--psm 3"
    )
    if not _ocr_passa_gate(valid_words, alnum_chars, mean_conf, alnum_ratio):
        texto_fb, vw_fb, ac_fb, mc_fb, ar_fb = _ocr_com_metricas(preparada, "--psm 6")
        if _ocr_passa_gate(vw_fb, ac_fb, mc_fb, ar_fb):
            texto = texto_fb
        else:
            raise ExtractionValidationError(
                "Não encontramos texto legível nesta imagem. "
                "Envie um print ou foto nítida de uma grade, edital ou aviso."
            )

    if len(texto) > MAX_CHARS_BY_EXT[".png"]:
        raise ExtractionValidationError(
            "O texto extraído da imagem excede o limite permitido por arquivo."
        )
    return texto


# TRANSCRIÇÃO DE ÁUDIOS


@lru_cache(maxsize=1)  # permite reutilizar o modelo Whisper já carregado
def carregar_modelo_whisper():
    """Carrega o modelo Whisper tiny uma única vez."""
    return whisper.load_model("tiny")


def _formatar_tempo(segundos: float) -> str:
    """Formata segundos em MM:SS para metadados de localização de áudio."""
    total = max(0, int(segundos))
    minutos, resto = divmod(total, 60)
    return f"{minutos:02d}:{resto:02d}"


def _validar_audio_pcm(audio: np.ndarray) -> None:
    """Gate acústico fail-fast antes do Whisper (duração + silêncio/energia)."""
    sample_rate = 16_000
    duracao = float(len(audio)) / sample_rate
    if duracao < MIN_AUDIO_SECONDS:
        raise ExtractionValidationError(
            "O áudio é curto demais (menos de 1 segundo). "
            "Grave novamente falando perto do microfone."
        )
    if duracao > MAX_AUDIO_SECONDS:
        raise ExtractionValidationError(
            "O áudio ultrapassa o limite de 2 minutos. Envie uma gravação mais curta."
        )

    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    rms = (
        float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
        if len(audio)
        else 0.0
    )

    frame_len = 800  # 50 ms em 16 kHz
    n_frames = len(audio) // frame_len
    if n_frames > 0:
        frames = audio[: n_frames * frame_len].reshape(n_frames, frame_len)
        frame_rms = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))
        active_ratio = float(np.mean(frame_rms > 0.008))
    else:
        active_ratio = 1.0 if rms > 0.008 else 0.0

    if peak < 0.015 or rms < 0.003 or active_ratio < 0.03:
        raise ExtractionValidationError(
            "Não identificamos fala clara neste áudio. "
            "Grave novamente mais perto do microfone em local silencioso."
        )


def transcrever_audio_com_tempos(caminho_audio: str) -> list[tuple[str, str]]:
    """Transcreve áudio preservando faixas de tempo (MM:SS-MM:SS) com gate anti-silêncio."""
    caminho = Path(caminho_audio)

    if not caminho.is_file():
        raise FileNotFoundError(f"Áudio não encontrado: {caminho}")

    formatos_permitidos = {".ogg", ".mp3", ".wav", ".webm", ".m4a"}

    if caminho.suffix.lower() not in formatos_permitidos:
        raise ValueError(f"Formato não suportado: {caminho.suffix}")

    try:
        audio = whisper.audio.load_audio(str(caminho))
    except Exception as exc:
        raise ExtractionValidationError(
            "Não foi possível ler este arquivo de áudio. "
            "Envie uma gravação válida em MP3, OGG, WAV, M4A ou WEBM."
        ) from exc

    _validar_audio_pcm(audio)

    modelo = carregar_modelo_whisper()
    resultado = modelo.transcribe(
        audio,
        language="pt",
        fp16=False,
        condition_on_previous_text=False,
        no_speech_threshold=0.6,
        compression_ratio_threshold=2.4,
        logprob_threshold=-1.0,
    )

    segmentos = resultado.get("segments") or []
    saida: list[tuple[str, str]] = []
    for seg in segmentos:
        texto = str(seg.get("text", "")).strip()
        if not texto:
            continue
        no_speech = float(seg.get("no_speech_prob", 0.0) or 0.0)
        avg_logprob = float(seg.get("avg_logprob", 0.0) or 0.0)
        comp_ratio = float(seg.get("compression_ratio", 0.0) or 0.0)
        if no_speech >= 0.65 or avg_logprob < -1.15 or comp_ratio > 2.4:
            continue
        normalizado = _normalize_phrase(texto)
        if not normalizado or normalizado in _WHISPER_HALLUCINATIONS:
            continue
        if _is_degenerate_repetition(texto):
            continue
        inicio = _formatar_tempo(float(seg.get("start", 0.0)))
        fim = _formatar_tempo(float(seg.get("end", 0.0)))
        saida.append((f"{inicio}-{fim}", texto))

    texto_agregado = " ".join(t for _, t in saida).strip()
    if not texto_agregado:
        raise ExtractionValidationError(
            "Não identificamos fala clara neste áudio. "
            "Grave novamente mais perto do microfone em local silencioso."
        )

    palavras = _REAL_WORD_RE.findall(texto_agregado)
    alnum_chars = sum(1 for ch in texto_agregado if ch.isalnum())
    if len(palavras) < 3 or alnum_chars < 15:
        raise ExtractionValidationError(
            "Não identificamos fala clara neste áudio. "
            "Grave novamente mais perto do microfone em local silencioso."
        )
    if len(texto_agregado) > MAX_CHARS_BY_EXT[".mp3"]:
        raise ExtractionValidationError(
            "A transcrição do áudio excede o limite permitido por arquivo."
        )

    return saida


def transcrever_audio(caminho_audio: str) -> str:
    """Transcreve arquivos OGG, MP3, WAV, WEBM e M4A em português."""
    segmentos = transcrever_audio_com_tempos(caminho_audio)
    return " ".join(texto for _, texto in segmentos).strip()


# EXTRAÇÃO DE TEXTO DE PDF


def extrair_paginas_pdf(caminho_pdf: str) -> list[tuple[str, str]]:
    """Extrai texto de PDFs digitais ou digitalizados com limites anti-DoS."""
    caminho = Path(caminho_pdf)

    if not caminho.is_file():
        raise FileNotFoundError(f"PDF não encontrado: {caminho}")

    with caminho.open("rb") as fh:
        header = fh.read(5)
    if header != b"%PDF-":
        raise ExtractionValidationError(
            "Arquivo PDF inválido ou corrompido. Envie um PDF válido."
        )

    paginas: list[tuple[str, str]] = []
    ocr_pages = 0
    total_chars = 0

    try:
        documento: Any = pymupdf.open(caminho)
    except Exception as exc:
        raise ExtractionValidationError(
            "Não foi possível abrir este arquivo PDF. Verifique se não está corrompido ou protegido por senha."
        ) from exc

    with documento:
        if len(documento) > MAX_PDF_PAGES:
            raise ExtractionValidationError(
                f"Este PDF tem {len(documento)} páginas (limite: {MAX_PDF_PAGES} páginas). "
                "Envie apenas as páginas com prazos, regras ou grade horária."
            )

        for numero, pagina in enumerate(documento, start=1):
            texto = pagina.get_text("text").strip()

            # Se não há texto digital, usamos OCR na página (com limite anti-DoS).
            if not texto:
                ocr_pages += 1
                if ocr_pages > MAX_PDF_OCR_PAGES:
                    raise ExtractionValidationError(
                        f"Este PDF digitalizado tem mais de {MAX_PDF_OCR_PAGES} páginas sem texto selecionável. "
                        "Envie um recorte menor (até 10 páginas escaneadas)."
                    )
                rect = pagina.rect
                max_dim = max(rect.width, rect.height, 1.0)
                scale = min(2.0, 2400.0 / max_dim)
                pixmap = pagina.get_pixmap(
                    matrix=pymupdf.Matrix(scale, scale), alpha=False
                )
                imagem = Image.open(BytesIO(pixmap.tobytes("png")))
                texto = pytesseract.image_to_string(
                    imagem, lang="por", config="--psm 6"
                ).strip()

            if texto:
                total_chars += len(texto)
                if total_chars > MAX_CHARS_BY_EXT[".pdf"]:
                    raise ExtractionValidationError(
                        "Este PDF contém texto acima do limite suportado. "
                        "Envie apenas as páginas relevantes (prazos, regras ou grade)."
                    )
                paginas.append((f"p. {numero}", texto))

    if not paginas:
        raise ExtractionValidationError(
            "Não foi possível extrair texto legível deste PDF."
        )

    return paginas


def extrair_texto_pdf(caminho_pdf: str) -> str:
    """Extrai texto de PDFs digitais ou digitalizados."""
    return "\n\n".join(texto for _, texto in extrair_paginas_pdf(caminho_pdf))


# EXTRAÇÃO DE TEXTO DE WORD


def extrair_texto_word(caminho_word: str) -> str:
    """Extrai texto de arquivos Word .docx com proteção anti-ZIP bomb."""
    caminho = Path(caminho_word)

    if not caminho.is_file():
        raise FileNotFoundError(f"Word não encontrado: {caminho}")

    compressed_size = max(1, caminho.stat().st_size)
    try:
        with zipfile.ZipFile(caminho, "r") as zf:
            total_uncompressed = sum(info.file_size for info in zf.infolist())
    except zipfile.BadZipFile as exc:
        raise ExtractionValidationError("Arquivo DOCX inválido ou corrompido.") from exc

    if (
        total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES
        or (total_uncompressed / compressed_size) > MAX_DOCX_COMPRESSION_RATIO
    ):
        raise ExtractionValidationError(
            "Arquivo DOCX grande demais ao descompactar. Envie uma versão mais enxuta."
        )

    try:
        documento = Document(str(caminho))
    except Exception as exc:
        raise ExtractionValidationError(
            "Não foi possível ler este arquivo DOCX."
        ) from exc

    textos: list[str] = []

    # Extrai parágrafos
    for paragrafo in documento.paragraphs:
        if paragrafo.text.strip():
            textos.append(paragrafo.text.strip())

    # Extrai conteúdo das tabelas
    for tabela in documento.tables:
        for linha in tabela.rows:
            celulas = [celula.text.strip() for celula in linha.cells]

            if any(celulas):
                textos.append(" | ".join(celulas))

    resultado = "\n".join(textos).strip()
    if not resultado:
        raise ExtractionValidationError("O arquivo DOCX não contém texto legível.")
    if len(resultado) > MAX_CHARS_BY_EXT[".docx"]:
        raise ExtractionValidationError(
            "Este documento Word excede o limite de texto suportado. "
            "Envie apenas os trechos necessários."
        )
    return resultado
