"""Reconstrução geométrica de layout (x, y) e gate determinístico de legibilidade OCR.

Módulo propositalmente sem dependências pesadas (stdlib pura) para permitir testes
unitários completos no CI leve sem exigir ONNX Runtime ou modelos baixados.
"""

from __future__ import annotations

import re
import statistics
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from .limits import ExtractionValidationError

VALID_OCR_TOKEN_RE = re.compile(
    r"(?:[A-Za-zÀ-ÖØ-öø-ÿ]{3,}|\d{1,2}[:/hH]\d{2}|\d{1,2}/\d{1,2})"
)

MIN_OCR_BOX_SCORE = 0.35
MIN_OCR_GATE_WORD_SCORE = 0.50


@dataclass(frozen=True)
class OCRBox:
    """Caixa delimitadora normalizada retornada pelo motor de OCR."""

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


def _normalize_token_key(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", ascii_only).strip()


def _group_visual_lines(boxes: list[OCRBox], median_h: float) -> list[list[OCRBox]]:
    """Agrupa caixas em linhas visuais horizontais por proximidade vertical."""
    if not boxes:
        return []
    ordered = sorted(boxes, key=lambda b: (b.yc, b.x0))
    lines: list[list[OCRBox]] = []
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


def _render_lines_simple(boxes: list[OCRBox], median_h: float) -> str:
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
    boxes: list[OCRBox], img_w: int, median_h: float
) -> str | None:
    """Detecta cartões paralelos lado a lado (ex.: cards de disciplinas em portais EaD)."""
    if len(boxes) < 12 or img_w <= 0:
        return None

    non_wide = [b for b in boxes if b.w < 0.55 * img_w]
    if len(non_wide) < 0.85 * len(boxes):
        return None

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

    columns: list[list[OCRBox]] = [[] for _ in merged]
    for b in non_wide:
        for idx, (cx0, cx1) in enumerate(merged):
            if cx0 - 2 <= b.xc <= cx1 + 2:
                columns[idx].append(b)
                break

    if any(len(col) < 4 for col in columns):
        return None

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


def _merge_close_horizontal(line: list[OCRBox], max_gap: float) -> list[OCRBox]:
    """Funde caixas contíguas de uma mesma célula na mesma linha visual."""
    if not line:
        return []
    merged: list[OCRBox] = [line[0]]
    for box in line[1:]:
        prev = merged[-1]
        if (box.x0 - prev.x1) <= max_gap:
            merged[-1] = OCRBox(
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
    boxes: list[OCRBox], img_w: int, median_h: float
) -> str | None:
    """Reconstrói tabelas sem bordas pretas pelo alinhamento geométrico (x, y)."""
    visual_lines = _group_visual_lines(boxes, median_h)
    if len(visual_lines) < 3:
        return None

    cell_gap = max(14.0, 0.9 * median_h)
    merged_lines = [_merge_close_horizontal(line, cell_gap) for line in visual_lines]

    header_candidates: list[int] = []
    for idx, mline in enumerate(merged_lines):
        if len(mline) < 3 or len(mline) > 10:
            continue
        avg_len = sum(len(b.text) for b in mline) / len(mline)
        if avg_len > 36:
            continue
        header_candidates.append(idx)

    if not header_candidates:
        return None

    header_set = set(header_candidates)
    used_line_indices: set[int] = set()
    table_blocks: list[tuple[int, int, str]] = []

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
            box: OCRBox,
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

        immediate_cols = 0
        for probe in range(h_idx + 1, min(len(merged_lines), h_idx + 6)):
            if probe in used_line_indices:
                break
            probe_cols = {_assign_col(b) for b in visual_lines[probe]}
            if len(probe_cols) >= 3:
                immediate_cols += 1
        if immediate_cols < 2:
            continue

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
            if j in header_set and len(cand) >= n_cols + 2:
                break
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

        logical_rows: list[list[list[OCRBox]]] = []
        populated_cols_seen: set[int] = set()
        multi_col_lines = 0

        for j in body_line_indices:
            row_buckets: dict[int, list[OCRBox]] = {}
            for box in visual_lines[j]:
                c_idx = _assign_col(box)
                row_buckets.setdefault(c_idx, []).append(box)
                populated_cols_seen.add(c_idx)
            if len(row_buckets) >= 2:
                multi_col_lines += 1

            has_anchor = 0 in row_buckets
            if not logical_rows:
                new_row: list[list[OCRBox]] = [[] for _ in range(n_cols)]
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
            table_blocks.append((h_idx, body_line_indices[-1], "\n".join(md_lines)))

    if not table_blocks:
        return None

    output_segments: list[tuple[int, str]] = []
    free_buffer: list[OCRBox] = []
    free_start: int | None = None
    table_by_start = {start: (end, md) for start, end, md in table_blocks}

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
    return "\n\n".join(seg for _, seg in output_segments if seg).strip()


def ocr_passa_gate(
    valid_words: int, alnum_chars: int, mean_conf: float, alnum_ratio: float
) -> bool:
    """Gate determinístico anti-foto-sem-texto calibrado para confiança [0, 1]."""
    return (
        valid_words >= 4
        and alnum_chars >= 20
        and mean_conf >= 0.55
        and alnum_ratio >= 0.55
    )


def reconstruir_layout_ocr(boxes: Sequence[OCRBox], img_w: int) -> tuple[str, str]:
    """Reconstrói texto estruturado a partir de caixas OCR filtradas.

    Retorna `(texto, modo)` onde `modo` ∈ `{"cards", "table", "lines"}`.
    """
    if not boxes:
        return "", "empty"
    box_list = list(boxes)
    median_h = float(statistics.median(b.h for b in box_list))

    cards_text = _detect_side_by_side_cards(box_list, img_w, median_h)
    if cards_text is not None:
        return cards_text, "cards"

    table_text = _detect_geometric_tables(box_list, img_w, median_h)
    if table_text is not None:
        return table_text, "table"

    return _render_lines_simple(box_list, median_h), "lines"


def extrair_texto_de_caixas_ocr(raw_boxes: Sequence[OCRBox], img_w: int) -> str:
    """Filtra ruído, reconstrói layout (x, y) e aplica gate determinístico anti-ruído."""
    valid_boxes: list[OCRBox] = []
    valid_words = 0
    valid_scores: list[float] = []

    for box in raw_boxes:
        cleaned = " ".join(box.text.split()).strip()
        if not cleaned or box.score < MIN_OCR_BOX_SCORE:
            continue
        valid_boxes.append(
            OCRBox(
                x0=box.x0,
                y0=box.y0,
                x1=box.x1,
                y1=box.y1,
                text=cleaned,
                score=box.score,
            )
        )
        if box.score >= MIN_OCR_GATE_WORD_SCORE:
            matches = VALID_OCR_TOKEN_RE.findall(cleaned)
            if matches:
                valid_words += len(matches)
                valid_scores.append(box.score)

    if not valid_boxes:
        raise ExtractionValidationError(
            "Não encontramos texto legível nesta imagem. "
            "Envie um print ou foto nítida de uma grade, edital ou aviso."
        )

    texto, _ = reconstruir_layout_ocr(valid_boxes, img_w)
    no_spaces = "".join(texto.split())
    alnum_chars = sum(1 for ch in no_spaces if ch.isalnum())
    alnum_ratio = (alnum_chars / len(no_spaces)) if no_spaces else 0.0
    mean_conf = (sum(valid_scores) / len(valid_scores)) if valid_scores else 0.0

    if not ocr_passa_gate(valid_words, alnum_chars, mean_conf, alnum_ratio):
        raise ExtractionValidationError(
            "Não encontramos texto legível nesta imagem. "
            "Envie um print ou foto nítida de uma grade, edital ou aviso."
        )

    return texto
