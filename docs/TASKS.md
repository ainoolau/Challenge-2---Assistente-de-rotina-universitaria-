# TASKS — Roadmap, Backlog Priorizado e Status do Projeto Vezo

> **Entrega / Congelamento do MVP:** `11/12/2026` · **Apresentação Final (Banca/Pitch):** `14/12/2026`
> **Branch de Integração:** `develop` → Release em `main`
> **Foco da Reta Final:** Higiene & CI Completo → Refatoração Determinística de Recorrência → Upgrade de Extração/OCR → Release `main` & Pitch

---

## 1. Entregas Concluídas (Consolidadas na `develop`)

### Sprint 2 — Base de Conhecimento, Infra e Retrieval
- [x] `TASK-01`: Curadoria e anonimização LGPD de 25 documentos multimodais em `data/samples/` (`DOC-01`–`DOC-25`).
- [x] `TASK-02`: Infraestrutura local via Docker Compose (`infra/docker-compose.yml`: Qdrant `v1.12.1` + MLflow `v2.19.0` + API FastAPI).
- [x] `TASK-03`: Pipeline de extração multimodal (`extractors.py`) e ingestão vetorial idempotente com sanitização PII (`ingestion.py`, `sanitizer.py`, modelo multilíngue 384d).
- [x] `TASK-04`: Documentação da arquitetura do pipeline (`docs/pipeline_arquitetura.md`).
- [x] `TASK-05`: Script executável de retrieval (`scripts/demo_retrieval.py`) e módulo reutilizável (`src/data_pipeline/retrieval.py`).
- [x] Benchmark formal de retrieval (`scripts/evaluate_rag.py` → baseline `Hit@3: 90.9%`, `MRR: 0.7197`).

### Sprint 3 — Benchmark Comparativo LLM vs. RAG
- [x] `TASK-S3-01`: Golden Set oficial (`tests/benchmark_llm_rag_queries.json`, v1.0.0) e contrato JSON Schema (`tests/benchmark_result_schema.json`).
- [x] `TASK-S3-02`: Cenário 1 Zero-Shot (`scripts/scenarios/zero_shot.py`) + execução integral Groq `openai/gpt-oss-20b` (`2048` tokens).
- [x] `TASK-S3-03`: Cenário 3 Naive RAG (`scripts/scenarios/naive_rag.py`) + relatório técnico (`reports/evidencias_cenario3_naive_rag.md`).
- [x] `TASK-S3-04`: Cenário 4 Guardrail RAG (`scripts/scenarios/guardrail_rag.py`, `threshold=0.50`) + relatório técnico (`reports/evidencias_cenario4_guardrail.md`).
- [x] `B-04` (`TASK-S3-05`): Painel comparativo e gráficos dos experimentos consolidados no Portal de Evidências (`docs/portal/evidencias.md` + `reports/figuras/` + `reports/relatorio_reranking_f3_15.md`).

### Sistema Multiagentes + Evolução do RAG (`#80`, `#84`)
- [x] `TASK-F3-09`..`TASK-F3-14`: Contratos Pydantic v2 (`src/agents/schemas.py`), `ResearchAgent`, `AnalysisPlanningAgent`, `ValidationAgent` (2 níveis), `MultiAgentOrchestrator` (máx. 1 correção), motor determinístico compartilhado (`src/core/planning.py`), CLI demonstrável (`scripts/demo_multiagents.py`) e suíte automatizada (`tests/test_multiagents.py`, `tests/test_planning_core.py`).
- [x] `B-01` / `B-02` (`#80`, `INGESTION_VERSION = "3.0.2"`): Chunking estrutural + Contextual Retrieval com orçamento real de `128` tokens (`MAX_EMBEDDING_TOKENS`).
- [x] `B-03` (`#84`): Busca em 2 etapas com Reranking (`Cross-Encoder mmarco-mMiniLMv2-L12-H384-v1`, `alpha=0.50`, limiar `0.24`, `MRR = 0.9318`, `Hit@1 = 90.9%`, `GS-12` 100% bloqueada com 0 LLM).

### Trilha A — Governança de Agentes & CI Modular
- [x] `A-01`: Documentação viva (`PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `TASKS.md`, `MEMORY.md`) e regras em `.agents/rules/AGENTS.md`.
- [x] `A-02`: Subagentes especializados em `.agents/agents/` (`orquestrador`, `frontend`, `produto`, `producao`).
- [x] `A-03`: Agent Skills em `.agents/skills/` (`pr-review`, `rag-pipeline`, `frontend-design`, `web-design-guidelines`).
- [x] `A-04`: CI modular em `.github/workflows/ci.yml` com matrizes (`backend`, `mlops`, `infra`, `frontend`, `runtime`), gate jobs e `$GITHUB_STEP_SUMMARY`.

### Trilha C — Observabilidade MLOps (`src/mlops/`)
- [x] `C-01`..`C-03`: Módulo `src/mlops/tracker.py` + testes `tests/test_mlops.py` registrando métricas de retrieval, latência, pacing (`rate_limit_wait_ms`), tokens, abstenções e validações sem expor segredos ou texto privado.

### Trilha D — Backend API FastAPI, Persistência & RAG Privado (`src/api/`)
- [x] `D-01`..`D-04`: API FastAPI completa (`src/api/main.py`, `storage.py`, `dependencies.py`, `schemas.py`, `schedule_sync.py`, `document_import.py`, `ics_export.py`), RAG privado por sessão (`vezo_user_private`), upload multimodal + áudio ao vivo (`PR #107`), exportação `.ics` (`#70` / `TASK-F4-06`) e testes automatizados.
- [x] **Pacote Pós-QA & Produção (`M-10`, `M-11`, `M-12` — PRs `#112`–`#117`):**
  - Deploy público em produção: **Vercel** (PWA + proxy same-origin `/api/*`) + **Azure Container Apps** (`Brazil South`, `2 vCPU / 4 GiB RAM`, `VEZO_ENABLE_RERANKER=true`) + **Qdrant Cloud** + **Azure Blob Snapshot Sync** (`src/api/blob_sync.py`).
  - **Recorrência semanal real + horários flexíveis por dia** (`schedule_rules`, `schedule_rule_exceptions`, `src/api/recurrence.py`).
  - **Acesso multiplataforma sem PII** via QR Code SVG local + código curto 5 min (`session_tokens`, `pairing_codes`, `/conectar`).
  - **Hardening LGPD & Uploads:** consentimento obrigatório, `DELETE /sessions/me`, limites alinhados à Vercel (`4,5 MB`), gates anti-silêncio Whisper e OCR.
  - **Smoke E2E ao vivo (`10/10 PASS`)** e artefatos da entrega End-to-End (`05/12/2026`).

### Trilha E — Frontend PWA & Portal de Documentação (`frontend/`, `mkdocs.yml`)
- [x] `E-01`..`E-05`: PWA Next.js + Tailwind CSS + shadcn/ui com **paleta oficial 60-30-10** (`tokens.css`), Dark Mode sem FOUC, Splash Screen, Dashboard Hoje/Semana/Mês (`DOM–SAB`), Chat integrado com citações/propostas/upload/gravação de áudio, despoluição visual (`UX-01..UX-05`) e auditoria `web-design-guidelines` + `frontend-design`.
- [x] `TASK-F5-09`: Portal **MkDocs Material** (`mkdocs.yml` + `.github/workflows/docs.yml`) publicado no GitHub Pages.

---

## 2. Reta Final — Ciclo SDD de Fechamento (`07/12 → 11/12/2026` · Apresentação `14/12/2026`)

- [x] `RF-01` (`P0` — Fase 1, `chore/higiene-docs-ci`): Cobrir as 4 suítes recentes no CI (`test_blob_sync.py`, `test_fix_lgpd_uploads_persistence.py`, `test_multiplatform.py`, `test_recurrence.py`), limpar artefatos legados (`observacoes.md`, `src/ui/`, `streamlit`), consolidar `MEMORY.md` e sincronizar `TASKS.md`, `README.md`, `ARCHITECTURE.md`, `PRD.md`, `deploy_mvp.md`, `AGENTS.md` e portal.
- [x] `RF-02` (`P0` — Fase 2, `refactor/import-recurrence`): Refatorar `src/api/document_import.py` para o LLM extrair **regras semanais compactas** + eventos avulsos e delegar 100% da expansão de datas ao motor determinístico (`src/api/recurrence.py` + `src/core/planning.py`), incluindo **gate determinístico anti-ementa** (sinais concretos de dia/data + `HH:MM`).
- [x] `RF-03` (`P0` — Fase 3, `feat/ocr-tables-spike`): Ativar `pymupdf.find_tables()` em PDFs digitais (`extrair_paginas_pdf`) e conduzir **spike A/B** em `data/samples/` (`scripts/benchmark_ocr_ab.py`) comparando Tesseract atual vs. **RapidOCR (`onnxruntime`, `latin_PP-OCRv5_rec_mobile`)** com reconstrução geométrica `(x, y)` → **GO aprovado** (`reports/relatorio_spike_ocr_ab_fase3.md`: `+15%` acentos, `0` dias corrompidos, `63` linhas Markdown em tabelas sem borda, `+18,2 pp Hit@1` no `EVAL_DATASET`, `~60 MB` RSS repouso / `~452 MB` pico).
- [x] `RF-04` (`P1` — Fase 4, `feat/ocr-migration`): Migrado `src/data_pipeline/extractors.py` + `src/data_pipeline/ocr_layout.py` + `Dockerfile` + `requirements.txt` + `pyproject.toml` para **RapidOCR (`onnxruntime`, `latin_PP-OCRv5_rec_mobile`)** em modo híbrido (folha de contato em lote para grades compactas com bordas + reconstrução geométrica `(x, y)` para tabelas sem borda/cards/linhas), removendo 100% de `pytesseract`, `tesseract-ocr`, remendos de prompt e scripts obsoletos, com correção temporal/espelho da agenda no chat (`9892b5d`, `cccb73c`) e 100% dos testes e CI verdes.
- [x] `UX-06` (`P1` — Pós-QA Desktop & Marca, `feat/ux-desktop-week-and-logo`): Painel lateral do Assistente Vezo recolhível/expansível exclusivamente no Desktop (`lg:`, preservando histórico do chat e 100% do layout mobile), visão **Semanal em grade horizontal de 7 colunas (`DOM–SAB`, estilo Microsoft Planner)** com variante compacta de cards (`slot-card.tsx`), **nova logo oficial do Vezo** (`V.` check Limão Siciliano em squircle Roxo) vetorizada em SVG (`vezo-mark.ts`, `vezo-logo.tsx`, `icon-art.tsx`, Splash Screen com animação de desenho do check respeitando `prefers-reduced-motion` e SVGs do portal MkDocs `docs/assets/`), **edição de dias flexíveis em `"Toda a série"`** + card destacado no Onboarding/Dashboard, **Drawer `Planejar` (Metas & Otimização) no topo** (removendo o painel enterrado no rodapé) e ajuste de `badge.tsx:7` (`transition-all`).
- [x] `RF-05` (`P0` — Fase 5, Release & Pitch `#85` — Congelamento antecipado na `main` em `09/12/2026` · Prazo `11/12/2026` · Apresentação `14/12/2026`): Validação completa (`ruff`, `mypy`, `237/237 pytest`, `frontend lint/typecheck/build`, `mkdocs build --strict`, guardrails LGPD), fix pós-QA do espelho da agenda (`PR #127`, `c2abef4`), deploy na Azure Container Apps (`vezo-api`, `db_persistent=true`, `10/10 PASS` no `smoke_e2e.py` + validação ao vivo PWA/RAG/Guardrail/Espelho), PR/merge de release `develop → main` e kit de apresentação (`docs/guia_apresentacao_banca.md`, `docs/manual_testes_qa.md`).

---

## 3. Backlog Plus / Pós-MVP e Cortes Documentados (Ver `docs/MEMORY.md#M-09` e `#M-12`)

- [x] `P2-01` (`#70` / `TASK-F4-06`): Exportação `.ics` (RFC 5545) — **entregue antecipadamente no MVP**.
- [ ] `P2-02`: Integração bidirecional com Google Calendar (OAuth + sincronização somente após confirmação).
- [ ] `P2-03` (`#16` / `TASK-F3-02` — ver `M-04`): Fine-tuning de embeddings (pausado/fora do MVP; chunking estrutural + reranking alcançou `MRR = 0.9318` sem overfitting).
- [ ] `P2-04`: Importação assistida de grades horárias direto do SIGAA / upload mobile via câmera + fallback opcional de VLM sob demanda com ciência explícita do usuário.
- [ ] `P2-05` (`#52` / `TASK-F2-04` — ver `M-09`): Extrator JSON dedicado de datas/horários com origem verificável (adiado para Pós-MVP).
- [ ] `P2-06` (ver `M-12`, decisão de `07/12/2026`): **Busca Híbrida (Dense + BM25/Sparse + RRF + Cross-Encoder)** para códigos exatos de disciplinas (`ENE0289`), siglas de salas e datas `DD/MM`.
- [x] `Corte MVP` (`#53` / `TASK-F2-05` — ver `M-09`): Fixtures sintéticas extras dispensadas no MVP por cobertura P0 existente.
