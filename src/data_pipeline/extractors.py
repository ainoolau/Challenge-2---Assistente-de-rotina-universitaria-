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
import whisper
from docx import Document
from dotenv import load_dotenv
from PIL import Image, ImageOps, UnidentifiedImageError

from .limits import (
    MAX_AUDIO_SECONDS,
    MAX_CHARS_BY_EXT,
    MAX_CHUNKS_BY_EXT,
    MAX_DOCX_COMPRESSION_RATIO,
    MAX_DOCX_UNCOMPRESSED_BYTES,
    MAX_IMAGE_PIXELS,
    MAX_IMAGE_SIDE,
    MAX_IMAGE_UPSCALED_SIDE,
    MAX_PDF_OCR_PAGES,
    MAX_PDF_PAGES,
    MAX_PRIVATE_CHUNKS,
    MAX_PRIVATE_DOCUMENTS,
    MAX_UPLOAD_BYTES_BY_EXT,
    MIN_AUDIO_SECONDS,
    ExtractionValidationError,
)
from .ocr_layout import (
    MIN_OCR_BOX_SCORE,
    VALID_OCR_TOKEN_RE,
    OCRBox,
    extrair_texto_de_caixas_ocr,
)

__all__ = [
    "ExtractionValidationError",
    "MAX_AUDIO_SECONDS",
    "MAX_CHARS_BY_EXT",
    "MAX_CHUNKS_BY_EXT",
    "MAX_DOCX_COMPRESSION_RATIO",
    "MAX_DOCX_UNCOMPRESSED_BYTES",
    "MAX_IMAGE_PIXELS",
    "MAX_IMAGE_SIDE",
    "MAX_IMAGE_UPSCALED_SIDE",
    "MAX_PDF_OCR_PAGES",
    "MAX_PDF_PAGES",
    "MAX_PRIVATE_CHUNKS",
    "MAX_PRIVATE_DOCUMENTS",
    "MAX_UPLOAD_BYTES_BY_EXT",
    "MIN_AUDIO_SECONDS",
    "carregar_modelo_whisper",
    "carregar_motor_ocr",
    "extrair_paginas_pdf",
    "extrair_texto_imagem",
    "extrair_texto_pdf",
    "extrair_texto_word",
    "preaquecer_motor_ocr",
    "transcrever_audio",
    "transcrever_audio_com_tempos",
]

# Carrega as configurações do arquivo .env
RAIZ = Path(__file__).resolve().parents[2]
load_dotenv(RAIZ / ".env")

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

_MAX_OCR_INFERENCE_SIDE = 2400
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


@lru_cache(maxsize=1)
def carregar_motor_ocr() -> Any:
    """Carrega RapidOCR (ONNX Runtime + modelo latin PP-OCRv5) uma única vez."""
    from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR

    params: dict[str, Any] = {
        "Global.log_level": "warning",
        "Det.engine_type": EngineType.ONNXRUNTIME,
        "Rec.engine_type": EngineType.ONNXRUNTIME,
        "Cls.engine_type": EngineType.ONNXRUNTIME,
        "Rec.lang_type": LangRec.LATIN,
        "Rec.ocr_version": OCRVersion.PPOCRV5,
        "Rec.model_type": ModelType.MOBILE,
    }
    model_dir = os.getenv("VEZO_OCR_MODEL_DIR", "").strip()
    if model_dir:
        params["Global.model_root_dir"] = model_dir
    return RapidOCR(params=params)


def preaquecer_motor_ocr() -> None:
    """Garante carga e cache local dos 3 modelos ONNX (det, cls e rec latin)."""
    from PIL import ImageDraw

    motor = carregar_motor_ocr()
    img = Image.new("RGB", (220, 64), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((20, 22), "Vezo 2026", fill=(0, 0, 0))
    motor(np.asarray(img))


def _executar_ocr_rapidocr(imagem_rgb: Image.Image) -> str:
    """Executa RapidOCR (latin) + reconstrução geométrica (x, y) + gate anti-ruído."""
    prep = imagem_rgb
    largura, altura = prep.size
    maior_lado = max(largura, altura)
    if maior_lado > _MAX_OCR_INFERENCE_SIDE:
        escala = _MAX_OCR_INFERENCE_SIDE / float(maior_lado)
        prep = prep.resize(
            (max(1, int(round(largura * escala))), max(1, int(round(altura * escala)))),
            Image.Resampling.LANCZOS,
        )

    motor = carregar_motor_ocr()
    res = motor(np.asarray(prep))
    raw_boxes = getattr(res, "boxes", None)
    raw_txts = getattr(res, "txts", None)
    raw_scores = getattr(res, "scores", None)

    caixas: list[OCRBox] = []
    if raw_boxes is not None and raw_txts is not None and raw_scores is not None:
        for pts, txt, score in zip(raw_boxes, raw_txts, raw_scores, strict=False):
            cleaned = " ".join(str(txt or "").split()).strip()
            if not cleaned:
                continue
            xs = [float(p[0]) for p in pts]
            ys = [float(p[1]) for p in pts]
            caixas.append(
                OCRBox(
                    x0=min(xs),
                    y0=min(ys),
                    x1=max(xs),
                    y1=max(ys),
                    text=cleaned,
                    score=float(score),
                )
            )

    return extrair_texto_de_caixas_ocr(caixas, prep.width)


def _agrupar_indices_contiguos(indices: np.ndarray, tolerancia: int = 3) -> list[int]:
    """Agrupa coordenadas adjacentes de uma mesma linha de borda e retorna o centro."""
    if len(indices) == 0:
        return []
    grupos: list[list[int]] = [[int(indices[0])]]
    for raw in indices[1:]:
        val = int(raw)
        if val - grupos[-1][-1] <= tolerancia:
            grupos[-1].append(val)
        else:
            grupos.append([val])
    return [int(round(sum(g) / len(g))) for g in grupos]


def _normalizar_celula_ocr(celula_cinza: Image.Image) -> Image.Image | None:
    """Prepara uma célula recortada (inclusive com fundo colorido/sombreado) para OCR."""
    arr = np.asarray(celula_cinza, dtype=np.float32)
    if arr.size == 0 or arr.shape[0] < 6 or arr.shape[1] < 6:
        return None

    # Fundo estimado pelo percentil 80 (funciona em fundos brancos, cinzas ou lilás).
    bg = float(np.percentile(arr, 80))
    dark_mask = arr < (bg - 28.0)
    dark_ratio = float(np.mean(dark_mask))
    if dark_ratio < 0.0025:
        return None

    # Estica o contraste levando o fundo para branco (255) e o texto para preto (0).
    low = float(np.percentile(arr, 2))
    high = max(bg, low + 20.0)
    norm = np.clip((arr - low) * (255.0 / (high - low)), 0.0, 255.0).astype(np.uint8)
    img = Image.fromarray(norm, mode="L")

    # Upscale de células pequenas para melhorar reconhecimento de fontes finas/maiúsculas.
    w, h = img.size
    if h < 90 or w < 120:
        scale = min(3, max(2, int(round(90 / max(1, h)))))
        img = img.resize((w * scale, h * scale), Image.Resampling.LANCZOS)

    # Borda branca generosa evita cortes em caracteres próximos às arestas da célula.
    return ImageOps.expand(img, border=12, fill=255)


def _extrair_tabelas_grade_imagem(imagem_cinza: Image.Image) -> str | None:
    """Detecta grades/tabelas retangulares com bordas e executa OCR célula a célula.

    Reconstrói a estrutura em Markdown tabular (`| col1 | col2 | ... |`) preservando
    exatamente o vínculo entre cabeçalhos (dias/datas), linhas (turnos/horários) e
    conteúdo das células. Retorna `None` se a imagem não for uma grade tabular clara.
    """
    arr = np.asarray(imagem_cinza, dtype=np.uint8)
    altura, largura = arr.shape
    if altura < 60 or largura < 120:
        return None

    # Pixels de linhas de borda são significativamente mais escuros que o fundo.
    escuros = arr < 145
    h_ratio = escuros.mean(axis=1)
    y_linhas = _agrupar_indices_contiguos(np.where(h_ratio >= 0.45)[0], tolerancia=4)
    if len(y_linhas) < 3:
        return None

    # Agrupa linhas horizontais em sub-tabelas (ex.: 5 semanas empilhadas separadas por espaço branco).
    blocos_y: list[list[int]] = [[y_linhas[0]]]
    for y_prev, y_curr in zip(y_linhas, y_linhas[1:], strict=False):
        if y_curr - y_prev < 10:
            continue
        faixa = escuros[y_prev + 2 : max(y_prev + 3, y_curr - 2), :]
        if faixa.size == 0:
            continue
        v_conectores = faixa.mean(axis=0) >= 0.72
        x_conectores = _agrupar_indices_contiguos(
            np.where(v_conectores)[0], tolerancia=4
        )
        # Se há >= 2 divisórias verticais ligando y_prev a y_curr, pertencem à mesma tabela.
        if len(x_conectores) >= 2:
            blocos_y[-1].append(y_curr)
        else:
            blocos_y.append([y_curr])

    tabelas_validas: list[tuple[list[int], list[int]]] = []
    total_celulas = 0
    for ys in blocos_y:
        if len(ys) < 3:
            continue
        y0, y1 = ys[0], ys[-1]
        if y1 - y0 < 30:
            continue
        regiao = escuros[y0 : y1 + 1, :]
        v_ratio = regiao.mean(axis=0)
        xs = _agrupar_indices_contiguos(np.where(v_ratio >= 0.60)[0], tolerancia=4)
        # Filtra colunas muito estreitas (artefatos de borda dupla).
        xs_filtrados: list[int] = []
        for x in xs:
            if not xs_filtrados or x - xs_filtrados[-1] >= 18:
                xs_filtrados.append(x)
        n_linhas = len(ys) - 1
        n_cols = len(xs_filtrados) - 1
        if n_linhas >= 2 and n_cols >= 3:
            total_celulas += n_linhas * n_cols
            tabelas_validas.append((ys, xs_filtrados))

    if not tabelas_validas or total_celulas > 260:
        return None

    # Garante que a grade com bordas represente parte substancial da imagem
    # (evita capturar apenas um card/widget de dashboard e descartar o restante da tela).
    area_tabelas = sum(
        (ys[-1] - ys[0]) * (xs[-1] - xs[0]) for ys, xs in tabelas_validas
    )
    if (area_tabelas / float(largura * altura)) < 0.35:
        return None

    # Prepara todos os recortes antes de montar uma folha de contato com margens brancas
    # generosas, permitindo 1 única inferência RapidOCR (20-30x mais rápido que célula a célula).
    celulas_preparadas: list[tuple[int, int, int, Image.Image]] = []
    estruturas: list[list[list[str]]] = []
    for t_idx, (ys, xs) in enumerate(tabelas_validas):
        grid: list[list[str]] = []
        for r in range(len(ys) - 1):
            y0, y1 = ys[r], ys[r + 1]
            if y1 - y0 < 10:
                continue
            r_idx = len(grid)
            linha_vazia = [""] * (len(xs) - 1)
            grid.append(linha_vazia)
            for c in range(len(xs) - 1):
                x0, x1 = xs[c], xs[c + 1]
                pad_x = min(4, max(2, (x1 - x0) // 20))
                pad_y = min(4, max(2, (y1 - y0) // 20))
                crop = imagem_cinza.crop(
                    (x0 + pad_x, y0 + pad_y, x1 - pad_x, y1 - pad_y)
                )
                prep = _normalizar_celula_ocr(crop)
                if prep is not None:
                    celulas_preparadas.append((t_idx, r_idx, c, prep))
        estruturas.append(grid)

    if not celulas_preparadas:
        return None

    motor = carregar_motor_ocr()
    gutter = 40
    max_canvas_w = 1800
    max_canvas_h = 1800

    # Empacota células em lotes (normalmente 1 único canvas) mantendo separação total.
    batches: list[
        tuple[int, int, list[tuple[int, int, int, int, int, int, int, Image.Image]]]
    ] = []
    cur_items: list[tuple[int, int, int, int, int, int, int, Image.Image]] = []
    cur_x = gutter
    cur_y = gutter
    row_h = 0
    used_w = gutter

    for t_idx, r_idx, c_idx, prep in celulas_preparadas:
        cw, ch = prep.size
        if cur_x > gutter and (cur_x + cw + gutter) > max_canvas_w:
            cur_x = gutter
            cur_y += row_h + gutter
            row_h = 0
        if cur_items and (cur_y + ch + gutter) > max_canvas_h:
            batches.append((used_w, cur_y + row_h + gutter, cur_items))
            cur_items = []
            cur_x = gutter
            cur_y = gutter
            row_h = 0
            used_w = gutter
        cur_items.append(
            (t_idx, r_idx, c_idx, cur_x, cur_y, cur_x + cw, cur_y + ch, prep)
        )
        cur_x += cw + gutter
        used_w = max(used_w, cur_x)
        row_h = max(row_h, ch)
    if cur_items:
        batches.append((used_w, cur_y + row_h + gutter, cur_items))

    celula_linhas: dict[tuple[int, int, int], list[tuple[float, float, str]]] = {}
    for canvas_w, canvas_h, slots in batches:
        canvas = Image.new("RGB", (canvas_w, canvas_h), color=(255, 255, 255))
        for _, _, _, sx0, sy0, _, _, prep in slots:
            canvas.paste(prep.convert("RGB"), (sx0, sy0))

        res = motor(np.asarray(canvas))
        raw_boxes = getattr(res, "boxes", None)
        raw_txts = getattr(res, "txts", None)
        raw_scores = getattr(res, "scores", None)
        if raw_boxes is None or raw_txts is None or raw_scores is None:
            continue

        for pts, txt, score in zip(raw_boxes, raw_txts, raw_scores, strict=False):
            cleaned = " ".join(str(txt or "").split()).replace("|", "/").strip()
            if not cleaned or float(score) < MIN_OCR_BOX_SCORE:
                continue
            xs_b = [float(p[0]) for p in pts]
            ys_b = [float(p[1]) for p in pts]
            xc = (min(xs_b) + max(xs_b)) / 2.0
            yc = (min(ys_b) + max(ys_b)) / 2.0
            for t_idx, r_idx, c_idx, sx0, sy0, sx1, sy1, _ in slots:
                if (sx0 - 10) <= xc <= (sx1 + 10) and (sy0 - 10) <= yc <= (sy1 + 10):
                    celula_linhas.setdefault((t_idx, r_idx, c_idx), []).append(
                        (min(ys_b) - sy0, min(xs_b) - sx0, cleaned)
                    )
                    break

    tokens_validos = 0
    for (t_idx, r_idx, c_idx), itens in celula_linhas.items():
        itens.sort(key=lambda item: (item[0], item[1]))
        linhas_cel: list[list[tuple[float, float, str]]] = []
        for item in itens:
            if linhas_cel and abs(item[0] - linhas_cel[-1][0][0]) <= 14.0:
                linhas_cel[-1].append(item)
            else:
                linhas_cel.append([item])
        partes_cel = [
            " ".join(t for _, _, t in sorted(ln, key=lambda x: x[1]))
            for ln in linhas_cel
        ]
        valor = " / ".join(p for p in partes_cel if p)
        estruturas[t_idx][r_idx][c_idx] = valor
        if VALID_OCR_TOKEN_RE.search(valor):
            tokens_validos += 1

    blocos_estruturados: list[str] = []
    for t_idx, grid in enumerate(estruturas):
        linhas_nao_vazias = [linha for linha in grid if any(linha)]
        if len(linhas_nao_vazias) < 2:
            continue
        headers = linhas_nao_vazias[0]
        corpo = linhas_nao_vazias[1:]
        titulo_bloco = headers[0].strip() if headers else ""
        cabecalho_bloco = (
            f"[Grade {t_idx + 1} — {titulo_bloco}]"
            if titulo_bloco
            else f"[Grade {t_idx + 1}]"
        )
        itens_bloco: list[str] = [cabecalho_bloco]
        n_cols = len(headers)
        for c in range(1, n_cols):
            col_hdr = headers[c].strip()
            for linha in corpo:
                val = linha[c].strip() if c < len(linha) else ""
                if not val:
                    continue
                row_lbl = linha[0].strip() if linha else ""
                if col_hdr and row_lbl:
                    itens_bloco.append(f"- {col_hdr} | {row_lbl}: {val}")
                elif col_hdr:
                    itens_bloco.append(f"- {col_hdr}: {val}")
                elif row_lbl:
                    itens_bloco.append(f"- {row_lbl}: {val}")
                else:
                    itens_bloco.append(f"- {val}")
        if len(itens_bloco) >= 2:
            blocos_estruturados.append("\n".join(itens_bloco))

    if not blocos_estruturados or tokens_validos < 10:
        return None
    resultado = "\n\n".join(blocos_estruturados).strip()
    no_spaces = "".join(resultado.split())
    alnum_chars = sum(1 for ch in no_spaces if ch.isalnum())
    if alnum_chars < 20:
        return None
    return resultado


def extrair_texto_imagem(caminho_imagem: str) -> str:
    """Extrai texto de uma imagem usando RapidOCR (ONNX latin) em modo híbrido:

    1. Recorte determinístico célula-a-célula para grades compactas com bordas pretas;
    2. Reconstrução geométrica (x, y) (cards, tabelas sem borda e linhas) nos demais casos;
    3. Proteção anti-OOM e gate determinístico anti-foto-sem-texto.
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
            rgb_original = imagem.convert("RGB")
            cinza_original = rgb_original.convert("L")
    except Image.DecompressionBombError as exc:
        raise ExtractionValidationError(
            "A imagem tem resolução acima do limite permitido (16 MP)."
        ) from exc
    except UnidentifiedImageError as exc:
        raise ExtractionValidationError(
            "Arquivo de imagem inválido ou corrompido. Envie PNG ou JPG."
        ) from exc

    # Prioriza OCR célula-a-célula quando a imagem é uma grade/escala com bordas explícitas.
    texto_tabular = _extrair_tabelas_grade_imagem(cinza_original)
    if texto_tabular is not None:
        if len(texto_tabular) > MAX_CHARS_BY_EXT[".png"]:
            raise ExtractionValidationError(
                "O texto extraído da imagem excede o limite permitido por arquivo."
            )
        return texto_tabular

    texto = _executar_ocr_rapidocr(rgb_original)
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


def _renderizar_tabela_pdf_markdown(pagina: Any, tabela: Any) -> str | None:
    """Converte uma tabela detectada pelo PyMuPDF em Markdown sem perda de espaços."""
    rows_data: list[list[str]] = []
    for row in getattr(tabela, "rows", []) or []:
        vals: list[str] = []
        for cell in getattr(row, "cells", []) or []:
            if cell is None:
                vals.append("")
            else:
                bruto = pagina.get_text("text", clip=pymupdf.Rect(cell))
                vals.append(" ".join(bruto.split()).replace("|", "/"))
        if any(vals):
            rows_data.append(vals)

    n_cols = max((len(r) for r in rows_data), default=0)
    if len(rows_data) < 2 or n_cols < 2:
        return None

    padded = [r + [""] * (n_cols - len(r)) for r in rows_data]
    keep_cols = [c for c in range(n_cols) if any(r[c] for r in padded)]
    if len(keep_cols) < 2:
        return None

    compact = [[r[c] for c in keep_cols] for r in padded]
    non_empty_cells = sum(1 for r in compact for v in r if v)
    if non_empty_cells < 3:
        return None

    md_lines = [
        "| " + " | ".join(compact[0]) + " |",
        "| " + " | ".join(["---"] * len(keep_cols)) + " |",
        *("| " + " | ".join(r) + " |" for r in compact[1:]),
    ]
    return "\n".join(md_lines)


def _extrair_texto_pagina_pdf_digital(pagina: Any) -> str:
    """Extrai texto de página PDF digital preservando tabelas em Markdown sem duplicação."""
    texto_bruto = pagina.get_text("text").strip()
    if not texto_bruto:
        return ""

    try:
        finder = pagina.find_tables()
        tabelas = list(getattr(finder, "tables", []) or [])
    except Exception:
        return texto_bruto

    tabelas_validas: list[tuple[Any, str]] = []
    for tabela in tabelas:
        bbox = getattr(tabela, "bbox", None)
        if bbox is None:
            continue
        md = _renderizar_tabela_pdf_markdown(pagina, tabela)
        if md is not None:
            tabelas_validas.append((pymupdf.Rect(bbox), md))

    if not tabelas_validas:
        return texto_bruto

    table_rects = [rect for rect, _ in tabelas_validas]
    elementos: list[tuple[float, float, str]] = [
        (round(float(rect.y0), 1), round(float(rect.x0), 1), md)
        for rect, md in tabelas_validas
    ]

    page_dict = pagina.get_text("dict")
    for blk in page_dict.get("blocks", []):
        if blk.get("type") != 0:
            continue
        segmento: list[str] = []
        seg_rect: Any = None

        for line in blk.get("lines", []):
            lrect = pymupdf.Rect(line["bbox"])
            larea = float(lrect.get_area())
            dentro_tabela = False
            if larea > 0.0:
                for trect in table_rects:
                    inter = lrect & trect
                    if not inter.is_empty and (float(inter.get_area()) / larea) >= 0.5:
                        dentro_tabela = True
                        break
            if dentro_tabela:
                if segmento and seg_rect is not None:
                    elementos.append(
                        (
                            round(float(seg_rect.y0), 1),
                            round(float(seg_rect.x0), 1),
                            "\n".join(segmento),
                        )
                    )
                    segmento = []
                    seg_rect = None
                continue
            ltext = "".join(
                str(span.get("text", "")) for span in line.get("spans", [])
            ).strip()
            if ltext:
                if seg_rect is None:
                    seg_rect = lrect
                segmento.append(ltext)
        if segmento and seg_rect is not None:
            elementos.append(
                (
                    round(float(seg_rect.y0), 1),
                    round(float(seg_rect.x0), 1),
                    "\n".join(segmento),
                )
            )

    elementos.sort(key=lambda item: (item[0], item[1]))
    combinado = "\n\n".join(texto for _, _, texto in elementos).strip()
    return combinado or texto_bruto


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
            texto = _extrair_texto_pagina_pdf_digital(pagina)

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
                imagem = Image.open(BytesIO(pixmap.tobytes("png"))).convert("RGB")
                texto_tabular = _extrair_tabelas_grade_imagem(imagem.convert("L"))
                if texto_tabular is not None:
                    texto = texto_tabular
                else:
                    try:
                        texto = _executar_ocr_rapidocr(imagem)
                    except ExtractionValidationError:
                        texto = ""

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
