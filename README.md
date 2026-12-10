<p align="center">
  <img src="docs/assets/vezo-logo.svg" alt="Vezo" width="160" />
</p>

<h1 align="center">Vezo — Assistente de Rotina e Gestão de Tempo Universitária</h1>

<p align="center">
  <strong>Sua rotina, no seu ritmo.</strong><br/>
  Assistente inteligente para universitários em multijornada, combinando RAG Multimodal em 2 etapas, Sistema Multiagentes Auditável, Motor Determinístico de Agenda, Observabilidade MLOps e PWA instalável.
</p>

<p align="center">
  <a href="https://vezo-iota.vercel.app/"><img src="https://img.shields.io/badge/PWA_em_Produção-vezo--iota.vercel.app-4A154B?style=flat-square" alt="PWA em Produção" /></a>
  <a href="https://ainoolau.github.io/Challenge-2---Assistente-de-rotina-universitaria-/"><img src="https://img.shields.io/badge/Documentação_%26_Evidências-MkDocs_Material-4A154B?style=flat-square" alt="Portal MkDocs" /></a>
  <img src="https://img.shields.io/badge/Python-3.11-4A154B?style=flat-square" alt="Python 3.11" />
  <img src="https://img.shields.io/badge/Next.js-PWA_60--30--10-4A154B?style=flat-square" alt="Next.js PWA" />
  <img src="https://img.shields.io/badge/Testes-237_passing-5E7E00?style=flat-square" alt="237 testes passing" />
</p>

---

> **Links Rápidos**
> - **Aplicação em Produção (PWA):** [https://vezo-iota.vercel.app/](https://vezo-iota.vercel.app/)
> - **Portal de Documentação, Guias de Estudo & Evidências:** [https://ainoolau.github.io/Challenge-2---Assistente-de-rotina-universitaria-/](https://ainoolau.github.io/Challenge-2---Assistente-de-rotina-universitaria-/)
> - **Healthcheck da API (Vercel → Azure Brazil South):** [https://vezo-iota.vercel.app/api/health](https://vezo-iota.vercel.app/api/health)
> - **Contexto:** Challenge 2 · Residência em IA (UnB / Instituto Eldorado / Softex) · Big Idea: *Qualidade de Vida*

---

## Visão Geral

Estudantes universitários em **multijornada** conciliam aulas presenciais e remotas, trabalho ou residência, pesquisa, monitorias e deslocamentos, com informações dispersas em PDFs de editais, prints de grades horárias, mensagens e áudios.

O **Vezo** resolve esse problema seguindo um princípio arquitetural rígido: **IA interpreta linguagem; código garante regras.**

- **Respostas fundamentadas em evidências reais:** extração multimodal local (`PyMuPDF` com detecção de tabelas, `RapidOCR ONNX latin` híbrido e `Whisper tiny`), sanitização local de PII (LGPD), busca em 2 etapas no Qdrant (`Bi-Encoder + Cross-Encoder Reranker`), citações literais verificadas em código e bloqueio pré-LLM para perguntas fora de domínio.
- **Proteção determinística da rotina e do sono:** toda aritmética de datas, recorrência semanal, janelas de sono protegido no fuso IANA (incluindo virada de meia-noite e DST), compromissos fixos, buffers e conflitos roda em Python puro (`src/core/planning.py` e `src/api/recurrence.py`), sempre exigindo confirmação humana explícita (`requires_confirmation=True`).
- **Produto pronto para uso diário (Mobile e Desktop):** PWA instalável em produção (**Vercel + Azure Container Apps + Qdrant Cloud + Azure Blob Snapshot Sync**), com Dark Mode, pareamento multiplataforma via QR Code sem PII e exportação `.ics` (RFC 5545).

---

## Principais Resultados e Evidências

| Indicador | Resultado Medido | Referência Técnica |
| :--- | :---: | :--- |
| **Hit@1 / Hit@5 (Golden Set v1.0.0)** | **`90,9%`** / **`100,0%`** | Salto de `+18,2 pp` com Chunking Estrutural `v3.0.2` + Reranking `alpha=0,50` |
| **MRR (Ranking no Golden Set)** | **`0,9318`** | Evolução de `0,7197 → 0,9318` com Cross-Encoder `mmarco-mMiniLMv2-L12-H384-v1` |
| **Bloqueio Fora de Domínio (`GS-12`)** | **`100%` (`0` tokens)** | Barrada pré-LLM com margem positiva limpa (`0,2166 < 0,24 < 0,2667`) |
| **Migração OCR (`Tesseract → RapidOCR`)** | **`+15%` acentos · `0` dias corrompidos** | `63` linhas Markdown em tabelas sem borda; `+18,2 pp Hit@1` no `EVAL_DATASET` |
| **Invasões de Sono / Eventos Fixos** | **`0`** | Auditoria dupla (`audit_plan` + `HTTP 409`) + confirmação obrigatória |
| **Qualidade & Produção Ao Vivo** | **`237` testes · `10/10` Smoke E2E** | 17 suítes `pytest`, CI modular (`24` checks) e `db_persistent=true` na Azure |

Os gráficos comparativos (Zero-Shot vs. Naive RAG vs. Guardrail RAG), o estudo de ablação do reranker e o Spike A/B de OCR estão consolidados no [Painel de Evidências & Métricas](docs/portal/evidencias.md).

---

## Funcionalidades Entregues no MVP

- **Agenda com Recorrência Semanal Real:** compromissos avulsos e séries semanais (`schedule_rules` + exceções `skip`/`override`) com horários, modalidades (`presencial`, `remoto`, `hibrido`) e buffers de deslocamento configuráveis por dia da semana.
- **Proteção de Qualidade de Vida (Sono):** bloqueio determinístico no backend (`HTTP 409`) e 4 faixas graduadas de saúde na interface (`Acordar → Dormir`), impedindo alocações na madrugada.
- **Planejamento & Rebalanceamento Determinístico:** Drawer `Planejar` para cadastrar metas de estudo, gerar propostas em blocos sustentáveis (`30–60 min`) ou rebalancear blocos flexíveis diante de imprevistos, com visualização em borda tracejada e confirmação explícita.
- **Assistente Multiagentes + RAG Privado + Áudio ao Vivo:** chat recolhível (escopos `Meus Documentos` e `Base Demo`) com upload multimodal (PDF, imagens, Word, TXT e áudios), gravação direta pelo microfone do navegador, espelho automático da agenda (`minha_agenda_vezo.txt`) e citações literais clicáveis.
- **Importação Determinística de Grades e Documentos:** gate pré-LLM anti-ementa (`has_concrete_schedule_signals`), extração de regras semanais compactas pelo LLM (~70% menos tokens) e expansão de 100% das datas em código Python, sempre sujeita à revisão do usuário.
- **Acesso Multiplataforma Zero-PII:** conexão entre celular e computador via **QR Code SVG gerado localmente** (ISO/IEC 18004) e código curto de uso único com TTL de 5 minutos (`/conectar`), sem exigir conta, e-mail ou senha, com revogação granular de dispositivos e revogação total LGPD (`DELETE /sessions/me`).
- **PWA 60-30-10, Dark Mode & Exportação `.ics`:** identidade visual própria (Cinza Concreto `#F4F5F6`, Roxo Vibrante `#4A154B`, Limão Siciliano `#C4E834`), Dark Mode sem FOUC, visão semanal em grade horizontal de 7 colunas no Desktop (`DOM–SAB`) e exportação padrão RFC 5545 para Google Agenda, Apple Calendar e Outlook.

---

## Arquitetura Ponta a Ponta

```mermaid
flowchart LR
    User["Estudante (Celular PWA / Desktop)"] --> Vercel["Vercel — PWA Next.js + shadcn/ui<br/>Proxy Same-Origin /api/*"]
    Vercel -->|"HTTPS · Cookie HttpOnly"| API["Azure Container Apps (Brazil South)<br/>FastAPI · 2 vCPU / 4 GiB RAM"]

    subgraph Core["Núcleo Determinístico & Multiagentes"]
        API --> Plan["Motor de Agenda & Recorrência<br/>src/core/planning.py + recurrence.py"]
        API --> Ext["Extração Multimodal Local<br/>PyMuPDF · RapidOCR ONNX · Whisper"]
        API --> Orch["MultiAgentOrchestrator (3 agentes)<br/>Research · AnalysisPlanning · Validation"]
    end

    subgraph Data["Dados, Persistência & Observabilidade"]
        API --> DB[("SQLite + Azure Blob Snapshot Sync<br/>db_persistent = true")]
        Orch --> Qdrant[("Qdrant Cloud (sa-east-1)<br/>Base Demo (265 chunks) + Privado LGPD")]
        Orch --> Groq["Groq Cloud<br/>openai/gpt-oss-20b"]
        Orch --> MLflow[("MLflow<br/>Métricas & Latência")]
        API --> ICS["Exportação .ics (RFC 5545)<br/>+ Pareamento QR Code"]
    end
```

### Stack Tecnológica

| Camada | Tecnologias |
| :--- | :--- |
| **Runtime & Backend** | Python `3.11.x` (`>=3.11,<3.12`), FastAPI, Uvicorn, Pydantic v2, SQLite + Azure Blob Snapshot Sync (`src/api/blob_sync.py`) |
| **RAG & Extração Multimodal** | Qdrant (`v1.12.1` / Qdrant Cloud), `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384d `COSINE`), Cross-Encoder `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, `PyMuPDF` (`find_tables()`), `RapidOCR` (`onnxruntime`, `latin_PP-OCRv5_rec_mobile`) + `ocr_layout.py`, `OpenAI Whisper` (`tiny`, `pt`), `python-docx` |
| **LLM & Multiagentes** | Groq API (`openai/gpt-oss-20b`, cliente HTTP nativo sem SDK em `src/agents/llm.py`, `tool_choice="none"`, `max_completion_tokens=2048`), orquestrador determinístico em 3 papéis |
| **Frontend PWA** | Next.js (App Router), React, TypeScript, Tailwind CSS, shadcn/ui, tokens semânticos 60-30-10 (`frontend/src/styles/tokens.css`), Dark Mode e gerador QR Code SVG local |
| **MLOps, Infra & CI/CD** | MLflow (`v2.19.0`, `src/mlops/tracker.py`), Docker / Docker Compose, GitHub Actions (`ci.yml`, `docker-publish.yml`, `docs.yml`), GHCR, Azure Container Apps, Vercel, MkDocs Material |

---

## Como Executar Localmente

### Opção 1 — Stack Integrada com Docker Compose (Recomendada)

Sobe **Qdrant + MLflow + API FastAPI** juntos com volumes persistentes e healthchecks.

1. **Crie o arquivo `.env` local (nunca versionar chaves):**

   ```bash
   cp .env.example .env
   ```

   *(No Windows PowerShell: `Copy-Item .env.example .env`.)*  
   Preencha `GROQ_API_KEY=...` no `.env` para habilitar o chat LLM e a importação assistida de documentos ao vivo.

2. **Suba os serviços:**

   ```bash
   docker compose --env-file .env -f infra/docker-compose.yml up -d --build
   ```

   | Serviço | Endereço Local | Finalidade |
   | :--- | :--- | :--- |
   | **API FastAPI (Vezo)** | `http://localhost:8000` (Swagger em `/docs`) | Sessões, agenda, recorrência, planejamento, `.ics` e chat multiagentes |
   | **Qdrant** | `http://localhost:6333` (UI em `/dashboard`) | Base vetorial multimodal (`rotina_estudante_multimodal` e `vezo_user_private`) |
   | **MLflow** | `http://localhost:5000` | Rastreamento de retrieval, benchmark e execuções multiagentes |
   | **Frontend PWA** | `http://localhost:3000` | Aplicativo Next.js conectado à API local |

3. **Popule a base vetorial multimodal (25 documentos curados LGPD):**

   ```bash
   docker compose -f infra/docker-compose.yml exec api python -m src.data_pipeline.ingestion
   ```

4. **Execute o Smoke Test ponta a ponta (10 validações sem expor segredos):**

   ```bash
   python scripts/smoke_e2e.py
   ```

5. **Inicie o Frontend PWA (Node.js 20+):**

   ```bash
   cd frontend
   npm ci
   npm run dev
   ```

Para encerrar os containers preservando os volumes (`qdrant_storage`, `mlflow_data`, `api_data`, `hf_cache`):

```bash
docker compose -f infra/docker-compose.yml down
```

---

### Opção 2 — Ambiente Local Python 3.11 (Desenvolvimento e Testes)

#### Pré-requisitos
- **Python `3.11.x`** (`>=3.11,<3.12` — obrigatório para compatibilidade das bibliotecas de IA).
- **Node.js `20+`** (para o PWA em `frontend/`).
- **Docker e Docker Compose v2** (para Qdrant e MLflow locais).
- **FFmpeg** *(opcional — necessário apenas para transcrição de áudio fora do Docker; o OCR roda via RapidOCR ONNX sem binário externo no sistema operacional)*.

#### Instalação

```bash
git clone https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-.git
cd Challenge-2---Assistente-de-rotina-universitaria-

python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install "fastapi>=0.110.0" "uvicorn>=0.28.0" "python-multipart>=0.0.9" "pydantic>=2.6.0" "httpx>=0.27.0" ruff mypy pytest-mock pytest-asyncio
```

*(No Windows PowerShell: `py -3.11 -m venv .venv` e `.\.venv\Scripts\Activate.ps1`.)*

Para subir Qdrant + MLflow no Docker e rodar a API localmente com reload:

```bash
docker compose -f infra/docker-compose.yml up -d qdrant mlflow
uvicorn src.api.main:app --reload --port 8000
```

Para servir o Portal de Documentação MkDocs localmente:

```bash
python -m mkdocs serve -a 127.0.0.1:8001
```

---

## Qualidade, Testes e Guardrails (Paridade com CI)

Todos os PRs passam por 5 matrizes independentes + gate consolidado `ci-verde` em [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

```bash
# Lint e formatação Python (Ruff)
ruff check .
ruff format --check .

# Checagem estática de tipos (MyPy)
mypy src --ignore-missing-imports --no-warn-return-any

# Suíte de testes de CI (17 arquivos · 237 testes offline)
pytest tests/test_smoke.py tests/test_planning_core.py tests/test_multiagents.py \
       tests/test_api.py tests/test_ics_export.py tests/test_schedule_sync_and_import.py \
       tests/test_blob_sync.py tests/test_fix_lgpd_uploads_persistence.py \
       tests/test_multiplatform.py tests/test_recurrence.py \
       tests/test_benchmark_golden_set.py tests/test_zero_shot.py \
       tests/test_guardrail_rag.py tests/test_retrieval.py \
       tests/test_chunking_structural.py tests/test_reranker.py \
       tests/test_mlops.py -v

# Smoke CLI Multiagentes simulado (4 cenários, 0 chamadas externas)
python scripts/demo_multiagents.py

# Frontend PWA (ESLint + TypeScript + Next.js Build)
cd frontend && npm run lint && npm run typecheck && npm run build

# Portal de Documentação (validação estrita)
python -m mkdocs build --strict
```

**Guardrails de Segurança e LGPD:** o CI bloqueia automaticamente pesos de modelos (`.bin`, `.pt`, `.pth`, `.gguf`, `.safetensors`, `.onnx`), arquivos de mídia/PDF fora de `data/samples/`, arquivos acima de `10 MB`, bancos locais (`.db`, `data/qdrant/`), traces privados (`reports/multiagents/`) e arquivos `.env`.

---

## Estrutura do Repositório

| Caminho | Responsabilidade |
| :--- | :--- |
| `src/data_pipeline/` | Extração multimodal (`extractors.py`, `ocr_layout.py`), limites/gates (`limits.py`), sanitização LGPD (`sanitizer.py`), ingestão estrutural `v3.0.2` (`ingestion.py`), busca (`retrieval.py`) e reranking (`reranker.py`) |
| `src/core/` | Núcleo determinístico compartilhado (`planning.py`, `schemas.py`): janelas livres, proteção de sono, buffers, alocação, rebalanceamento e auditoria |
| `src/agents/` | Sistema multiagentes (`orchestrator.py`, `research_agent.py`, `analysis_planning_agent.py`, `validation_agent.py`, `llm.py`, `schemas.py`) |
| `src/api/` | API FastAPI (`main.py`, `storage.py`, `blob_sync.py`, `recurrence.py`, `schedule_sync.py`, `document_import.py`, `ics_export.py`, `schemas.py`, `dependencies.py`) |
| `src/mlops/` | Rastreamento sanitizado de métricas para MLflow (`tracker.py`) |
| `frontend/` | PWA Next.js + React + Tailwind CSS + shadcn/ui (paleta 60-30-10, Dark Mode, QR Code SVG local e proxy `/api/*`) |
| `scripts/` | CLIs de avaliação (`evaluate_rag.py`), cenários de benchmark (`scenarios/`), demo multiagentes (`demo_multiagents.py`) e smoke E2E (`smoke_e2e.py`) |
| `data/samples/` | Base multimodal curada e anonimizada (LGPD): 25 documentos (`DOC-01`–`DOC-25`) catalogados em `data/samples/README.md` |
| `infra/` | `docker-compose.yml` com Qdrant `v1.12.1`, MLflow `v2.19.0` e API FastAPI |
| `tests/` | Golden Set oficial (`benchmark_llm_rag_queries.json`), JSON Schema (`benchmark_result_schema.json`) e 17 suítes `pytest` |
| `docs/` & `mkdocs.yml` | Documentação viva (`PRD.md`, `ARCHITECTURE.md`, `DESIGN.md`, `MEMORY.md`, `TASKS.md`, `deploy_mvp.md`) e portal MkDocs Material (`docs/portal/`) |

---

## Documentação Complementar

- **Portal Oficial (Guias de Estudo & Evidências):** [docs/index.md](docs/index.md) · [Painel de Evidências](docs/portal/evidencias.md) · [Jornada do Projeto](docs/portal/jornada.md)
- **Produto, Arquitetura & Design:** [docs/PRD.md](docs/PRD.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/DESIGN.md](docs/DESIGN.md)
- **Decisões Técnicas & Roadmap:** [docs/MEMORY.md](docs/MEMORY.md) · [docs/TASKS.md](docs/TASKS.md)
- **Operação & Deploy Público:** [docs/deploy_mvp.md](docs/deploy_mvp.md) · [docs/infra_setup.md](docs/infra_setup.md) · [docs/multiagent_execution.md](docs/multiagent_execution.md)
