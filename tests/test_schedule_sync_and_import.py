"""Testes do espelho da Agenda no Qdrant privado e importação documental com confirmação."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from src.api.document_import import (
    RawDocumentScheduleExtraction,
    RawExtractedOperation,
    audit_extracted_operations,
)
from src.api.main import create_app
from src.api.schedule_sync import (
    PRIVATE_COLLECTION,
    SCHEDULE_MIRROR_SOURCE,
    ScheduleMirrorSyncer,
    build_schedule_mirror_markdown,
)
from src.api.schemas import ScheduleItemResponse, SessionPreferences
from src.core.schemas import StudyGoal

BRT = timezone(timedelta(hours=-3))


class _Vec(list):
    def tolist(self) -> list[float]:
        return list(self)


class _FakeEmbedder:
    """Embedder determinístico leve (384d) para testes sem download de modelo."""

    class _Tokenizer:
        def encode(self, text: str, add_special_tokens: bool = True) -> list[int]:
            return list(range(len(text.split()) + (2 if add_special_tokens else 0)))

    tokenizer = _Tokenizer()

    def _vec(self, text: str) -> _Vec:
        low = text.casefold()
        vec = [0.0] * 384
        if "residência" in low or "residencia" in low:
            vec[0] = 1.0
        elif "feriado" in low:
            vec[1] = 1.0
        elif "econometria" in low:
            vec[2] = 1.0
        elif "deploy" in low:
            vec[3] = 1.0
        else:
            vec[4] = 1.0
        return _Vec(vec)

    def encode(self, sentences: str | list[str], **_kwargs: Any) -> Any:
        if isinstance(sentences, str):
            return self._vec(sentences)
        return [self._vec(s) for s in sentences]


class _FakeImportLLM:
    def __init__(self, response: RawDocumentScheduleExtraction) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def complete(
        self, role: str, instructions: str, payload: dict[str, Any], schema: Any
    ):
        self.calls.append({"role": role, "payload": payload})
        return schema.model_validate(self.response.model_dump())


def _create_session(client: TestClient, **body: Any) -> dict[str, Any]:
    payload = {"consent_accepted": True, **body}
    resp = client.post("/sessions", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_schedule_mirror_markdown_includes_reference_date_sleep_items_and_goals():
    prefs = SessionPreferences(
        timezone="America/Sao_Paulo",
        sleep_start=time(23, 0),
        sleep_end=time(6, 0),
    )
    items = [
        ScheduleItemResponse(
            item_id="itm-1",
            start=datetime(2026, 11, 30, 8, 0, tzinfo=BRT),
            end=datetime(2026, 11, 30, 12, 0, tzinfo=BRT),
            label="Residência IA",
            kind="class",
            fixed=True,
            modality="presencial",
            created_at="2026-11-29T12:00:00Z",
            updated_at="2026-11-29T12:00:00Z",
        )
    ]
    goals = [
        StudyGoal(
            goal_id="g-deploy",
            title="Deploy do Vezo",
            duration_minutes=180,
            deadline=datetime(2026, 12, 4, 18, 0, tzinfo=BRT),
            priority=5,
        )
    ]

    md1 = build_schedule_mirror_markdown(
        items=items,
        goals=goals,
        preferences=prefs,
        now=datetime(2026, 11, 29, 12, 5, tzinfo=BRT),
    )
    md2 = build_schedule_mirror_markdown(
        items=items,
        goals=goals,
        preferences=prefs,
        now=datetime(2026, 11, 29, 18, 45, tzinfo=BRT),
    )

    # Estável ao longo do mesmo dia civil (não dispara reindexação por minuto)
    assert md1 == md2
    assert "Domingo, 29/11/2026" in md1
    assert "23:00 às 06:00" in md1
    assert "Residência IA" in md1
    assert "Segunda-feira 30/11/2026 08:00–12:00" in md1
    assert "Deploy do Vezo" in md1


def test_schedule_mirror_syncer_indexes_caches_updates_and_cleans_on_empty():
    db = QdrantClient(":memory:")
    real_close = db.close
    db.close = lambda: None  # type: ignore[method-assign]

    embedder = _FakeEmbedder()
    syncer = ScheduleMirrorSyncer(
        client_factory=lambda **_kw: db,
        embedder_factory=lambda: embedder,
    )
    prefs = SessionPreferences(sleep_start=time(23, 0), sleep_end=time(6, 0))
    now = datetime(2026, 11, 29, 12, 0, tzinfo=BRT)
    item = ScheduleItemResponse(
        item_id="itm-1",
        start=datetime(2026, 12, 2, 8, 0, tzinfo=BRT),
        end=datetime(2026, 12, 2, 18, 0, tzinfo=BRT),
        label="Residência Quarta",
        kind="class",
        fixed=True,
        modality="presencial",
        created_at="2026-11-29T12:00:00Z",
        updated_at="2026-11-29T12:00:00Z",
    )

    try:
        # 1. Primeira sincronização indexa
        assert (
            syncer.sync(
                session_id="sess-1",
                items=[item],
                goals=[],
                preferences=prefs,
                now=now,
            )
            is True
        )
        points, _ = db.scroll(PRIVATE_COLLECTION, with_payload=True)
        assert len(points) >= 1
        assert all(p.payload["source"] == SCHEDULE_MIRROR_SOURCE for p in points)
        assert all(p.payload["user_id"] == "sess-1" for p in points)

        # 2. Chamada repetida com mesmo estado usa cache (False)
        assert (
            syncer.sync(
                session_id="sess-1",
                items=[item],
                goals=[],
                preferences=prefs,
                now=now,
            )
            is False
        )

        # 3. Agenda vazia remove todos os pontos do espelho (zero lixo)
        assert (
            syncer.sync(
                session_id="sess-1",
                items=[],
                goals=[],
                preferences=prefs,
                now=now,
            )
            is True
        )
        points_after, _ = db.scroll(PRIVATE_COLLECTION, with_payload=True)
        assert points_after == []
    finally:
        real_close()


def test_audit_extracted_operations_blocks_sleep_duplicates_invalid_and_foreign_ids():
    prefs = SessionPreferences(
        timezone="America/Sao_Paulo",
        sleep_start=time(23, 0),
        sleep_end=time(6, 0),
    )
    existing = [
        ScheduleItemResponse(
            item_id="itm-res-seg",
            start=datetime(2026, 11, 30, 8, 0, tzinfo=BRT),
            end=datetime(2026, 11, 30, 12, 0, tzinfo=BRT),
            label="Residência",
            kind="class",
            fixed=True,
            modality="presencial",
            created_at="2026-11-29T12:00:00Z",
            updated_at="2026-11-29T12:00:00Z",
        )
    ]

    raw_ops = [
        # Válido: adicionar aula online
        RawExtractedOperation(
            action="add",
            reason="Consta na tabela de aulas online",
            label="Aula Online de IA",
            start_iso="2026-12-01T19:00:00-03:00",
            end_iso="2026-12-01T21:00:00-03:00",
            kind="class",
            modality="remoto",
        ),
        # Bloqueado: invade sono protegido (02h-04h)
        RawExtractedOperation(
            action="add",
            reason="Horário de madrugada",
            label="Estudo Madrugada",
            start_iso="2026-12-01T02:00:00-03:00",
            end_iso="2026-12-01T04:00:00-03:00",
            kind="study",
        ),
        # Bloqueado: duplicata exata do item já existente
        RawExtractedOperation(
            action="add",
            reason="Duplicado",
            label="  residência ",
            start_iso="2026-11-30T08:00:00-03:00",
            end_iso="2026-11-30T12:00:00-03:00",
            kind="class",
        ),
        # Bloqueado: target_item_id de outra sessão / inexistente
        RawExtractedOperation(
            action="remove",
            reason="Tentativa em ID inexistente",
            target_item_id="itm-desconhecido",
        ),
        # Válido: remover residência de segunda por feriado
        RawExtractedOperation(
            action="remove",
            reason="Áudio informa feriado na segunda 30/11",
            target_item_id="itm-res-seg",
        ),
    ]

    validated, warnings = audit_extracted_operations(
        raw_ops, existing_items=existing, preferences=prefs
    )

    assert len(validated) == 2
    assert validated[0].action == "add"
    assert validated[0].item is not None
    assert validated[0].item.label == "Aula Online de IA"
    assert validated[1].action == "remove"
    assert validated[1].target_item_id == "itm-res-seg"
    assert len(warnings) == 3
    assert any("sono protegido" in w for w in warnings)
    assert any("já existir" in w for w in warnings)
    assert any("não encontrado" in w for w in warnings)


def test_document_extract_and_confirm_import_end_to_end(tmp_path: Path):
    now = datetime(2026, 11, 29, 12, 0, tzinfo=BRT)

    holder: dict[str, Any] = {}

    def make_llm() -> _FakeImportLLM:
        return holder["llm"]

    app = create_app(
        db_path=tmp_path / "import_test.db",
        now_provider=lambda: now,
        import_llm_provider=make_llm,
        document_reader=lambda _sid, fname: (
            "Tabela: Aula Online Terça 01/12 19:00-21:00. "
            "Feriado segunda 30/11 sem residência. Sexta 04/12 será remoto."
            if fname == "rotina_aviso.png"
            else ""
        ),
    )

    with TestClient(app) as client:
        _create_session(client, sleep_start="23:00:00", sleep_end="06:00:00")

        # Cadastra Residência segunda (30/11) e sexta (04/12)
        seg = client.post(
            "/schedule",
            json={
                "start": "2026-11-30T08:00:00-03:00",
                "end": "2026-11-30T12:00:00-03:00",
                "label": "Residência Segunda",
                "kind": "class",
                "fixed": True,
                "modality": "presencial",
            },
        )
        assert seg.status_code == 201
        seg_id = seg.json()["item_id"]

        sex = client.post(
            "/schedule",
            json={
                "start": "2026-12-04T08:00:00-03:00",
                "end": "2026-12-04T12:00:00-03:00",
                "label": "Residência Sexta",
                "kind": "class",
                "fixed": True,
                "modality": "presencial",
            },
        )
        assert sex.status_code == 201
        sex_id = sex.json()["item_id"]

        # Upload com nome reservado do espelho é bloqueado (HTTP 400)
        reserved = client.post(
            "/documents/upload",
            files={"file": (SCHEDULE_MIRROR_SOURCE, b"texto", "text/plain")},
        )
        assert reserved.status_code == 400

        # Configura resposta do LLM com add + update + remove + item proibido no sono
        holder["llm"] = _FakeImportLLM(
            RawDocumentScheduleExtraction(
                summary="Extraídos 3 ajustes válidos a partir de rotina_aviso.png.",
                operations=[
                    RawExtractedOperation(
                        action="add",
                        reason="Aula online encontrada no print",
                        label="Aula Online Faculdade",
                        start_iso="2026-12-01T19:00:00-03:00",
                        end_iso="2026-12-01T21:00:00-03:00",
                        kind="class",
                        modality="remoto",
                    ),
                    RawExtractedOperation(
                        action="update",
                        reason="Aviso informa home office na sexta",
                        target_item_id=sex_id,
                        modality="remoto",
                    ),
                    RawExtractedOperation(
                        action="remove",
                        reason="Feriado na segunda 30/11",
                        target_item_id=seg_id,
                    ),
                    RawExtractedOperation(
                        action="add",
                        reason="Invasão de sono que deve ser bloqueada",
                        label="Aula 03h",
                        start_iso="2026-12-02T03:00:00-03:00",
                        end_iso="2026-12-02T04:00:00-03:00",
                        kind="class",
                    ),
                ],
            )
        )

        extracted = client.post(
            "/documents/extract-schedule", json={"filename": "rotina_aviso.png"}
        )
        assert extracted.status_code == 200, extracted.text
        prop = extracted.json()
        assert prop["status"] == "pending"
        assert prop["requires_confirmation"] is True
        assert prop["proposal_id"] is not None
        assert len(prop["operations"]) == 3
        assert len(prop["warnings"]) == 1

        # Antes de confirmar, agenda permanece INTACTA (2 itens originais)
        before_items = client.get("/schedule").json()["items"]
        assert {i["item_id"] for i in before_items} == {seg_id, sex_id}

        # Confirmação aplica atomicamente add + update + remove
        confirmed = client.post(f"/schedule/imports/{prop['proposal_id']}/confirm")
        assert confirmed.status_code == 200, confirmed.text
        cdata = confirmed.json()
        assert cdata["status"] == "confirmed"
        assert cdata["added_count"] == 1
        assert cdata["updated_count"] == 1
        assert cdata["removed_count"] == 1

        after_items = client.get("/schedule").json()["items"]
        assert len(after_items) == 2
        by_label = {i["label"]: i for i in after_items}
        assert "Residência Segunda" not in by_label
        assert by_label["Residência Sexta"]["modality"] == "remoto"
        assert by_label["Aula Online Faculdade"]["modality"] == "remoto"

        # Reconfirmar a mesma proposta retorna 409
        again = client.post(f"/schedule/imports/{prop['proposal_id']}/confirm")
        assert again.status_code == 409

        # Testar rejeição preservando agenda
        holder["llm"] = _FakeImportLLM(
            RawDocumentScheduleExtraction(
                summary="Sugestão para testar descarte.",
                operations=[
                    RawExtractedOperation(
                        action="add",
                        reason="Teste de descarte",
                        label="Reunião Extra",
                        start_iso="2026-12-03T15:00:00-03:00",
                        end_iso="2026-12-03T16:00:00-03:00",
                        kind="other",
                    )
                ],
            )
        )
        ext2 = client.post(
            "/documents/extract-schedule", json={"filename": "rotina_aviso.png"}
        ).json()
        rej = client.post(f"/schedule/imports/{ext2['proposal_id']}/reject")
        assert rej.status_code == 200
        assert rej.json()["status"] == "rejected"
        assert len(client.get("/schedule").json()["items"]) == 2

        # Testar extração vazia (documento sem eventos)
        holder["llm"] = _FakeImportLLM(
            RawDocumentScheduleExtraction(
                summary="Nenhum horário encontrado neste documento.",
                operations=[],
            )
        )
        ext3 = client.post(
            "/documents/extract-schedule", json={"filename": "rotina_aviso.png"}
        )
        assert ext3.status_code == 200
        assert ext3.json()["status"] == "empty"
        assert ext3.json()["proposal_id"] is None


def test_private_chat_auto_syncs_schedule_and_hides_mirror_from_documents_list(
    tmp_path: Path, monkeypatch
):
    from src.agents.demo import SimulatedLLM
    from src.data_pipeline import retrieval

    db = QdrantClient(":memory:")
    real_close = db.close
    db.close = lambda: None  # type: ignore[method-assign]

    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("VEZO_ENABLE_RERANKER", "false")
    monkeypatch.setattr(retrieval, "get_client", lambda *_a, **_kw: db)
    monkeypatch.setattr(retrieval, "load_embedder", lambda: _FakeEmbedder())
    monkeypatch.setattr(
        "src.api.dependencies.GroqLLM", lambda *_a, **_kw: SimulatedLLM()
    )

    app = create_app(
        db_path=tmp_path / "sync_chat.db",
        now_provider=lambda: datetime(2026, 11, 29, 12, 0, tzinfo=BRT),
    )

    try:
        with TestClient(app) as client:
            _create_session(client, sleep_start="23:00:00", sleep_end="06:00:00")
            # Cadastra Residência na agenda
            created = client.post(
                "/schedule",
                json={
                    "start": "2026-12-02T08:00:00-03:00",
                    "end": "2026-12-02T18:00:00-03:00",
                    "label": "Residência Quarta",
                    "kind": "class",
                    "fixed": True,
                    "modality": "presencial",
                },
            )
            assert created.status_code == 201

            # Sobe um documento do usuário
            up = client.post(
                "/documents/upload",
                files={
                    "file": (
                        "aviso_feriado.txt",
                        "Segunda-feira é feriado municipal sem residência.".encode(),
                        "text/plain",
                    )
                },
            )
            assert up.status_code == 201

            # Consulta em Meus Documentos dispara sync do espelho da agenda no Qdrant
            chat = client.post(
                "/chat/query",
                json={
                    "question": "Qual é minha aula de residência na semana?",
                    "scope": "private",
                },
            )
            assert chat.status_code == 200, chat.text

            # GET /documents oculta minha_agenda_vezo.txt da lista de uploads do usuário
            docs = client.get("/documents").json()
            assert [d["filename"] for d in docs] == ["aviso_feriado.txt"]

            # Confirma que os dois (upload + espelho da agenda) estão no Qdrant privado
            points, _ = db.scroll(PRIVATE_COLLECTION, with_payload=True)
            sources = {p.payload["source"] for p in points}
            assert "aviso_feriado.txt" in sources
            assert SCHEDULE_MIRROR_SOURCE in sources
    finally:
        real_close()


def test_optimize_spreads_blocks_across_days_and_respects_excluded_dates(
    tmp_path: Path,
):
    now = datetime(2026, 11, 30, 6, 0, tzinfo=BRT)
    app = create_app(
        db_path=tmp_path / "spread_test.db",
        now_provider=lambda: now,
    )
    with TestClient(app) as client:
        _create_session(
            client,
            timezone="America/Sao_Paulo",
            sleep_start="23:00:00",
            sleep_end="06:00:00",
            buffer_minutes=15,
            max_block_minutes=60,
        )
        goals = [
            {
                "goal_id": "g-deploy",
                "title": "Deploy do Vezo",
                "duration_minutes": 120,
                "deadline": "2026-12-04T22:00:00-03:00",
                "priority": 4,
            },
            {
                "goal_id": "g-provas",
                "title": "Estudar provas finais",
                "duration_minutes": 120,
                "deadline": "2026-12-06T22:00:00-03:00",
                "priority": 3,
            },
        ]
        horizon = {
            "start": "2026-11-30T00:00:00-03:00",
            "end": "2026-12-07T00:00:00-03:00",
        }

        # 1. Sem dias excluídos: distribui 4 blocos em 4 dias distintos (não empilha no 1º dia!)
        res1 = client.post(
            "/schedule/optimize",
            json={
                "horizon": horizon,
                "study_goals": goals,
                "spread_across_days": True,
            },
        )
        assert res1.status_code == 200, res1.text
        blocks1 = res1.json()["planning"]["proposed_blocks"]
        assert len(blocks1) == 4
        days1 = {b["start"][:10] for b in blocks1}
        assert len(days1) == 4

        # 2. Excluindo Segunda (30/11) e Terça (01/12): nenhum bloco cai nesses dias!
        res2 = client.post(
            "/schedule/optimize",
            json={
                "horizon": horizon,
                "study_goals": goals,
                "excluded_dates": ["2026-11-30", "2026-12-01"],
                "spread_across_days": True,
            },
        )
        assert res2.status_code == 200, res2.text
        blocks2 = res2.json()["planning"]["proposed_blocks"]
        assert len(blocks2) == 4
        days2 = {b["start"][:10] for b in blocks2}
        assert "2026-11-30" not in days2
        assert "2026-12-01" not in days2

        # 3. Confirmação aplica normalmente mantendo todas as invariantes
        conf = client.post(f"/schedule/proposals/{res2.json()['proposal_id']}/confirm")
        assert conf.status_code == 200, conf.text
        saved_items = client.get("/schedule").json()["items"]
        assert len(saved_items) == 4
        assert all(
            i["start"][:10] not in {"2026-11-30", "2026-12-01"} for i in saved_items
        )

        # 4. Adicionar imprevisto (ex.: dentista UBS) em cima do primeiro bloco de estudo:
        #    rebalanceia o bloco afetado E, ao confirmar, registra o imprevisto fixo na agenda!
        first_study = saved_items[0]
        realloc = client.post(
            "/schedule/reallocate",
            json={
                "horizon": horizon,
                "disruptions": [
                    {
                        "label": "Consulta dentista na UBS",
                        "kind": "other",
                        "fixed": True,
                        "modality": "presencial",
                        "buffer_before_minutes": 15,
                        "buffer_after_minutes": 15,
                        "start": (
                            datetime.fromisoformat(first_study["start"])
                            + timedelta(minutes=15)
                        ).isoformat(),
                        "end": first_study["end"],
                    }
                ],
                "study_goals": goals,
            },
        )
        assert realloc.status_code == 200, realloc.text
        rdata = realloc.json()
        assert rdata["rebalance"]["diff"]["moved"]
        # Antes de confirmar, a consulta ainda NÃO foi salva
        assert all(
            i["label"] != "Consulta dentista na UBS"
            for i in client.get("/schedule").json()["items"]
        )

        # Após confirmar, a consulta fixa É gravada e o bloco de estudo foi movido
        conf_reb = client.post(f"/schedule/proposals/{rdata['proposal_id']}/confirm")
        assert conf_reb.status_code == 200, conf_reb.text
        final_items = client.get("/schedule").json()["items"]
        ubs_items = [i for i in final_items if i["label"] == "Consulta dentista na UBS"]
        assert len(ubs_items) == 1
        assert ubs_items[0]["fixed"] is True
        assert ubs_items[0]["buffer_before_minutes"] == 15
        study_after = [i for i in final_items if not i["fixed"]]
        assert len(study_after) == 4
        assert all(i["start"] != first_study["start"] for i in study_after)


def test_chat_text_command_extracts_and_confirms_schedule_change(tmp_path: Path):
    now = datetime(2026, 11, 29, 12, 0, tzinfo=BRT)
    fake_llm = _FakeImportLLM(
        RawDocumentScheduleExtraction(
            summary="Propondo adicionar consulta na UBS na segunda 30/11 das 08:00 às 09:00.",
            operations=[
                RawExtractedOperation(
                    action="add",
                    reason="Pedido direto pelo chat",
                    label="Consulta na UBS",
                    start_iso="2026-11-30T08:00:00-03:00",
                    end_iso="2026-11-30T09:00:00-03:00",
                    kind="other",
                    modality="presencial",
                )
            ],
        )
    )
    app = create_app(
        db_path=tmp_path / "chat_cmd.db",
        now_provider=lambda: now,
        import_llm_provider=lambda: fake_llm,
    )
    with TestClient(app) as client:
        _create_session(client, sleep_start="23:00:00", sleep_end="06:00:00")
        resp = client.post(
            "/schedule/imports/from-message",
            json={"message": "Marca consulta na UBS amanhã das 08h às 09h"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["status"] == "pending"
        assert data["requires_confirmation"] is True
        assert data["filename"] == "Mensagem no chat"
        assert len(data["operations"]) == 1
        assert client.get("/schedule").json()["items"] == []

        conf = client.post(f"/schedule/imports/{data['proposal_id']}/confirm")
        assert conf.status_code == 200, conf.text
        items = client.get("/schedule").json()["items"]
        assert len(items) == 1
        assert items[0]["label"] == "Consulta na UBS"

        history = client.get("/chat/history").json()
        assert len(history) == 2
        assert history[0]["role"] == "user"
        assert history[1]["role"] == "assistant"


def test_local_qdrant_client_pool_is_thread_safe(tmp_path: Path, monkeypatch) -> None:
    """BUG-01: múltiplas threads abrindo o Qdrant local em disco não causam erro de lock."""
    from concurrent.futures import ThreadPoolExecutor

    from src.data_pipeline.retrieval import close_local_clients, get_client

    monkeypatch.delenv("QDRANT_URL", raising=False)
    qdrant_dir = tmp_path / "qdrant_concurrent"

    def _worker(_idx: int) -> bool:
        client = get_client(local_path=qdrant_dir, create_if_missing=True)
        try:
            return not client.collection_exists("vezo_user_private")
        finally:
            client.close()

    try:
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(_worker, range(10)))
        assert all(results)
    finally:
        close_local_clients()


def test_extract_schedule_passes_explicit_relative_dates_across_month_boundary() -> (
    None
):
    """BUG-02: payload/instruções explicitam hoje, amanhã e depois de amanhã na virada de mês."""
    from src.api.document_import import (
        RawDocumentScheduleExtraction,
        extract_schedule_from_document_text,
    )

    tz = ZoneInfo("America/Sao_Paulo")
    captured: dict[str, Any] = {}

    class _CapturingLLM:
        def complete(self, role, instructions, payload, schema):
            captured["instructions"] = instructions
            captured["payload"] = payload
            return RawDocumentScheduleExtraction(
                summary="Nenhuma alteração.", operations=[]
            )

    prefs = SessionPreferences(timezone="America/Sao_Paulo")
    now = datetime(2026, 11, 29, 18, 20, tzinfo=tz)
    extract_schedule_from_document_text(
        _CapturingLLM(),  # type: ignore[arg-type]
        filename="Mensagem no chat",
        document_text="Marca revisão de redes amanhã das 19h às 20h",
        existing_items=[],
        preferences=prefs,
        now=now,
    )
    rel = captured["payload"]["relative_dates"]
    assert rel["hoje"].startswith("2026-11-29")
    assert rel["amanha"].startswith("2026-11-30")
    assert rel["depois_de_amanha"].startswith("2026-12-01")
    assert captured["payload"]["source_kind"] == "chat_message"
    assert "2026-11-30" in captured["instructions"]
    assert "Solicitado na mensagem do chat" in captured["instructions"]


def test_reallocate_reasons_use_human_pt_dates_not_raw_iso() -> None:
    """BUG-04: resumo de rebalanceamento não vaza timestamps ISO crus para o usuário."""
    import re

    from src.core.planning import rebalance
    from src.core.schemas import (
        Interval,
        ProposedBlock,
        RebalanceRequest,
        ScheduleSlot,
        StudyGoal,
    )

    tz = ZoneInfo("America/Sao_Paulo")
    req = RebalanceRequest(
        timezone="America/Sao_Paulo",
        sleep_start=time(22, 0),
        sleep_end=time(6, 0),
        horizon=Interval(
            start=datetime(2026, 11, 30, 0, 0, tzinfo=tz),
            end=datetime(2026, 12, 3, 23, 59, tzinfo=tz),
        ),
        schedule_slots=[],
        existing_blocks=[
            ProposedBlock(
                goal_id="deploy",
                title="Deploy do Vezo",
                start=datetime(2026, 12, 1, 6, 0, tzinfo=tz),
                end=datetime(2026, 12, 1, 7, 0, tzinfo=tz),
            )
        ],
        disruptions=[
            ScheduleSlot(
                start=datetime(2026, 12, 1, 6, 0, tzinfo=tz),
                end=datetime(2026, 12, 1, 7, 0, tzinfo=tz),
                label="Consulta na UBS",
                kind="other",
                fixed=True,
            )
        ],
        study_goals=[
            StudyGoal(
                goal_id="deploy",
                title="Deploy do Vezo",
                duration_minutes=60,
                deadline=datetime(2026, 12, 3, 21, 0, tzinfo=tz),
                priority=4,
            )
        ],
    )
    prop = rebalance(req)
    assert prop.diff.moved
    joined = " ".join(prop.reasons)
    assert not re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", joined)
    assert "ter 01/12 06:00" in joined


def test_schedule_mirror_separates_upcoming_and_completed_history_with_cutoff() -> None:
    """Histórico realizado aparece em seção separada (<=90d) sem misturar com próximos."""
    tz = ZoneInfo("America/Sao_Paulo")
    prefs = SessionPreferences(timezone="America/Sao_Paulo")
    now = datetime(2026, 11, 29, 19, 0, tzinfo=tz)
    items = [
        # Mais antigo que 90 dias -> fora do espelho RAG (evita poluir Top-3)
        ScheduleItemResponse(
            item_id="old-1",
            label="Prova Antiga",
            kind="class",
            fixed=True,
            modality="presencial",
            start=datetime(2026, 7, 1, 9, 0, tzinfo=tz),
            end=datetime(2026, 7, 1, 11, 0, tzinfo=tz),
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
        ),
        # Realizado recentemente -> seção de histórico
        ScheduleItemResponse(
            item_id="past-1",
            label="Consulta na UBS",
            kind="other",
            fixed=True,
            modality="presencial",
            start=datetime(2026, 11, 20, 8, 0, tzinfo=tz),
            end=datetime(2026, 11, 20, 9, 0, tzinfo=tz),
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
        ),
        # Futuro -> seção de próximos compromissos
        ScheduleItemResponse(
            item_id="fut-1",
            label="Residência Integral",
            kind="work",
            fixed=True,
            modality="presencial",
            start=datetime(2026, 11, 30, 8, 0, tzinfo=tz),
            end=datetime(2026, 11, 30, 18, 0, tzinfo=tz),
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
        ),
    ]
    md = build_schedule_mirror_markdown(
        items=items, goals=[], preferences=prefs, now=now
    )
    assert "## Próximos Compromissos da Agenda" in md
    assert "## Histórico de Compromissos Realizados" in md
    upcoming_part, history_part = md.split("## Histórico de Compromissos Realizados", 1)
    assert "Residência Integral" in upcoming_part
    assert "Consulta na UBS" not in upcoming_part
    assert "Consulta na UBS" in history_part
    assert "Realizado em: Sexta-feira 20/11/2026 08:00–09:00" in history_part
    assert "Prova Antiga" not in md


def test_default_orchestrator_manager_uses_fast_interactive_pacing(monkeypatch) -> None:
    """Pacing interativo padrão reduz espera artificial para 1.5s mantendo override por env."""
    from src.api.dependencies import DefaultOrchestratorManager

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_dummy")
    monkeypatch.delenv("VEZO_LLM_MIN_CALL_INTERVAL", raising=False)
    mgr = DefaultOrchestratorManager()
    assert mgr.get_llm().config.min_call_interval == 1.5

    monkeypatch.setenv("VEZO_LLM_MIN_CALL_INTERVAL", "3.0")
    assert mgr.get_llm().config.min_call_interval == 3.0


def test_extract_schedule_propagates_user_instruction_and_31_day_calendar(
    tmp_path: Path,
) -> None:
    """POST /documents/extract-schedule encaminha user_instruction e calendário de 31 dias."""
    fake_llm = _FakeImportLLM(
        RawDocumentScheduleExtraction(
            summary="Escala mensal filtrada para a residente fictícia.",
            operations=[
                RawExtractedOperation(
                    action="add",
                    reason="Turno manhã estimado (08:00-12:00) filtrado por user_instruction.",
                    label="Plantão Pediatria (Manhã)",
                    start_iso="2026-12-07T08:00:00-03:00",
                    end_iso="2026-12-07T12:00:00-03:00",
                    kind="work",
                    fixed=True,
                    modality="presencial",
                )
            ],
        )
    )
    app = create_app(
        db_path=tmp_path / "vezo.db",
        now_provider=lambda: datetime(2026, 12, 4, 10, 0, tzinfo=BRT),
        import_llm_provider=lambda: fake_llm,
        document_reader=lambda _sid, _fn: (
            "| SP | SEG 07 | TER 08 |\n| --- | --- | --- |\n"
            "| MANHÃ | ANA / CARLA | CARLA |"
        ),
    )
    with TestClient(app) as client:
        _create_session(client, sleep_start="23:00:00", sleep_end="06:00:00")
        resp = client.post(
            "/documents/extract-schedule",
            json={
                "filename": "escala_ficticia.jpeg",
                "user_instruction": "Eu sou a Ana; manhã 08h-12h",
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["status"] == "pending"
        assert len(data["operations"]) == 1
        assert len(fake_llm.calls) == 1
        sent_payload = fake_llm.calls[0]["payload"]
        assert sent_payload["user_instruction"] == "Eu sou a Ana; manhã 08h-12h"
        assert len(sent_payload["next_31_days"]) == 31
        assert "07" in sent_payload["dates_by_day_of_month"]
        assert any(
            "2026-12-07" in entry
            for entry in sent_payload["dates_by_day_of_month"]["07"]
        )


def test_extract_from_message_loads_private_document_when_referenced(
    tmp_path: Path,
) -> None:
    """POST /schedule/imports/from-message usa documento privado quando referenciado."""
    fake_llm = _FakeImportLLM(
        RawDocumentScheduleExtraction(
            summary="Provas e aulas do plano de ensino extraídas.",
            operations=[
                RawExtractedOperation(
                    action="add",
                    reason="Prova substitutiva herdando horário de aula (10:00-11:50).",
                    label="Prova Substitutiva — Circuitos",
                    start_iso="2026-12-08T10:00:00-03:00",
                    end_iso="2026-12-08T11:50:00-03:00",
                    kind="class",
                    fixed=True,
                    modality="presencial",
                )
            ],
        )
    )
    app = create_app(
        db_path=tmp_path / "vezo.db",
        now_provider=lambda: datetime(2026, 12, 4, 10, 0, tzinfo=BRT),
        import_llm_provider=lambda: fake_llm,
        document_reader=lambda _sid, fn: (
            "Disciplina: Circuitos. Terça e Quinta 10h às 11h50. Prova Substitutiva: 08/12/2026."
            if fn == "plano_ficticio.pdf"
            else ""
        ),
    )
    with TestClient(app) as client:
        _create_session(client, sleep_start="23:00:00", sleep_end="06:00:00")
        resp = client.post(
            "/schedule/imports/from-message",
            json={
                "message": "Extraia as aulas e provas do plano de ensino",
                "filename": "plano_ficticio.pdf",
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["status"] == "pending"
        assert data["filename"] == "plano_ficticio.pdf"
        assert len(data["operations"]) == 1
        sent_payload = fake_llm.calls[0]["payload"]
        assert "Circuitos" in sent_payload["document_text"]
        assert (
            sent_payload["user_instruction"]
            == "Extraia as aulas e provas do plano de ensino"
        )


def test_grid_prefilter_keeps_only_requested_person_turns() -> None:
    """Pré-filtro determinístico remove dias/turnos de outras pessoas na escala."""
    from src.api.document_import import _filter_structured_grid_by_instruction

    grid_text = "\n".join(
        [
            "[Grade 1 — SP]",
            "- SEG 07 | MANHÃ: SARA / ANA",
            "- SEG 07 | TARDE: SARA / R1",
            "- TER 08 | MANHÃ: SARA / CARLA",
            "- TER 08 | TARDE: CARLA / ANA",
            "- QUA 09 | MANHÃ: ANA / JULIA",
        ]
    )
    filtered = _filter_structured_grid_by_instruction(
        grid_text, "Eu sou a Ana, coloque minha escala na agenda"
    )
    assert "SEG 07 | MANHÃ: SARA / ANA" in filtered
    assert "TER 08 | TARDE: CARLA / ANA" in filtered
    assert "QUA 09 | MANHÃ: ANA / JULIA" in filtered
    assert "SEG 07 | TARDE: SARA / R1" not in filtered
    assert "TER 08 | MANHÃ: SARA / CARLA" not in filtered


def test_document_compactor_drops_visual_calendar_noise_and_keeps_exams() -> None:
    """Compactação preserva cabeçalho, horários e provas de planos de ensino extensos."""
    from src.api.document_import import _compact_document_for_schedule_import

    long_noise = "\n".join(
        [f"Bibliografia item {i}: Texto genérico sem datas." for i in range(120)]
    )
    raw = (
        "Disciplina: ENE9999 - Disciplina Exemplo.\n"
        "Local e Horário: Terça-Feira e Quinta-Feira das 10h às 11h50min.\n"
        f"{long_noise}\n"
        "Prova Substitutiva: 08/12/2026\n"
        "D S T Q Q S S\n"
        "1 2 3 4 5 6 7\n"
    )
    compacted = _compact_document_for_schedule_import(raw, None)
    assert "Terça-Feira e Quinta-Feira das 10h às 11h50min" in compacted
    assert "Prova Substitutiva: 08/12/2026" in compacted
    assert "D S T Q Q S S" not in compacted
    assert len(compacted) < len(raw)


def test_structured_grid_extractor_filters_person_deterministically_without_llm() -> (
    None
):
    """Escala tabular estruturada extrai turnos exatos da pessoa com 0 chamadas ao LLM."""
    from src.api.document_import import extract_schedule_from_document_text

    class _FailIfCalledLLM:
        calls: list[dict[str, Any]] = []

        def complete(self, *_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("Não deveria chamar LLM para grade estruturada")

    tz = ZoneInfo("America/Sao_Paulo")
    prefs = SessionPreferences(
        timezone="America/Sao_Paulo",
        sleep_start=time(23, 0),
        sleep_end=time(6, 0),
    )
    now = datetime(2026, 12, 4, 10, 0, tzinfo=tz)
    grid_text = "\n".join(
        [
            "[Grade 1 — SP]",
            "- SEX 04 | MANHÃ: SARA / ANA",
            "- SEX 04 | TARDE: SARA",
            "- SEG 07 | MANHÃ: SARA / ANA",
            "- SEG 07 | TARDE: SARA / R1",
            "- TER 08 | MANHÃ: SARA / CARLA",
            "- TER 08 | TARDE: CARLA / ANA",
            "- QUA 09 | MANHÃ: ANA / JULIA",
            "- QUA 09 | TARDE: ANA / JULIA",
        ]
    )

    summary, ops, warnings = extract_schedule_from_document_text(
        _FailIfCalledLLM(),  # type: ignore[arg-type]
        filename="escala_ficticia.jpeg",
        document_text=grid_text,
        existing_items=[],
        preferences=prefs,
        now=now,
        user_instruction="Eu sou a Ana; manhã 07h-13h, tarde 13h-19h",
    )
    assert warnings == []
    assert "Ana" in summary
    extracted = [
        (
            op.item.start.strftime("%Y-%m-%d %H:%M"),
            op.item.end.strftime("%H:%M"),
        )
        for op in ops
        if op.item is not None
    ]
    assert extracted == [
        ("2026-12-04 07:00", "13:00"),
        ("2026-12-07 07:00", "13:00"),
        ("2026-12-08 13:00", "19:00"),
        ("2026-12-09 07:00", "13:00"),
        ("2026-12-09 13:00", "19:00"),
    ]


def test_structured_grid_extractor_prompts_for_name_when_multi_person_without_filter() -> (
    None
):
    """Escala multi-pessoa sem filtro orienta o usuário a informar seu nome."""
    from src.api.document_import import extract_schedule_from_document_text

    class _FailIfCalledLLM:
        calls: list[dict[str, Any]] = []

        def complete(self, *_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("Não deveria chamar LLM sem filtro de nome")

    tz = ZoneInfo("America/Sao_Paulo")
    prefs = SessionPreferences(timezone="America/Sao_Paulo")
    now = datetime(2026, 12, 4, 10, 0, tzinfo=tz)
    grid_text = "\n".join(
        [
            "[Grade 1 — SP]",
            "- SEX 04 | MANHÃ: SARA / ANA",
            "- SEG 07 | MANHÃ: SARA / CARLA",
            "- TER 08 | TARDE: CARLA / ANA",
            "- QUA 09 | MANHÃ: ANA / JULIA",
        ]
    )
    summary, ops, warnings = extract_schedule_from_document_text(
        _FailIfCalledLLM(),  # type: ignore[arg-type]
        filename="escala_ficticia.jpeg",
        document_text=grid_text,
        existing_items=[],
        preferences=prefs,
        now=now,
        user_instruction=None,
    )
    assert ops == []
    assert warnings == []
    assert "nome" in summary.lower()


def test_audit_extracted_operations_drops_past_events_and_replaces_class_with_exam() -> (
    None
):
    """Bloqueia eventos no passado e substitui aula duplicada por prova no mesmo horário."""
    tz = ZoneInfo("America/Sao_Paulo")
    now = datetime(2026, 12, 5, 17, 0, tzinfo=tz)
    prefs = SessionPreferences(
        timezone="America/Sao_Paulo",
        sleep_start=time(23, 0),
        sleep_end=time(6, 0),
    )

    raw_ops = [
        # Passado (outubro) -> deve ser descartado deterministicamente
        RawExtractedOperation(
            action="add",
            reason="Início do semestre",
            label="Fundamentos de Redes de Computadores",
            start_iso="2026-10-12T18:00:00-03:00",
            end_iso="2026-10-12T19:00:00-03:00",
            kind="class",
            modality="remoto",
        ),
        # Aula na terça 08/12 10:00–11:50 -> deve ser substituída pela PS abaixo
        RawExtractedOperation(
            action="add",
            reason="Aula recorrente",
            label="Circuitos Polifásicos — Aula",
            start_iso="2026-12-08T10:00:00-03:00",
            end_iso="2026-12-08T11:50:00-03:00",
            kind="class",
            modality="presencial",
        ),
        # Prova Substitutiva (PS) no mesmo horário -> prevalece sem gerar conflito
        RawExtractedOperation(
            action="add",
            reason="Prova substitutiva",
            label="Circuitos Polifásicos — PS",
            start_iso="2026-12-08T10:00:00-03:00",
            end_iso="2026-12-08T11:50:00-03:00",
            kind="class",
            modality="presencial",
        ),
        # Aula futura válida na quinta 10/12 -> mantida
        RawExtractedOperation(
            action="add",
            reason="Aula recorrente",
            label="Circuitos Polifásicos — Aula",
            start_iso="2026-12-10T10:00:00-03:00",
            end_iso="2026-12-10T11:50:00-03:00",
            kind="class",
            modality="presencial",
        ),
    ]

    validated, warnings = audit_extracted_operations(
        raw_ops,
        existing_items=[],
        preferences=prefs,
        now=now,
    )
    labels_and_dates = [
        (op.item.label, op.item.start.strftime("%Y-%m-%d %H:%M"))
        for op in validated
        if op.item is not None
    ]
    assert labels_and_dates == [
        ("Circuitos Polifásicos — PS", "2026-12-08 10:00"),
        ("Circuitos Polifásicos — Aula", "2026-12-10 10:00"),
    ]
    assert any("já passou" in w for w in warnings)
    assert any("substituída pela avaliação" in w for w in warnings)


def test_audit_does_not_treat_software_testing_course_as_exam() -> None:
    """Disciplinas com 'Teste' no nome (ex.: Processos de Teste de Software) não são provas."""
    tz = ZoneInfo("America/Sao_Paulo")
    now = datetime(2026, 12, 5, 18, 0, tzinfo=tz)
    prefs = SessionPreferences(timezone="America/Sao_Paulo")
    raw_ops = [
        RawExtractedOperation(
            action="add",
            reason="Aula imersiva",
            label="Métricas e Gerenciamento Quantitativo",
            start_iso="2026-12-11T19:30:00-03:00",
            end_iso="2026-12-11T20:45:00-03:00",
            kind="class",
            modality="remoto",
        ),
        RawExtractedOperation(
            action="add",
            reason="Aula imersiva",
            label="Processos de Teste de Software",
            start_iso="2026-12-11T19:30:00-03:00",
            end_iso="2026-12-11T20:45:00-03:00",
            kind="class",
            modality="remoto",
        ),
    ]
    validated, warnings = audit_extracted_operations(
        raw_ops,
        existing_items=[],
        preferences=prefs,
        now=now,
    )
    assert len(validated) == 2
    assert warnings == []


def test_ocr_layout_preserves_weekday_tokens_and_passes_gate() -> None:
    """Dias da semana com acento e horários passam pelo gate e layout (x, y) sem perda."""
    from src.data_pipeline.ocr_layout import OCRBox, extrair_texto_de_caixas_ocr

    boxes = [
        OCRBox(20, 20, 360, 44, "Horário: Quarta-feira das 18:00:00 às 19:00:00", 0.99),
        OCRBox(20, 56, 300, 80, "Fundamentos de Redes de Computadores", 0.98),
        OCRBox(20, 92, 340, 116, "Horário: Sexta-feira das 19:30:00 às 20:45:00", 0.98),
    ]
    text = extrair_texto_de_caixas_ocr(boxes, img_w=600)
    assert "Quarta-feira" in text
    assert "Sexta-feira" in text
    assert "18:00:00" in text
    assert "Fundamentos de Redes" in text


def test_anti_syllabus_gate_blocks_curriculum_without_calling_llm() -> None:
    """Ementas/grades curriculares sem horário ou data concreta retornam vazio com 0 LLM."""
    from src.api.document_import import (
        RawDocumentScheduleExtraction,
        extract_schedule_from_document_text,
        has_concrete_schedule_signals,
    )

    ementa_texto = (
        "UNIVERSIDADE DE BRASÍLIA — PLANO DE EMENTA\n"
        "Disciplina: Engenharia de Software (Código ENE0289)\n"
        "Semestre: 2026/2 | Carga Horária: 60h (4 créditos)\n"
        "Pré-requisito: O aluno deve ter cursado Algoritmos.\n"
        "Critério de avaliação: P1 (40%), P2 (40%), Projeto (20%).\n"
        "Bibliografia básica: Pressman, Sommerville."
    )
    assert has_concrete_schedule_signals(ementa_texto) is False
    assert (
        has_concrete_schedule_signals(
            "Disciplina: Cálculo 2 | Carga horária: 60 horas semestrais (4 horas semanais)."
        )
        is False
    )
    assert has_concrete_schedule_signals("Aulas Terça e Quinta das 19:00 às 20:40")
    assert has_concrete_schedule_signals(
        "Lembrete: entrega do relatório final na sexta-feira às 18 horas."
    )
    assert has_concrete_schedule_signals(
        "Lembrete: entrega do relatório final na sexta-feira às dezoito horas."
    )
    assert has_concrete_schedule_signals("Reunião de orientação amanhã ao meio-dia.")
    assert has_concrete_schedule_signals("Calendário de provas: P1 15/12, PS 18/12")
    assert has_concrete_schedule_signals("Aviso: não haverá aula na sexta-feira.")
    assert has_concrete_schedule_signals("| SP | SEG 07 | TER 08 |\n| MANHÃ | ANA |")

    class _ExplodingLLM:
        def complete(self, *_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("Gate anti-ementa deveria evitar chamada ao LLM")

    prefs = SessionPreferences(timezone="America/Sao_Paulo")
    now = datetime(2026, 12, 7, 10, 0, tzinfo=BRT)
    summary, ops, warnings = extract_schedule_from_document_text(
        _ExplodingLLM(),  # type: ignore[arg-type]
        filename="ementa_ene0289.pdf",
        document_text=ementa_texto,
        existing_items=[],
        preferences=prefs,
        now=now,
    )
    assert ops == []
    assert warnings == []
    assert "ementa" in summary.casefold()

    # Mensagem direta do chat e documentos com user_instruction nunca são bloqueados.
    calls: list[str] = []

    class _CountingLLM:
        def complete(self, role: str, *_args: Any, **_kwargs: Any) -> Any:
            calls.append(role)
            return RawDocumentScheduleExtraction(summary="Ok.", operations=[])

    extract_schedule_from_document_text(
        _CountingLLM(),  # type: ignore[arg-type]
        filename="Mensagem no chat",
        document_text="Remove minha aula de amanhã",
        existing_items=[],
        preferences=prefs,
        now=now,
    )
    extract_schedule_from_document_text(
        _CountingLLM(),  # type: ignore[arg-type]
        filename="anotacao_livre.txt",
        document_text=ementa_texto,
        existing_items=[],
        preferences=prefs,
        now=now,
        user_instruction="Extraia o que encontrar sobre o projeto",
    )
    assert len(calls) == 2


def test_extract_schedule_expands_recurring_rules_via_recurrence_and_replaces_exam_slot() -> (
    None
):
    """LLM retorna regra semanal compacta; Python expande via recurrence.py e prova substitui aula."""
    from src.api.document_import import (
        RawDocumentScheduleExtraction,
        RawExtractedRecurringRule,
        extract_schedule_from_document_text,
    )

    captured: dict[str, Any] = {}

    class _CompactRuleLLM:
        def complete(
            self, role: str, instructions: str, payload: dict[str, Any], schema: Any
        ):
            captured["instructions"] = instructions
            captured["payload"] = payload
            return RawDocumentScheduleExtraction(
                summary="Extraída disciplina recorrente Cálculo II e prova P2.",
                recurring_rules=[
                    RawExtractedRecurringRule(
                        label="Cálculo II",
                        reason="Aulas semanais de Terça e Quinta no plano de ensino",
                        weekdays=["tue", "thu"],
                        start_time="19:00",
                        end_time="20:40",
                        start_date="2026-08-10",
                        until_date="2026-12-17",
                        kind="class",
                        fixed=True,
                        modality="presencial",
                    )
                ],
                operations=[
                    RawExtractedOperation(
                        action="add",
                        reason="Prova P2 indicada no cronograma",
                        label="Prova P2 — Cálculo II",
                        start_iso="2026-12-15T19:00:00-03:00",
                        end_iso="2026-12-15T20:40:00-03:00",
                        kind="class",
                        fixed=True,
                        modality="presencial",
                    )
                ],
            )

    prefs = SessionPreferences(
        timezone="America/Sao_Paulo",
        sleep_start="23:00:00",
        sleep_end="06:00:00",
    )
    # 2026-12-07 é segunda-feira.
    now = datetime(2026, 12, 7, 10, 0, tzinfo=BRT)
    summary, ops, warnings = extract_schedule_from_document_text(
        _CompactRuleLLM(),  # type: ignore[arg-type]
        filename="plano_calculo2.pdf",
        document_text=(
            "Disciplina: Cálculo II\n"
            "Horário: Terça-feira e Quinta-feira das 19:00 às 20:40\n"
            "Encerra: 17/12/2026\n"
            "Prova P2: 15/12/2026"
        ),
        existing_items=[],
        preferences=prefs,
        now=now,
    )
    assert "Cálculo II" in summary
    assert "dates_by_weekday" not in captured["payload"]
    assert "recurring_rules" in captured["instructions"]

    # Terças/Quintas de 07/12 até 17/12: 08/12 (Ter), 10/12 (Qui), 15/12 (Ter -> Prova P2), 17/12 (Qui)
    assert len(ops) == 4
    by_date = {
        op.item.start.astimezone(BRT).date().isoformat(): op.item.label
        for op in ops
        if op.item is not None
    }
    assert by_date == {
        "2026-12-08": "Cálculo II",
        "2026-12-10": "Cálculo II",
        "2026-12-15": "Prova P2 — Cálculo II",
        "2026-12-17": "Cálculo II",
    }
    assert any("já há avaliação" in w for w in warnings)


def test_expand_recurring_rules_blocks_sleep_and_expired_courses() -> None:
    """Regras recorrentes que invadem sono protegido ou já encerraram são bloqueadas."""
    from src.api.document_import import (
        RawExtractedRecurringRule,
        expand_extracted_recurring_rules,
    )

    prefs = SessionPreferences(
        timezone="America/Sao_Paulo",
        sleep_start="22:00:00",
        sleep_end="06:00:00",
    )
    now = datetime(2026, 12, 7, 10, 0, tzinfo=BRT)
    expanded, warnings = expand_extracted_recurring_rules(
        [
            RawExtractedRecurringRule(
                label="Plantão Madrugada",
                reason="Invade sono",
                weekdays=["mon", "wed"],
                start_time="22:30",
                end_time="23:30",
                kind="work",
            ),
            RawExtractedRecurringRule(
                label="Minicurso Antigo",
                reason="Já encerrou",
                weekdays=["tue"],
                start_time="14:00",
                end_time="16:00",
                until_date="2026-11-30",
                kind="class",
            ),
        ],
        preferences=prefs,
        now=now,
        horizon_days=14,
    )
    assert expanded == []
    assert len(warnings) == 2
    assert any("sono protegido" in w.casefold() for w in warnings)
    assert any("já encerrou" in w.casefold() for w in warnings)


def test_extract_schedule_recovers_when_existing_schedule_distracts_llm() -> None:
    """Agenda preenchida não pode suprimir extração de novo documento com horários concretos."""
    from src.api.document_import import (
        RawDocumentScheduleExtraction,
        RawExtractedRecurringRule,
        extract_schedule_from_document_text,
    )

    seen_payloads: list[dict[str, Any]] = []

    class _DistractedOnceLLM:
        def complete(
            self, role: str, instructions: str, payload: dict[str, Any], schema: Any
        ):
            seen_payloads.append(payload)
            if payload.get("existing_schedule"):
                return RawDocumentScheduleExtraction(
                    summary="Nenhum compromisso recorrente nem evento pontual identificado.",
                    recurring_rules=[],
                    operations=[],
                )
            return RawDocumentScheduleExtraction(
                summary="Extraída disciplina Fundamentos de Redes de Computadores.",
                recurring_rules=[
                    RawExtractedRecurringRule(
                        label="Fundamentos de Redes de Computadores",
                        reason="Atividade imersiva semanal",
                        weekdays=["wed"],
                        start_time="18:00",
                        end_time="19:00",
                        start_date="2026-10-12",
                        until_date="2026-12-19",
                        kind="class",
                        fixed=True,
                        modality="remoto",
                    )
                ],
                operations=[],
            )

    prefs = SessionPreferences(
        timezone="America/Sao_Paulo",
        sleep_start="23:00:00",
        sleep_end="06:00:00",
    )
    now = datetime(2026, 12, 8, 17, 0, tzinfo=BRT)
    # 1 ocorrência dentro da janela de 14 dias e 1 fora (25 dias à frente).
    existing = [
        ScheduleItemResponse(
            item_id="rule:res:2026-12-09",
            label="Residencia IA",
            kind="class",
            start=datetime(2026, 12, 9, 8, 0, tzinfo=BRT),
            end=datetime(2026, 12, 9, 18, 0, tzinfo=BRT),
            fixed=True,
            modality="presencial",
            allow_overlap=True,
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
        ),
        ScheduleItemResponse(
            item_id="rule:res:2027-01-04",
            label="Residencia IA",
            kind="class",
            start=datetime(2027, 1, 4, 8, 0, tzinfo=BRT),
            end=datetime(2027, 1, 4, 18, 0, tzinfo=BRT),
            fixed=True,
            modality="presencial",
            allow_overlap=True,
            created_at=now.isoformat(),
            updated_at=now.isoformat(),
        ),
    ]

    summary, ops, warnings = extract_schedule_from_document_text(
        _DistractedOnceLLM(),  # type: ignore[arg-type]
        filename="grade de aula.png",
        document_text=(
            "[Card 1]\n"
            "Horárlo: Quarta-felra das 18:00:00 às 19:00:00\n"
            "Fundamentos de Redes de Computadores\n"
            "Início: 12/10/2026 Encerra: 19/12/2026"
        ),
        existing_items=existing,
        preferences=prefs,
        now=now,
    )

    assert len(seen_payloads) == 2
    first_keys = list(seen_payloads[0].keys())
    assert first_keys.index("document_text") < first_keys.index("existing_schedule")
    # Janela padrão (14 dias) filtra a ocorrência distante de 2027-01-04 no 1º payload.
    assert len(seen_payloads[0]["existing_schedule"]) == 1
    assert seen_payloads[1]["existing_schedule"] == []
    assert "Fundamentos de Redes" in summary
    assert len(ops) == 2
    assert warnings == []
