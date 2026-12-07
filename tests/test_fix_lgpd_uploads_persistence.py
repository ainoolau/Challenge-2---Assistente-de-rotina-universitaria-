"""Testes dedicados às correções FIX-01..FIX-04: persistência, LGPD, uploads e remoção."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from src.api.main import create_app
from src.data_pipeline import ingestion, retrieval
from src.data_pipeline.limits import (
    MAX_PDF_PAGES,
    MAX_PRIVATE_DOCUMENTS,
    ExtractionValidationError,
)


class _DummyEmbedder:
    def encode(self, sentences, **kwargs):
        return [[1.0] + [0.0] * 383 for _ in sentences]


class _SharedQdrant:
    def __init__(self, inner: QdrantClient) -> None:
        self._inner = inner

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    def close(self) -> None:
        return None


def _make_session(client: TestClient, **body) -> dict:
    payload = {"consent_accepted": True, **body}
    res = client.post("/sessions", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


# ---------------------------------------------------------------------------
# FIX-01: Cookie persistente (30d), sliding expiration e Cache-Control
# ---------------------------------------------------------------------------


def test_session_cookie_has_persistent_max_age_and_no_store_headers(tmp_path: Path):
    app = create_app(db_path=tmp_path / "persist.db")
    with TestClient(app) as client:
        res = client.post("/sessions", json={"consent_accepted": True})
        assert res.status_code == 201
        set_cookie = res.headers.get("set-cookie", "")
        assert "vezo_session=" in set_cookie
        assert "Max-Age=2592000" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "samesite=lax" in set_cookie.lower()
        assert "no-store" in res.headers.get("cache-control", "").lower()
        assert "cookie" in res.headers.get("vary", "").lower()

        # Sliding expiration: GET /sessions/me renova o cookie persistente
        me = client.get("/sessions/me")
        assert me.status_code == 200
        assert "Max-Age=2592000" in me.headers.get("set-cookie", "")
        assert "no-store" in me.headers.get("cache-control", "").lower()


# ---------------------------------------------------------------------------
# FIX-02: Hardening de LGPD e revogação completa (DELETE /sessions/me)
# ---------------------------------------------------------------------------


def test_lgpd_blocks_session_without_consent_and_downgrade(tmp_path: Path):
    app = create_app(db_path=tmp_path / "lgpd.db")
    with TestClient(app) as client:
        # Corpo vazio ou consent_accepted=False é bloqueado (422)
        assert client.post("/sessions").status_code == 422
        assert (
            client.post("/sessions", json={"consent_accepted": False}).status_code
            == 422
        )

        # Sessão válida com consentimento
        _make_session(client)

        # Tentativa de desmarcar consentimento via PUT/PATCH /preferences é bloqueada (422)
        r_put = client.put("/preferences", json={"consent_accepted": False})
        assert r_put.status_code == 422
        r_patch = client.patch("/preferences", json={"consent_accepted": False})
        assert r_patch.status_code == 422

        # Atualização normal de preferências preserva consent_accepted=True e timestamp
        before = client.get("/preferences").json()
        r_ok = client.patch("/preferences", json={"buffer_minutes": 15})
        assert r_ok.status_code == 200
        after = r_ok.json()
        assert after["buffer_minutes"] == 15
        assert after["consent_accepted"] is True
        assert after["consent_timestamp"] == before["consent_timestamp"]


def test_legacy_session_without_consent_is_blocked_with_403(tmp_path: Path):
    db_file = tmp_path / "legacy_lgpd.db"
    app = create_app(db_path=db_file)
    with TestClient(app) as client:
        created = _make_session(client)
        session_id = created["session_id"]

        # Simula registro legado no SQLite com consent_accepted=0
        with app.state.store._connect() as conn:
            conn.execute(
                "UPDATE sessions SET consent_accepted = 0 WHERE session_id = ?",
                (session_id,),
            )

        # GET /sessions/me ainda informa o estado para o frontend redirecionar
        me = client.get("/sessions/me")
        assert me.status_code == 200
        assert me.json()["preferences"]["consent_accepted"] is False

        # Endpoints operacionais bloqueiam uso sem consentimento com HTTP 403
        assert client.get("/schedule").status_code == 403
        assert client.get("/preferences").status_code == 403
        assert client.get("/documents").status_code == 403


def test_delete_session_revokes_lgpd_and_purges_sqlite_and_qdrant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    qdrant_raw = QdrantClient(":memory:")
    shared = _SharedQdrant(qdrant_raw)
    monkeypatch.setattr(retrieval, "get_client", lambda *a, **k: shared)
    monkeypatch.setattr(retrieval, "load_embedder", lambda *a, **k: _DummyEmbedder())

    app = create_app(db_path=tmp_path / "revoke.db")
    with TestClient(app) as client:
        created = _make_session(client)
        token = created["session_token"]

        # Cria um compromisso, uma meta e envia um documento privado
        assert (
            client.post(
                "/schedule",
                json={
                    "start": "2026-12-03T09:00:00-03:00",
                    "end": "2026-12-03T11:00:00-03:00",
                    "label": "Aula de Redes",
                    "kind": "class",
                    "fixed": True,
                },
            ).status_code
            == 201
        )
        up = client.post(
            "/documents/upload",
            files={
                "file": (
                    "edital_local.txt",
                    "Prazo de entrega do relatório final será dia 10/12 às 18h.".encode(),
                )
            },
        )
        assert up.status_code == 201, up.text
        assert len(client.get("/documents").json()) == 1

        # Revoga consentimento e apaga todos os dados
        rev = client.delete("/sessions/me")
        assert rev.status_code == 200, rev.text
        body = rev.json()
        assert body["status"] == "revoked"
        assert body["session_deleted"] is True
        assert body["qdrant_points_deleted"] >= 1
        assert (
            "Max-Age=0" in rev.headers.get("set-cookie", "")
            or "expires=" in rev.headers.get("set-cookie", "").lower()
        )

        # Sessão e token antigo não funcionam mais
        assert client.get("/sessions/me").status_code == 401
        assert (
            client.get("/sessions/me", headers={"X-Session-Token": token}).status_code
            == 401
        )

    qdrant_raw.close()


# ---------------------------------------------------------------------------
# FIX-03 & FIX-04: Limites realistas por tipo, rejeição de ruído, cota e DELETE
# ---------------------------------------------------------------------------


def test_upload_per_type_size_limits_and_invalid_structures(tmp_path: Path):
    app = create_app(db_path=tmp_path / "limits.db")
    with TestClient(app) as client:
        _make_session(client)

        # TXT > 1 MB -> 413
        r_txt = client.post(
            "/documents/upload",
            files={"file": ("gigante.txt", b"a" * (1 * 1024 * 1024 + 1))},
        )
        assert r_txt.status_code == 413

        # DOCX > 3 MB -> 413
        r_docx = client.post(
            "/documents/upload",
            files={"file": ("gigante.docx", b"a" * (3 * 1024 * 1024 + 1))},
        )
        assert r_docx.status_code == 413

        # PDF > 4 MB -> 413
        r_pdf = client.post(
            "/documents/upload",
            files={"file": ("gigante.pdf", b"%PDF-" + b"a" * (4 * 1024 * 1024))},
        )
        assert r_pdf.status_code == 413

        # Imagem > 4 MB -> 413
        r_img = client.post(
            "/documents/upload",
            files={"file": ("gigante.jpg", b"\xff\xd8" + b"a" * (4 * 1024 * 1024))},
        )
        assert r_img.status_code == 413

        # Áudio > 4 MB -> 413
        r_aud = client.post(
            "/documents/upload",
            files={"file": ("gigante.mp3", b"a" * (4 * 1024 * 1024 + 1))},
        )
        assert r_aud.status_code == 413


def test_extractors_reject_silent_audio_and_whisper_hallucinations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    np = pytest.importorskip("numpy")
    extractors = pytest.importorskip("src.data_pipeline.extractors")
    dummy = tmp_path / "silencio.wav"
    dummy.write_bytes(b"RIFF0000WAVE")

    # 1) Áudio curto demais (< 0.8s)
    monkeypatch.setattr(
        extractors.whisper.audio,
        "load_audio",
        lambda _p: np.zeros(int(0.4 * 16_000), dtype=np.float32),
    )
    with pytest.raises(ExtractionValidationError, match="curto demais"):
        extractors.transcrever_audio_com_tempos(str(dummy))

    # 2) Áudio longo demais (> 120s)
    monkeypatch.setattr(
        extractors.whisper.audio,
        "load_audio",
        lambda _p: np.full(int(130 * 16_000), 0.1, dtype=np.float32),
    )
    with pytest.raises(ExtractionValidationError, match="2 minutos"):
        extractors.transcrever_audio_com_tempos(str(dummy))

    # 3) Áudio silencioso de 3s -> bloqueado ANTES do Whisper
    monkeypatch.setattr(
        extractors.whisper.audio,
        "load_audio",
        lambda _p: np.zeros(int(3.0 * 16_000), dtype=np.float32),
    )
    with pytest.raises(ExtractionValidationError, match="fala clara"):
        extractors.transcrever_audio_com_tempos(str(dummy))

    # 4) Áudio com sinal mas Whisper devolve apenas alucinação clássica PT-BR
    t = np.linspace(0, 2.0, int(2.0 * 16_000), dtype=np.float32)
    tone = (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    monkeypatch.setattr(extractors.whisper.audio, "load_audio", lambda _p: tone)

    class _FakeWhisper:
        def transcribe(self, *args, **kwargs):
            return {
                "segments": [
                    {
                        "start": 0.0,
                        "end": 1.8,
                        "text": "Obrigado por assistir!",
                        "no_speech_prob": 0.1,
                        "avg_logprob": -0.3,
                        "compression_ratio": 1.2,
                    }
                ]
            }

    monkeypatch.setattr(extractors, "carregar_modelo_whisper", lambda: _FakeWhisper())
    with pytest.raises(ExtractionValidationError, match="fala clara"):
        extractors.transcrever_audio_com_tempos(str(dummy))


def test_extractors_reject_random_photo_without_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    pil_image = pytest.importorskip("PIL.Image")
    pil_draw = pytest.importorskip("PIL.ImageDraw")
    extractors = pytest.importorskip("src.data_pipeline.extractors")
    # Cria uma foto sintética colorida (simulando foto de gato/paisagem sem texto)
    img_path = tmp_path / "gato_aleatorio.jpg"
    img = pil_image.new("RGB", (640, 480), color=(180, 140, 110))
    draw = pil_draw.Draw(img)
    draw.ellipse((180, 100, 460, 380), fill=(95, 70, 55))
    draw.polygon([(200, 140), (240, 60), (280, 120)], fill=(95, 70, 55))
    draw.polygon([(360, 120), (400, 60), (440, 140)], fill=(95, 70, 55))
    img.save(img_path, format="JPEG")

    # Mesmo se RapidOCR retornar caixas vazias ou ruído de baixa confiança, o gate rejeita
    from types import SimpleNamespace

    monkeypatch.setattr(
        extractors,
        "carregar_motor_ocr",
        lambda: (
            lambda *_a, **_k: SimpleNamespace(
                boxes=[[[10, 10], [20, 10], [20, 20], [10, 20]]],
                txts=["~"],
                scores=[0.22],
            )
        ),
    )
    with pytest.raises(ExtractionValidationError, match="texto legível"):
        extractors.extrair_texto_imagem(str(img_path))


def test_extractors_reject_oversized_pdf_pages_and_docx_zip_bomb(tmp_path: Path):
    pymupdf = pytest.importorskip("pymupdf")
    extractors = pytest.importorskip("src.data_pipeline.extractors")
    # PDF com mais de MAX_PDF_PAGES páginas
    pdf_path = tmp_path / "livro_grande.pdf"
    doc = pymupdf.open()
    for i in range(MAX_PDF_PAGES + 2):
        page = doc.new_page()
        page.insert_text((72, 72), f"Página {i + 1} de conteúdo de teste.")
    doc.save(pdf_path)
    doc.close()

    with pytest.raises(ExtractionValidationError, match=f"{MAX_PDF_PAGES} páginas"):
        extractors.extrair_paginas_pdf(str(pdf_path))

    # DOCX fake (ZIP bomb de razão > 20x)
    bomb_path = tmp_path / "bomb.docx"
    with zipfile.ZipFile(bomb_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "A" * (2 * 1024 * 1024))
    with pytest.raises(ExtractionValidationError, match="descompactar"):
        extractors.extrair_texto_word(str(bomb_path))


def test_upload_quota_and_document_deletion_with_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    qdrant_raw = QdrantClient(":memory:")
    shared = _SharedQdrant(qdrant_raw)
    monkeypatch.setattr(retrieval, "get_client", lambda *a, **k: shared)
    monkeypatch.setattr(retrieval, "load_embedder", lambda *a, **k: _DummyEmbedder())

    app = create_app(db_path=tmp_path / "quota.db")
    with TestClient(app) as client_a, TestClient(app) as client_b:
        _make_session(client_a)
        _make_session(client_b)

        # Envia exatamente MAX_PRIVATE_DOCUMENTS arquivos
        for idx in range(MAX_PRIVATE_DOCUMENTS):
            res = client_a.post(
                "/documents/upload",
                files={
                    "file": (
                        f"doc_{idx}.txt",
                        f"Documento número {idx}: prazo de entrega em 10/12 às 18h.".encode(),
                    )
                },
            )
            assert res.status_code == 201, res.text

        # O 11º arquivo é bloqueado pela cota da sessão
        over = client_a.post(
            "/documents/upload",
            files={
                "file": (
                    "doc_extra.txt",
                    b"Conteudo extra alem da cota de 10 arquivos da sessao.",
                )
            },
        )
        assert over.status_code == 422
        assert f"Limite de {MAX_PRIVATE_DOCUMENTS}" in over.json()["detail"]

        # Usuário B não consegue deletar arquivo do Usuário A (isolamento LGPD)
        assert client_b.delete("/documents/doc_0.txt").status_code == 404

        # Espelho automático da agenda não pode ser removido manualmente
        assert client_a.delete("/documents/minha_agenda_vezo.txt").status_code == 400

        # Usuário A remove doc_0.txt e consegue enviar doc_extra.txt
        deleted = client_a.delete("/documents/doc_0.txt")
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()["filename"] == "doc_0.txt"
        assert deleted.json()["deleted_points"] >= 1

        after_delete = client_a.post(
            "/documents/upload",
            files={
                "file": (
                    "doc_extra.txt",
                    b"Conteudo novo enviado apos liberar espaco na cota.",
                )
            },
        )
        assert after_delete.status_code == 201, after_delete.text

    qdrant_raw.close()


def test_upload_returns_422_with_friendly_message_when_extractor_rejects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    qdrant_raw = QdrantClient(":memory:")
    shared = _SharedQdrant(qdrant_raw)
    monkeypatch.setattr(retrieval, "get_client", lambda *a, **k: shared)
    monkeypatch.setattr(retrieval, "load_embedder", lambda *a, **k: _DummyEmbedder())

    def _reject(_path: Path):
        raise ExtractionValidationError(
            "Não encontramos texto legível nesta imagem. Envie um print nítido."
        )

    monkeypatch.setattr(ingestion, "extrair_segmentos", _reject)

    app = create_app(db_path=tmp_path / "reject422.db")
    with TestClient(app) as client:
        _make_session(client)
        res = client.post(
            "/documents/upload",
            files={
                "file": ("gato.png", b"\x89PNG\r\n\x1a\nfake-png-bytes", "image/png")
            },
        )
        assert res.status_code == 422
        assert "texto legível" in res.json()["detail"]
        assert client.get("/documents").json() == []

    qdrant_raw.close()


# ---------------------------------------------------------------------------
# Fase 3 (Parte A): Extração tabular em PDFs digitais com pymupdf.find_tables()
# ---------------------------------------------------------------------------


def test_extractors_pdf_digital_tables_markdown_without_duplication(tmp_path: Path):
    pymupdf = pytest.importorskip("pymupdf")
    extractors = pytest.importorskip("src.data_pipeline.extractors")

    pdf_path = tmp_path / "grade_tabular.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    page.insert_text((50, 50), "Grade Horária - Semestre 2026.2", fontsize=13)

    # Desenha tabela 3x4 explícita com bordas e acentuação PT-BR.
    xs = [50, 170, 290, 450, 545]
    ys = [90, 120, 155, 190]
    shape = page.new_shape()
    for x in xs:
        shape.draw_line((x, ys[0]), (x, ys[-1]))
    for y in ys:
        shape.draw_line((xs[0], y), (xs[-1], y))
    shape.finish(color=(0, 0, 0), width=1)
    shape.commit()

    rows = [
        ["Dia", "Horário", "Disciplina", "Sala"],
        ["Terça-Feira", "18:00-19:15", "Cálculo Numérico", "Sala A3"],
        ["Quinta-Feira", "19:30-21:00", "Programação Linear", "Lab B2"],
    ]
    for r_idx, row in enumerate(rows):
        for c_idx, cell_text in enumerate(row):
            rect = pymupdf.Rect(
                xs[c_idx] + 4, ys[r_idx] + 4, xs[c_idx + 1] - 4, ys[r_idx + 1] - 4
            )
            page.insert_textbox(rect, cell_text, fontsize=10)

    page.insert_text((50, 240), "Observação: frequência mínima de 75%.", fontsize=11)
    doc.save(pdf_path)
    doc.close()

    paginas = extractors.extrair_paginas_pdf(str(pdf_path))
    assert len(paginas) == 1
    loc, texto = paginas[0]
    assert loc == "p. 1"

    assert "| Dia | Horário | Disciplina | Sala |" in texto
    assert "| --- | --- | --- | --- |" in texto
    assert "| Terça-Feira | 18:00-19:15 | Cálculo Numérico | Sala A3 |" in texto
    assert "| Quinta-Feira | 19:30-21:00 | Programação Linear | Lab B2 |" in texto

    # Ordem vertical preservada (cabeçalho -> tabela -> rodapé) e zero duplicação.
    idx_header = texto.index("Grade Horária - Semestre 2026.2")
    idx_table = texto.index("| Dia | Horário | Disciplina | Sala |")
    idx_footer = texto.index("Observação: frequência mínima de 75%.")
    assert idx_header < idx_table < idx_footer
    assert texto.count("Cálculo Numérico") == 1
    assert texto.count("Programação Linear") == 1
    assert texto.count("Observação: frequência mínima de 75%.") == 1


def test_extractors_pdf_plain_text_without_tables_preserved(tmp_path: Path):
    pymupdf = pytest.importorskip("pymupdf")
    extractors = pytest.importorskip("src.data_pipeline.extractors")

    pdf_path = tmp_path / "edital_texto.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 72), "Edital de Monitoria 2026.2", fontsize=14)
    page.insert_text(
        (60, 110), "Inscrições abertas até 15/12/2026 no portal acadêmico.", fontsize=11
    )
    doc.save(pdf_path)
    doc.close()

    paginas = extractors.extrair_paginas_pdf(str(pdf_path))
    assert len(paginas) == 1
    _, texto = paginas[0]
    assert "Edital de Monitoria 2026.2" in texto
    assert "Inscrições abertas até 15/12/2026" in texto
    assert "| --- |" not in texto


# ---------------------------------------------------------------------------
# Fase 4: Reconstrução geométrica (x, y) e gate OCR (stdlib pura — roda no CI leve)
# ---------------------------------------------------------------------------


def test_ocr_layout_reconstructs_borderless_table_with_multiline_cells():
    from src.data_pipeline.ocr_layout import OCRBox, extrair_texto_de_caixas_ocr

    boxes = [
        # Título livre acima da tabela
        OCRBox(40, 20, 420, 46, "GRADE SEMANAL DE ROTINA", 0.99),
        # Cabeçalho 4 colunas
        OCRBox(40, 80, 140, 105, "Horário", 0.99),
        OCRBox(200, 80, 360, 105, "Segunda-feira", 0.99),
        OCRBox(420, 80, 560, 105, "Terça-feira", 0.99),
        OCRBox(620, 80, 770, 105, "Quarta-feira", 0.99),
        # Linha 1 (célula multi-linha com col 0 centralizada verticalmente)
        OCRBox(200, 125, 380, 148, "Cálculo Numérico", 0.98),
        OCRBox(420, 125, 580, 148, "Programação Linear", 0.99),
        OCRBox(620, 125, 780, 148, "Cálculo Numérico", 0.98),
        OCRBox(40, 140, 155, 162, "08:00 - 10:00", 0.99),
        OCRBox(200, 152, 310, 174, "Sala B2", 0.97),
        # Linha 2
        OCRBox(40, 200, 155, 222, "10:00 - 12:00", 0.99),
        OCRBox(200, 200, 360, 222, "Redes de Computadores", 0.99),
        OCRBox(420, 200, 560, 222, "Estudo Autônomo", 0.98),
        OCRBox(620, 200, 770, 222, "Redes de Computadores", 0.99),
    ]
    texto = extrair_texto_de_caixas_ocr(boxes, img_w=900)
    assert "GRADE SEMANAL DE ROTINA" in texto
    assert "| Horário | Segunda-feira | Terça-feira | Quarta-feira |" in texto
    assert "| --- | --- | --- | --- |" in texto
    assert (
        "| 08:00 - 10:00 | Cálculo Numérico Sala B2 | Programação Linear | Cálculo Numérico |"
        in texto
    )
    assert (
        "| 10:00 - 12:00 | Redes de Computadores | Estudo Autônomo | Redes de Computadores |"
        in texto
    )


def test_ocr_layout_reconstructs_side_by_side_cards_and_rejects_noise():
    from src.data_pipeline.ocr_layout import OCRBox, extrair_texto_de_caixas_ocr

    cards_boxes = [
        # Card 1 (x=20..260)
        OCRBox(20, 30, 180, 50, "ATIVIDADE IMERSIVA", 0.98),
        OCRBox(20, 65, 250, 85, "Horário: Quarta-feira das 18:00 às 19:00", 0.99),
        OCRBox(20, 105, 240, 125, "Fundamentos de Redes", 0.99),
        OCRBox(20, 140, 230, 160, "Início: 12/10/2026 Encerra: 19/12/2026", 0.99),
        # Card 2 (x=340..580)
        OCRBox(340, 30, 500, 50, "ATIVIDADE IMERSIVA", 0.98),
        OCRBox(340, 65, 570, 85, "Horário: Sexta-feira das 19:30 às 20:45", 0.98),
        OCRBox(340, 105, 560, 125, "Métricas de Projetos", 0.99),
        OCRBox(340, 140, 550, 160, "Início: 12/10/2026 Encerra: 19/12/2026", 0.99),
        # Card 3 (x=660..900)
        OCRBox(660, 30, 820, 50, "ATIVIDADE IMERSIVA", 0.98),
        OCRBox(660, 65, 890, 85, "Horário: Quarta-feira das 19:30 às 20:45", 0.99),
        OCRBox(660, 105, 880, 125, "Testes de Software", 0.99),
        OCRBox(660, 140, 870, 160, "Início: 12/10/2026 Encerra: 19/12/2026", 0.99),
    ]
    texto = extrair_texto_de_caixas_ocr(cards_boxes, img_w=960)
    assert "[Card 1]" in texto and "[Card 2]" in texto and "[Card 3]" in texto
    assert texto.index("Fundamentos de Redes") < texto.index("[Card 2]")
    assert texto.index("Sexta-feira") < texto.index("[Card 3]")

    # Gate anti-foto-sem-texto rejeita lista vazia ou ruído de baixa confiança
    with pytest.raises(ExtractionValidationError, match="texto legível"):
        extrair_texto_de_caixas_ocr([], img_w=640)
    with pytest.raises(ExtractionValidationError, match="texto legível"):
        extrair_texto_de_caixas_ocr(
            [OCRBox(10, 10, 40, 30, "a~|", 0.25), OCRBox(50, 10, 80, 30, "...", 0.40)],
            img_w=640,
        )
