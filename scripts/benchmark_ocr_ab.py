"""Spike A/B (Fase 3 / RF-03): Tesseract atual vs. RapidOCR (ONNX latin) + layout (x, y).

Compara os dois motores de OCR nas imagens reais de `data/samples/` (e em uma foto
sintética sem texto para validar o gate anti-ruído), medindo:
1. Preservação de acentos PT-BR e termos críticos (dias da semana, horários, códigos).
2. Qualidade em banners coloridos e tabelas com e sem bordas pretas.
3. Gate determinístico anti-foto-sem-texto.
4. Latência CPU por imagem (cold start, média, mediana, p95).
5. Pico de RAM (RSS) isolado por subprocesso (critério Azure Container Apps <= 4 GiB).
6. Impacto em retrieval (Hit@1, Hit@3, Hit@5, MRR, GS-12) no Golden Set e EVAL_DATASET
   em Qdrant `:memory:`, sem alterar a coleção ou o código de produção.

Uso:
    python scripts/benchmark_ocr_ab.py
    python scripts/benchmark_ocr_ab.py --skip-retrieval
    python scripts/benchmark_ocr_ab.py --output-json reports/spike_ocr_ab_results.json
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.data_pipeline.limits import ExtractionValidationError  # noqa: E402

_VALID_OCR_TOKEN_RE = re.compile(
    r"(?:[A-Za-zÀ-ÖØ-öø-ÿ]{3,}|\d{1,2}[:/hH]\d{2}|\d{1,2}/\d{1,2})"
)

IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
PT_ACCENT_RE = re.compile(r"[áàâãéêíóôõúçÁÀÂÃÉÊÍÓÔÕÚÇ]")
WEEKDAY_RE = re.compile(
    r"(?i)\b(?:segunda|ter[çc]a|quarta|quinta|sexta|s[aá]bado|domingo)(?:-?feira)?\b"
)
CLOCK_RE = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
CORRUPTED_DAY_RE = re.compile(r"(?i)\b(?:soxta|foira|quarteira|terca-foira)\b")


@dataclass
class BoxItem:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    score: float

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def yc(self) -> float:
        return (self.y0 + self.y1) / 2.0

    @property
    def w(self) -> float:
        return max(1.0, self.x1 - self.x0)

    @property
    def h(self) -> float:
        return max(1.0, self.y1 - self.y0)


@dataclass
class ImageMetric:
    filename: str
    width: int
    height: int
    engine: str
    layout_mode: str
    ok: bool
    error: str | None
    latency_ms: float
    chars: int
    lines: int
    accent_chars: int
    weekdays_found: int
    corrupted_days_found: int
    clocks_found: int
    markdown_table_rows: int
    mean_confidence: float | None
    preview: str
    full_text: str


# ---------------------------------------------------------------------------
# Medição real de RSS (Windows Win32 / POSIX)
# ---------------------------------------------------------------------------


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def current_rss_mb() -> tuple[float, float]:
    """Retorna (current_rss_mb, peak_rss_mb) do processo atual."""
    if os.name == "nt":
        psapi = ctypes.WinDLL("psapi.dll")
        kernel32 = ctypes.WinDLL("kernel32.dll")
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_ProcessMemoryCounters),
            ctypes.c_ulong,
        ]
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        handle = kernel32.GetCurrentProcess()
        if psapi.GetProcessMemoryInfo(
            handle, ctypes.byref(counters), ctypes.sizeof(counters)
        ):
            return (
                counters.WorkingSetSize / (1024 * 1024),
                counters.PeakWorkingSetSize / (1024 * 1024),
            )
        return 0.0, 0.0
    import resource

    usage = resource.getrusage(resource.RUSAGE_SELF)
    # Linux reporta ru_maxrss em KiB; macOS em bytes.
    scale = 1024.0 if sys.platform != "darwin" else 1024.0 * 1024.0
    peak_mb = usage.ru_maxrss / scale
    return peak_mb, peak_mb


# ---------------------------------------------------------------------------
# Motor B: RapidOCR (ONNX Runtime + modelo latin PP-OCRv5) + layout (x, y)
# ---------------------------------------------------------------------------


def build_rapidocr_engine() -> Any:
    """Instancia RapidOCR com backend ONNX Runtime e modelo de reconhecimento latin."""
    from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR

    return RapidOCR(
        params={
            "Det.engine_type": EngineType.ONNXRUNTIME,
            "Rec.engine_type": EngineType.ONNXRUNTIME,
            "Cls.engine_type": EngineType.ONNXRUNTIME,
            "Rec.lang_type": LangRec.LATIN,
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.model_type": ModelType.MOBILE,
        }
    )


def _normalize_token_key(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", ascii_only).strip()


def _group_visual_lines(boxes: list[BoxItem], median_h: float) -> list[list[BoxItem]]:
    """Agrupa caixas em linhas visuais horizontais por proximidade vertical."""
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda b: (b.yc, b.x0))
    lines: list[list[BoxItem]] = []
    for box in ordered:
        placed = False
        for line in reversed(lines[-4:]):
            ref_y0 = min(b.y0 for b in line)
            ref_y1 = max(b.y1 for b in line)
            ref_yc = sum(b.yc for b in line) / len(line)
            v_overlap = min(box.y1, ref_y1) - max(box.y0, ref_y0)
            min_h = min(box.h, max(1.0, ref_y1 - ref_y0))
            if (
                abs(box.yc - ref_yc) <= max(0.55 * median_h, 0.45 * min_h)
                or v_overlap >= 0.45 * min_h
            ):
                line.append(box)
                placed = True
                break
        if not placed:
            lines.append([box])
    for line in lines:
        line.sort(key=lambda b: b.x0)
    lines.sort(key=lambda line: sum(b.yc for b in line) / len(line))
    return lines


def _render_lines_simple(boxes: list[BoxItem], median_h: float) -> str:
    lines = _group_visual_lines(boxes, median_h)
    rendered: list[str] = []
    for line in lines:
        parts: list[str] = [line[0].text]
        for prev, curr in zip(line, line[1:], strict=False):
            gap = curr.x0 - prev.x1
            sep = " | " if gap >= 3.2 * median_h else " "
            parts.append(sep + curr.text)
        rendered.append("".join(parts).strip())
    return "\n".join(r for r in rendered if r).strip()


def _detect_side_by_side_cards(
    boxes: list[BoxItem], img_w: int, median_h: float
) -> str | None:
    """Detecta cartões paralelos lado a lado (ex.: 3 cards de disciplinas sem borda de grade)."""
    if len(boxes) < 12 or img_w <= 0:
        return None

    non_wide = [b for b in boxes if b.w < 0.55 * img_w]
    if len(non_wide) < 0.85 * len(boxes):
        return None

    # Une intervalos X das caixas para localizar calhas verticais limpas.
    intervals = sorted((b.x0, b.x1) for b in non_wide)
    merged: list[list[float]] = [[intervals[0][0], intervals[0][1]]]
    min_gutter = max(18.0, 0.025 * img_w)
    for x0, x1 in intervals[1:]:
        if x0 - merged[-1][1] <= min_gutter:
            merged[-1][1] = max(merged[-1][1], x1)
        else:
            merged.append([x0, x1])

    if not (2 <= len(merged) <= 4):
        return None

    columns: list[list[BoxItem]] = [[] for _ in merged]
    for b in non_wide:
        for idx, (cx0, cx1) in enumerate(merged):
            if b.xc >= cx0 - 2 and b.xc <= cx1 + 2:
                columns[idx].append(b)
                break

    if any(len(col) < 4 for col in columns):
        return None

    # Verifica se as colunas têm estrutura paralela repetida (típico de cards, não de tabela).
    col_vocab = [
        {
            tok
            for b in col
            for tok in _normalize_token_key(b.text).split()
            if len(tok) >= 4
        }
        for col in columns
    ]
    overlaps_score: list[float] = []
    for i in range(len(col_vocab)):
        for j in range(i + 1, len(col_vocab)):
            union = col_vocab[i] | col_vocab[j]
            if union:
                overlaps_score.append(len(col_vocab[i] & col_vocab[j]) / len(union))
    if not overlaps_score or (sum(overlaps_score) / len(overlaps_score)) < 0.25:
        return None

    wide_boxes = [b for b in boxes if b.w >= 0.55 * img_w]
    blocks: list[str] = []
    if wide_boxes:
        blocks.append(_render_lines_simple(wide_boxes, median_h))
    for idx, col in enumerate(columns, start=1):
        card_text = _render_lines_simple(col, median_h)
        if card_text:
            blocks.append(f"[Card {idx}]\n{card_text}")
    return "\n\n".join(blocks).strip()


def _merge_close_horizontal(line: list[BoxItem], max_gap: float) -> list[BoxItem]:
    """Funde caixas contíguas da mesma célula que o detector dividiu na mesma linha."""
    if not line:
        return []
    merged: list[BoxItem] = [line[0]]
    for box in line[1:]:
        prev = merged[-1]
        if (box.x0 - prev.x1) <= max_gap:
            merged[-1] = BoxItem(
                x0=min(prev.x0, box.x0),
                y0=min(prev.y0, box.y0),
                x1=max(prev.x1, box.x1),
                y1=max(prev.y1, box.y1),
                text=f"{prev.text} {box.text}".strip(),
                score=(prev.score + box.score) / 2.0,
            )
        else:
            merged.append(box)
    return merged


def _detect_geometric_tables(
    boxes: list[BoxItem], img_w: int, median_h: float
) -> tuple[str, int] | None:
    """Reconstrói tabelas (com ou sem bordas) a partir do alinhamento geométrico (x, y)."""
    visual_lines = _group_visual_lines(boxes, median_h)
    if len(visual_lines) < 3:
        return None

    cell_gap = max(14.0, 0.9 * median_h)
    merged_lines = [_merge_close_horizontal(line, cell_gap) for line in visual_lines]

    # Procura uma linha de cabeçalho tabular clara: >= 3 células curtas bem espaçadas.
    header_candidates: list[int] = []
    for idx, mline in enumerate(merged_lines):
        if len(mline) < 3 or len(mline) > 10:
            continue
        # Cabeçalhos reais não são linhas super-longas de prosa corrida.
        avg_len = sum(len(b.text) for b in mline) / len(mline)
        if avg_len > 36:
            continue
        header_candidates.append(idx)

    if not header_candidates:
        return None

    # Seleciona blocos tabulares não sobrepostos.
    header_set = set(header_candidates)
    used_line_indices: set[int] = set()
    table_blocks: list[tuple[int, int, str, int]] = []

    for h_idx in header_candidates:
        if h_idx in used_line_indices:
            continue
        hdr = merged_lines[h_idx]
        n_cols = len(hdr)
        col_centers = [b.xc for b in hdr]
        boundaries: list[float] = [0.0]
        for c in range(n_cols - 1):
            boundaries.append((hdr[c].x1 + hdr[c + 1].x0) / 2.0)
        boundaries.append(float(img_w) + 100.0)

        def _assign_col(
            box: BoxItem,
            _n_cols: int = n_cols,
            _bounds: list[float] = boundaries,
            _centers: list[float] = col_centers,
        ) -> int:
            best_c = 0
            best_ov = -1.0
            for c in range(_n_cols):
                ov = min(box.x1, _bounds[c + 1]) - max(box.x0, _bounds[c])
                if ov > best_ov:
                    best_ov = ov
                    best_c = c
            if best_ov > 0:
                return best_c
            return min(range(_n_cols), key=lambda c: abs(box.xc - _centers[c]))

        # Valida que as primeiras linhas logo abaixo realmente seguem >= 3 colunas da grade
        # (evita confundir cabeçalho de página/banner com uma tabela de 3 colunas).
        immediate_cols = 0
        for probe in range(h_idx + 1, min(len(merged_lines), h_idx + 6)):
            if probe in used_line_indices:
                break
            probe_cols = {_assign_col(b) for b in visual_lines[probe]}
            if len(probe_cols) >= 3:
                immediate_cols += 1
        if immediate_cols < 2:
            continue

        # Coleta linhas pertencentes a esta tabela abaixo de h_idx.
        body_line_indices: list[int] = []
        last_y1 = max(b.y1 for b in hdr)
        for j in range(h_idx + 1, len(merged_lines)):
            if j in used_line_indices:
                break
            cand = merged_lines[j]
            cand_y0 = min(b.y0 for b in cand)
            cand_y1 = max(b.y1 for b in cand)
            if (cand_y0 - last_y1) > max(4.2 * median_h, 90.0):
                break
            if len(cand) == 1 and cand[0].w > 0.65 * img_w:
                break
            # Encerra a tabela atual se iniciar outra tabela com mais colunas distintas
            # (ex.: transição de tabela 5 colunas "Cód. | ..." para 8 colunas "Horários | Dom | ...").
            if j in header_set and len(cand) >= n_cols + 2:
                break
            # Encerra também antes de um subtítulo de seção que precede imediatamente outro cabeçalho maior.
            if (
                len(cand) == 1
                and (j + 1) in header_set
                and len(merged_lines[j + 1]) >= n_cols + 2
            ):
                break
            body_line_indices.append(j)
            last_y1 = max(last_y1, cand_y1)

        if len(body_line_indices) < 2:
            continue

        logical_rows: list[list[list[BoxItem]]] = []
        populated_cols_seen: set[int] = set()
        multi_col_lines = 0

        for j in body_line_indices:
            row_buckets: dict[int, list[BoxItem]] = {}
            for box in visual_lines[j]:
                c_idx = _assign_col(box)
                row_buckets.setdefault(c_idx, []).append(box)
                populated_cols_seen.add(c_idx)
            if len(row_buckets) >= 2:
                multi_col_lines += 1

            has_anchor = 0 in row_buckets
            if not logical_rows:
                new_row: list[list[BoxItem]] = [[] for _ in range(n_cols)]
                for c_idx, b_list in row_buckets.items():
                    new_row[c_idx].extend(b_list)
                logical_rows.append(new_row)
            else:
                prev_has_anchor = bool(logical_rows[-1][0])
                prev_non_empty = sum(1 for cell in logical_rows[-1] if cell)
                overlap_cols = sum(
                    1 for c_idx in row_buckets if logical_rows[-1][c_idx]
                )
                if (has_anchor and prev_has_anchor) or (
                    not has_anchor
                    and prev_non_empty >= max(3, n_cols - 1)
                    and overlap_cols >= 3
                    and len(row_buckets) >= 3
                ):
                    new_row = [[] for _ in range(n_cols)]
                    for c_idx, b_list in row_buckets.items():
                        new_row[c_idx].extend(b_list)
                    logical_rows.append(new_row)
                else:
                    for c_idx, b_list in row_buckets.items():
                        logical_rows[-1][c_idx].extend(b_list)

        if len(logical_rows) < 2 or len(populated_cols_seen) < 3 or multi_col_lines < 2:
            continue

        header_cells = [b.text.replace("|", "/").strip() for b in hdr]
        md_lines = [
            "| " + " | ".join(header_cells) + " |",
            "| " + " | ".join(["---"] * n_cols) + " |",
        ]
        y_band = max(4.0, 0.55 * median_h)
        for lrow in logical_rows:
            cells: list[str] = []
            for cell_boxes in lrow:
                ordered_cell = sorted(
                    cell_boxes, key=lambda b: (round(b.y0 / y_band), b.x0)
                )
                cell_txt = " ".join(
                    b.text.replace("|", "/").strip()
                    for b in ordered_cell
                    if b.text.strip()
                )
                cells.append(cell_txt)
            if any(cells):
                md_lines.append("| " + " | ".join(cells) + " |")

        if len(md_lines) >= 4:
            used_line_indices.add(h_idx)
            used_line_indices.update(body_line_indices)
            table_blocks.append(
                (h_idx, body_line_indices[-1], "\n".join(md_lines), len(md_lines) - 2)
            )

    if not table_blocks:
        return None

    # Monta saída final preservando ordem vertical: texto livre fora das tabelas + tabelas Markdown.
    output_segments: list[tuple[int, str]] = []
    free_buffer: list[BoxItem] = []
    free_start: int | None = None
    table_by_start = {start: (end, md) for start, end, md, _ in table_blocks}

    idx = 0
    while idx < len(visual_lines):
        if idx in table_by_start:
            if free_buffer and free_start is not None:
                output_segments.append(
                    (free_start, _render_lines_simple(free_buffer, median_h))
                )
                free_buffer = []
                free_start = None
            end_idx, md = table_by_start[idx]
            output_segments.append((idx, md))
            idx = end_idx + 1
            continue
        if idx not in used_line_indices:
            if free_start is None:
                free_start = idx
            free_buffer.extend(visual_lines[idx])
        idx += 1

    if free_buffer and free_start is not None:
        output_segments.append(
            (free_start, _render_lines_simple(free_buffer, median_h))
        )

    output_segments.sort(key=lambda pair: pair[0])
    total_md_rows = sum(count for _, _, _, count in table_blocks)
    return "\n\n".join(seg for _, seg in output_segments if seg).strip(), total_md_rows


def extract_with_rapidocr_geometric(
    engine: Any, image_path: Path
) -> tuple[str, str, float]:
    """Executa RapidOCR (latin) + reconstrução geométrica (x, y) + gate anti-ruído."""
    with Image.open(image_path) as img:
        img_w, img_h = img.size

    res = engine(str(image_path))
    raw_boxes = res.boxes if res.boxes is not None else []
    raw_txts = res.txts if res.txts is not None else []
    raw_scores = res.scores if res.scores is not None else []

    boxes: list[BoxItem] = []
    valid_words = 0
    valid_scores: list[float] = []

    for pts, txt, score in zip(raw_boxes, raw_txts, raw_scores, strict=False):
        cleaned = " ".join(str(txt or "").split()).strip()
        sc = float(score)
        if not cleaned or sc < 0.35:
            continue
        xs = [float(p[0]) for p in pts]
        ys = [float(p[1]) for p in pts]
        boxes.append(
            BoxItem(
                x0=min(xs),
                y0=min(ys),
                x1=max(xs),
                y1=max(ys),
                text=cleaned,
                score=sc,
            )
        )
        if sc >= 0.50:
            matches = _VALID_OCR_TOKEN_RE.findall(cleaned)
            if matches:
                valid_words += len(matches)
                valid_scores.append(sc)

    if not boxes:
        raise ExtractionValidationError(
            "Não encontramos texto legível nesta imagem (RapidOCR)."
        )

    median_h = float(statistics.median(b.h for b in boxes))
    cards_text = _detect_side_by_side_cards(boxes, img_w, median_h)
    if cards_text is not None:
        text = cards_text
        layout_mode = "cards"
    else:
        table_res = _detect_geometric_tables(boxes, img_w, median_h)
        if table_res is not None:
            text, _ = table_res
            layout_mode = "table"
        else:
            text = _render_lines_simple(boxes, median_h)
            layout_mode = "lines"

    no_spaces = "".join(text.split())
    alnum_chars = sum(1 for ch in no_spaces if ch.isalnum())
    alnum_ratio = (alnum_chars / len(no_spaces)) if no_spaces else 0.0
    mean_conf = (sum(valid_scores) / len(valid_scores)) if valid_scores else 0.0

    # Gate anti-foto-sem-texto calibrado para escala [0, 1] do RapidOCR.
    if not (
        valid_words >= 4
        and alnum_chars >= 20
        and mean_conf >= 0.55
        and alnum_ratio >= 0.55
    ):
        raise ExtractionValidationError(
            "Não encontramos texto legível nesta imagem (gate RapidOCR)."
        )

    return text, layout_mode, mean_conf


# ---------------------------------------------------------------------------
# Utilitários de medição A/B e impacto em retrieval
# ---------------------------------------------------------------------------


def _count_metrics(
    image_path: Path,
    engine_name: str,
    layout_mode: str,
    text: str,
    latency_ms: float,
    mean_conf: float | None,
    error: str | None = None,
) -> ImageMetric:
    with Image.open(image_path) as img:
        w, h = img.size
    lines = [ln for ln in text.splitlines() if ln.strip()]
    md_rows = sum(
        1
        for ln in lines
        if ln.strip().startswith("|") and ln.strip().endswith("|") and "---" not in ln
    )
    return ImageMetric(
        filename=image_path.name,
        width=w,
        height=h,
        engine=engine_name,
        layout_mode=layout_mode,
        ok=error is None,
        error=error,
        latency_ms=round(latency_ms, 1),
        chars=len(text),
        lines=len(lines),
        accent_chars=len(PT_ACCENT_RE.findall(text)),
        weekdays_found=len(WEEKDAY_RE.findall(text)),
        corrupted_days_found=len(CORRUPTED_DAY_RE.findall(text)),
        clocks_found=len(CLOCK_RE.findall(text)),
        markdown_table_rows=md_rows,
        mean_confidence=round(mean_conf, 4) if mean_conf is not None else None,
        preview=" // ".join(lines[:4])[:240],
        full_text=text,
    )


def _create_synthetic_no_text_photo(tmp_dir: Path) -> Path:
    img_path = tmp_dir / "foto_aleatoria_sem_texto.jpg"
    img = Image.new("RGB", (640, 480), color=(180, 140, 110))
    draw = ImageDraw.Draw(img)
    draw.ellipse((180, 100, 460, 380), fill=(95, 70, 55))
    draw.polygon([(200, 140), (240, 60), (280, 120)], fill=(95, 70, 55))
    draw.polygon([(360, 120), (400, 60), (440, 140)], fill=(95, 70, 55))
    img.save(img_path, format="JPEG")
    return img_path


def _run_ram_worker(engine_name: str, samples_dir: Path) -> dict[str, float]:
    """Worker limpo para medir RSS isolado sem contaminação de PyTorch/Whisper."""
    rss_start, _ = current_rss_mb()
    t0 = time.perf_counter()
    engine = build_rapidocr_engine() if engine_name == "rapidocr" else None
    if engine is None:
        from src.data_pipeline.extractors import extrair_texto_imagem as run_tess
    else:
        run_tess = None
    cold_ms = (time.perf_counter() - t0) * 1000.0
    rss_loaded, _ = current_rss_mb()

    imgs = sorted(
        p
        for p in samples_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )
    for p in imgs:
        if engine is not None:
            extract_with_rapidocr_geometric(engine, p)
        else:
            assert run_tess is not None
            run_tess(str(p))

    rss_after, rss_peak = current_rss_mb()
    return {
        "rss_start_mb": round(rss_start, 1),
        "rss_loaded_mb": round(rss_loaded, 1),
        "rss_after_mb": round(rss_after, 1),
        "rss_peak_mb": round(rss_peak, 1),
        "delta_peak_mb": round(max(0.0, rss_peak - rss_start), 1),
        "cold_start_ms": round(cold_ms, 1),
    }


def measure_isolated_ram(engine_name: str, samples_dir: Path) -> dict[str, float]:
    """Mede RSS base, pós-carga e pico em subprocesso limpo para evitar contaminação."""
    proc = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--measure-ram",
            engine_name,
            "--samples-dir",
            str(samples_dir),
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    json_lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    if not json_lines:
        raise RuntimeError(
            f"Worker RAM ({engine_name}) não retornou JSON. stderr={proc.stderr[:400]}"
        )
    return json.loads(json_lines[-1])


def evaluate_retrieval_impact(
    samples_dir: Path,
    ocr_texts_by_engine: dict[str, dict[str, str]],
) -> dict[str, Any]:
    """Reindexa os 25 docs em Qdrant `:memory:` para Motor A e Motor B e mede Hit@1/MRR/GS-12."""
    from qdrant_client import QdrantClient, models
    from sentence_transformers import SentenceTransformer

    from scripts.evaluate_rag import _load_eval_items
    from src.data_pipeline.extractors import (
        extrair_paginas_pdf,
        transcrever_audio_com_tempos,
    )
    from src.data_pipeline.ingestion import (
        MODELO_NOME,
        VECTOR_SIZE,
        build_chunk_id,
        build_source_id,
        build_title,
        dividir_segmentos,
        normalize_source_key,
    )
    from src.data_pipeline.reranker import (
        DEFAULT_RERANKER_ALPHA,
        DEFAULT_RERANKER_CANDIDATES,
        DEFAULT_RERANKER_MODEL,
        RERANKER_GUARDRAIL_THRESHOLD,
        load_reranker,
        rerank_hits,
    )
    from src.data_pipeline.retrieval import SearchHit
    from src.data_pipeline.sanitizer import mask_pii

    # Extrai uma única vez os documentos NÃO-imagem (PDFs, TXT, áudios) para manter A/B justo.
    non_image_segments: dict[str, tuple[str, list[tuple[str, str]]]] = {}
    all_files = sorted(
        p
        for p in samples_dir.iterdir()
        if p.is_file() and p.name != "README.md" and not p.name.startswith(".")
    )
    for path in all_files:
        ext = path.suffix.lower()
        if ext in IMAGE_EXTS:
            continue
        if ext == ".pdf":
            non_image_segments[path.name] = ("texto", extrair_paginas_pdf(str(path)))
        elif ext == ".txt":
            non_image_segments[path.name] = (
                "texto",
                [("p. 1", path.read_text(encoding="utf-8-sig"))],
            )
        elif ext in {".ogg", ".mp3", ".wav", ".webm", ".m4a"}:
            non_image_segments[path.name] = (
                "audio",
                transcrever_audio_com_tempos(str(path)),
            )

    embedder = SentenceTransformer(MODELO_NOME)
    tokenizer = getattr(embedder, "tokenizer", None)
    reranker = load_reranker(DEFAULT_RERANKER_MODEL)
    datasets = {
        "golden_set": _load_eval_items("golden_set"),
        "sprint2": _load_eval_items("sprint2"),
    }

    summary: dict[str, Any] = {}
    for engine_name, img_map in ocr_texts_by_engine.items():
        client = QdrantClient(":memory:")
        collection = f"spike_{engine_name}"
        client.create_collection(
            collection_name=collection,
            vectors_config=models.VectorParams(
                size=VECTOR_SIZE, distance=models.Distance.COSINE
            ),
        )

        points: list[models.PointStruct] = []
        for path in all_files:
            ext = path.suffix.lower()
            if ext in IMAGE_EXTS:
                task_type = "ocr"
                segs = [("p. 1", img_map[path.name])]
            elif path.name in non_image_segments:
                task_type, segs = non_image_segments[path.name]
            else:
                continue

            sanitized_segs: list[tuple[str, str]] = []
            for loc, raw_text in segs:
                masked = mask_pii(raw_text).text
                if masked.strip():
                    sanitized_segs.append((loc, masked))

            chunks = dividir_segmentos(
                sanitized_segs,
                task_type=task_type,
                source=path.name,
                tokenizer=tokenizer,
            )
            if not chunks:
                continue
            vectors = embedder.encode(
                [c.text for c in chunks], normalize_embeddings=True
            )
            source_key = normalize_source_key(path)
            for chunk, vec in zip(chunks, vectors, strict=False):
                vec_list = vec.tolist() if hasattr(vec, "tolist") else list(vec)
                points.append(
                    models.PointStruct(
                        id=build_chunk_id(
                            "usuario_teste", source_key, chunk.chunk_index
                        ),
                        vector=vec_list,
                        payload={
                            "text": chunk.text,
                            "source": source_key,
                            "source_id": build_source_id(path),
                            "title": build_title(path),
                            "task_type": task_type,
                            "page_or_time": chunk.page_or_time,
                            "chunk_index": chunk.chunk_index,
                        },
                    )
                )

        client.upsert(collection_name=collection, points=points)
        engine_eval: dict[str, Any] = {"total_chunks": len(points)}

        for ds_name, items in datasets.items():
            for mode in ("biencoder", "reranker"):
                hits_1 = hits_3 = hits_5 = 0
                rrs: list[float] = []
                neg_scores: list[float] = []
                factual_scores: list[float] = []
                threshold = RERANKER_GUARDRAIL_THRESHOLD if mode == "reranker" else 0.50
                fetch_k = DEFAULT_RERANKER_CANDIDATES if mode == "reranker" else 5

                for item in items:
                    qvec = embedder.encode(
                        item["query"], normalize_embeddings=True
                    ).tolist()
                    resp = client.query_points(
                        collection_name=collection,
                        query=qvec,
                        limit=fetch_k,
                        with_payload=True,
                    )
                    hits = [
                        SearchHit(
                            score=float(p.score),
                            source=str((p.payload or {}).get("source", "")),
                            text=str((p.payload or {}).get("text", "")),
                            task_type=(p.payload or {}).get("task_type"),
                            chunk_index=(p.payload or {}).get("chunk_index"),
                        )
                        for p in resp.points
                    ]
                    if mode == "reranker" and hits:
                        hits = rerank_hits(
                            item["query"],
                            hits,
                            reranker,
                            top_k=5,
                            alpha=DEFAULT_RERANKER_ALPHA,
                        )
                    else:
                        hits = hits[:5]

                    top_score = hits[0].score if hits else 0.0
                    if item["is_negative"]:
                        neg_scores.append(top_score)
                        continue

                    factual_scores.append(top_score)
                    found_rank = None
                    for rank, hit in enumerate(hits, start=1):
                        src = Path(hit.source).name.lower()
                        if any(exp.lower() in src for exp in item["expected_sources"]):
                            found_rank = rank
                            break
                    if found_rank == 1:
                        hits_1 += 1
                    if found_rank is not None and found_rank <= 3:
                        hits_3 += 1
                    if found_rank is not None and found_rank <= 5:
                        hits_5 += 1
                    rrs.append(1.0 / found_rank if found_rank else 0.0)

                n_fact = max(1, len(rrs))
                max_neg = max(neg_scores) if neg_scores else 0.0
                min_fact = min(factual_scores) if factual_scores else 0.0
                engine_eval[f"{ds_name}_{mode}"] = {
                    "hit_at_1_pct": round(hits_1 / n_fact * 100.0, 1),
                    "hit_at_3_pct": round(hits_3 / n_fact * 100.0, 1),
                    "hit_at_5_pct": round(hits_5 / n_fact * 100.0, 1),
                    "mrr": round(sum(rrs) / n_fact, 4),
                    "min_factual_score": round(min_fact, 4),
                    "max_negative_score": round(max_neg, 4),
                    "negative_blocked": bool(max_neg < threshold),
                    "margin": round(min_fact - max_neg, 4),
                }

        client.close()
        summary[engine_name] = engine_eval

    return summary


def run_benchmark(
    samples_dir: Path,
    *,
    skip_retrieval: bool = False,
    output_json: Path | None = None,
) -> dict[str, Any]:
    images = sorted(
        p
        for p in samples_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )
    if not images:
        raise SystemExit(f"Nenhuma imagem encontrada em {samples_dir}")

    print(f"[*] Spike A/B OCR — {len(images)} imagens reais em {samples_dir}")

    # 1. Medição de RAM isolada por motor
    print("[*] Medindo consumo real de RAM (RSS) em subprocessos isolados...")
    ram_tesseract = measure_isolated_ram("tesseract", samples_dir)
    ram_rapidocr = measure_isolated_ram("rapidocr", samples_dir)

    # 2. Execução detalhada imagem a imagem — Motor A (Tesseract)
    from src.data_pipeline.extractors import extrair_texto_imagem

    metrics_a: list[ImageMetric] = []
    texts_a: dict[str, str] = {}
    for img in images:
        t0 = time.perf_counter()
        try:
            txt = extrair_texto_imagem(str(img))
            dt = (time.perf_counter() - t0) * 1000.0
            mode = "grid_cv" if "[Grade " in txt else "psm_fallback"
            metrics_a.append(_count_metrics(img, "tesseract", mode, txt, dt, None))
            texts_a[img.name] = txt
        except Exception as exc:
            dt = (time.perf_counter() - t0) * 1000.0
            metrics_a.append(
                _count_metrics(img, "tesseract", "error", "", dt, None, str(exc))
            )
            texts_a[img.name] = ""

    # 3. Execução detalhada imagem a imagem — Motor B (RapidOCR latin + layout x,y)
    rapid_engine = build_rapidocr_engine()
    metrics_b: list[ImageMetric] = []
    texts_b: dict[str, str] = {}
    for img in images:
        t0 = time.perf_counter()
        try:
            txt, mode, mean_conf = extract_with_rapidocr_geometric(rapid_engine, img)
            dt = (time.perf_counter() - t0) * 1000.0
            metrics_b.append(_count_metrics(img, "rapidocr", mode, txt, dt, mean_conf))
            texts_b[img.name] = txt
        except Exception as exc:
            dt = (time.perf_counter() - t0) * 1000.0
            metrics_b.append(
                _count_metrics(img, "rapidocr", "error", "", dt, None, str(exc))
            )
            texts_b[img.name] = ""

    # 4. Gate anti-foto-sem-texto em ambos os motores
    with tempfile.TemporaryDirectory() as td:
        noise_photo = _create_synthetic_no_text_photo(Path(td))
        gate_a_rejected = False
        try:
            extrair_texto_imagem(str(noise_photo))
        except ExtractionValidationError:
            gate_a_rejected = True

        gate_b_rejected = False
        try:
            extract_with_rapidocr_geometric(rapid_engine, noise_photo)
        except ExtractionValidationError:
            gate_b_rejected = True

    def _agg(ms: list[ImageMetric]) -> dict[str, Any]:
        lats = [m.latency_ms for m in ms]
        lats_sorted = sorted(lats)
        p95_idx = min(len(lats_sorted) - 1, int(round(0.95 * (len(lats_sorted) - 1))))
        return {
            "images_ok": sum(1 for m in ms if m.ok),
            "images_total": len(ms),
            "mean_latency_ms": round(sum(lats) / len(lats), 1),
            "median_latency_ms": round(float(statistics.median(lats)), 1),
            "p95_latency_ms": round(lats_sorted[p95_idx], 1),
            "total_chars": sum(m.chars for m in ms),
            "total_accent_chars": sum(m.accent_chars for m in ms),
            "total_weekdays_found": sum(m.weekdays_found for m in ms),
            "total_corrupted_days": sum(m.corrupted_days_found for m in ms),
            "total_clocks_found": sum(m.clocks_found for m in ms),
            "total_markdown_table_rows": sum(m.markdown_table_rows for m in ms),
        }

    retrieval_impact: dict[str, Any] | None = None
    if not skip_retrieval:
        print("[*] Avaliando impacto em retrieval (Qdrant :memory:, 25 docs)...")
        retrieval_impact = evaluate_retrieval_impact(
            samples_dir,
            {"tesseract": texts_a, "rapidocr": texts_b},
        )

    report = {
        "samples_dir": str(samples_dir),
        "images_count": len(images),
        "gate_anti_photo_no_text": {
            "tesseract_rejected": gate_a_rejected,
            "rapidocr_rejected": gate_b_rejected,
        },
        "ram_isolated_mb": {
            "tesseract": ram_tesseract,
            "rapidocr": ram_rapidocr,
        },
        "summary": {
            "tesseract": _agg(metrics_a),
            "rapidocr": _agg(metrics_b),
        },
        "retrieval_impact": retrieval_impact,
        "per_image": {
            "tesseract": [
                {k: v for k, v in asdict(m).items() if k != "full_text"}
                for m in metrics_a
            ],
            "rapidocr": [
                {k: v for k, v in asdict(m).items() if k != "full_text"}
                for m in metrics_b
            ],
        },
    }

    if output_json is not None:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[+] Relatório JSON salvo em: {output_json}")

    # Impressão resumida no terminal
    sa, sb = report["summary"]["tesseract"], report["summary"]["rapidocr"]
    print("\n" + "=" * 78)
    print("RESUMO A/B — TESSERACT (ATUAL) vs. RAPIDOCR (ONNX LATIN + LAYOUT X,Y)")
    print("=" * 78)
    print(
        f"Imagens OK:         Tesseract {sa['images_ok']}/{sa['images_total']} | "
        f"RapidOCR {sb['images_ok']}/{sb['images_total']}"
    )
    print(
        f"Gate foto sem texto: Tesseract {'PASS' if gate_a_rejected else 'FAIL'} | "
        f"RapidOCR {'PASS' if gate_b_rejected else 'FAIL'}"
    )
    print(
        f"Acentos PT-BR:      Tesseract {sa['total_accent_chars']} | "
        f"RapidOCR {sb['total_accent_chars']}"
    )
    print(
        f"Dias da semana:     Tesseract {sa['total_weekdays_found']} (corrompidos={sa['total_corrupted_days']}) | "
        f"RapidOCR {sb['total_weekdays_found']} (corrompidos={sb['total_corrupted_days']})"
    )
    print(
        f"Horários HH:MM:     Tesseract {sa['total_clocks_found']} | "
        f"RapidOCR {sb['total_clocks_found']}"
    )
    print(
        f"Linhas tabela MD:   Tesseract {sa['total_markdown_table_rows']} | "
        f"RapidOCR {sb['total_markdown_table_rows']}"
    )
    print(
        f"Latência média/p95: Tesseract {sa['mean_latency_ms']}ms / {sa['p95_latency_ms']}ms | "
        f"RapidOCR {sb['mean_latency_ms']}ms / {sb['p95_latency_ms']}ms"
    )
    print(
        f"RAM pico (isolado): Tesseract {ram_tesseract['rss_peak_mb']} MB (delta +{ram_tesseract['delta_peak_mb']} MB) | "
        f"RapidOCR {ram_rapidocr['rss_peak_mb']} MB (delta +{ram_rapidocr['delta_peak_mb']} MB, cold={ram_rapidocr['cold_start_ms']}ms)"
    )
    if retrieval_impact:
        for key in (
            "golden_set_biencoder",
            "golden_set_reranker",
            "sprint2_biencoder",
            "sprint2_reranker",
        ):
            ra = retrieval_impact["tesseract"][key]
            rb = retrieval_impact["rapidocr"][key]
            print(
                f"Retrieval [{key}]: "
                f"Tesseract Hit@1={ra['hit_at_1_pct']}% MRR={ra['mrr']} NegBlk={ra['negative_blocked']} | "
                f"RapidOCR Hit@1={rb['hit_at_1_pct']}% MRR={rb['mrr']} NegBlk={rb['negative_blocked']}"
            )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Spike A/B OCR (Fase 3 / RF-03): Tesseract vs. RapidOCR latin."
    )
    parser.add_argument(
        "--samples-dir",
        type=Path,
        default=PROJECT_ROOT / "data" / "samples",
        help="Diretório com os documentos/imagens de amostra.",
    )
    parser.add_argument(
        "--skip-retrieval",
        action="store_true",
        help="Pula a reindexação Qdrant :memory: e mede apenas OCR + RAM + latência.",
    )
    parser.add_argument(
        "--output-json",
        type=Path,
        default=PROJECT_ROOT / "reports" / "spike_ocr_ab_results.json",
        help="Caminho de saída do JSON detalhado.",
    )
    parser.add_argument(
        "--measure-ram",
        choices=("tesseract", "rapidocr"),
        default=None,
        help="Modo interno de subprocesso para medição isolada de RSS.",
    )
    args = parser.parse_args()
    if args.measure_ram:
        print(json.dumps(_run_ram_worker(args.measure_ram, args.samples_dir)))
        return
    run_benchmark(
        args.samples_dir,
        skip_retrieval=args.skip_retrieval,
        output_json=args.output_json,
    )


if __name__ == "__main__":
    main()
