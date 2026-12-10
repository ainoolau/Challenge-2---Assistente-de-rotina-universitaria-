# Como Rodar & Arquitetura de Produção

Esta página reúne os comandos exatos para **executar o Vezo localmente** (desenvolvimento, testes ou plano B offline na apresentação) e detalha a **arquitetura em produção** validada ao vivo em [`https://vezo-iota.vercel.app/`](https://vezo-iota.vercel.app/).

---

## 1. Rodar o Vezo localmente (Docker + PWA)

### Pré-requisitos
- **Docker Desktop** (com Docker Compose v2)
- **Node.js 20+** (para o PWA em `frontend/`)
- **Python 3.11.x** (`>=3.11,<3.12` — obrigatório para scripts locais, ingestão e testes; versões `>=3.12` têm incompatibilidades com dependências de IA)
- Uma chave da Groq (`GROQ_API_KEY`) no arquivo `.env` local (copie de `.env.example`; nunca commite `.env`)
- *(Opcional, apenas fora do Docker para transcrição de áudio local:)* **FFmpeg**. O OCR usa **RapidOCR ONNX (`latin`)** em Python puro, sem depender de binários externos como Tesseract no sistema operacional.

### Passo a passo rápido

=== "1. Subir Backend + Qdrant + MLflow"

    ```bash
    # Na raiz do repositório
    cp .env.example .env
    # Edite .env e preencha GROQ_API_KEY=...

    docker compose --env-file .env -f infra/docker-compose.yml up -d --build
    ```

    Serviços disponíveis após os healthchecks ficarem verdes:

    - **API FastAPI (Swagger):** `http://localhost:8000/docs`
    - **Qdrant Dashboard:** `http://localhost:6333/dashboard`
    - **MLflow UI:** `http://localhost:5000`

=== "2. Popular a base demo (25 docs)"

    ```bash
    # Dentro do container da API (recomendado)
    docker compose -f infra/docker-compose.yml exec api python -m src.data_pipeline.ingestion

    # Ou localmente com .venv ativo apontando para o Qdrant Docker
    QDRANT_URL=http://localhost:6333 python -m src.data_pipeline.ingestion
    ```

=== "3. Validar fluxo ponta a ponta (Smoke E2E)"

    ```bash
    python scripts/smoke_e2e.py
    ```

    *(Para validar a produção ao vivo pelo proxy da Vercel: `python scripts/smoke_e2e.py --api-only --api-url https://vezo-iota.vercel.app/api`.)*

=== "4. Rodar o PWA (Next.js) & Portal MkDocs"

    ```bash
    # Frontend PWA (http://localhost:3000)
    cd frontend
    npm ci
    npm run dev
    ```

    ```bash
    # Portal de documentação local (http://127.0.0.1:8001)
    python -m mkdocs serve -a 127.0.0.1:8001
    ```

---

## 2. Rodar testes e checagens de qualidade (paridade com CI)

```bash
# Lint e formatação Python (Ruff)
ruff check .
ruff format --check .

# Tipagem estática (MyPy)
mypy src --ignore-missing-imports --no-warn-return-any

# Suíte completa de CI (17 arquivos · 237 testes, sem Docker ou Groq)
pytest tests/test_smoke.py tests/test_planning_core.py tests/test_multiagents.py \
       tests/test_api.py tests/test_ics_export.py tests/test_schedule_sync_and_import.py \
       tests/test_blob_sync.py tests/test_fix_lgpd_uploads_persistence.py \
       tests/test_multiplatform.py tests/test_recurrence.py \
       tests/test_benchmark_golden_set.py tests/test_zero_shot.py \
       tests/test_guardrail_rag.py tests/test_retrieval.py \
       tests/test_chunking_structural.py tests/test_reranker.py \
       tests/test_mlops.py -v

# 4 cenários multiagentes simulados (0 chamadas externas)
python scripts/demo_multiagents.py

# Qualidade e build de produção do PWA
cd frontend && npm run lint && npm run typecheck && npm run build

# Validação estrita do portal MkDocs
python -m mkdocs build --strict
```

---

## 3. Arquitetura de Produção Ativa (`https://vezo-iota.vercel.app/`)

Executar **PyTorch CPU + Embeddings MiniLM (384d) + Cross-Encoder Reranker + Whisper `tiny` + RapidOCR ONNX (`latin`)** demanda ~1,3–2,3 GiB de RAM em runtime — derrubando planos gratuitos de 512 MB.

A arquitetura em produção foi desenhada para rodar **100% gratuita** (via Azure for Students + Free Tiers), com baixa latência no Brasil, persistência durável e todos os modelos ativos:

```mermaid
flowchart LR
    User["Celular (PWA) / Desktop"] --> Vercel["Vercel (Free)<br/>PWA Next.js + Proxy Same-Origin /api/*"]
    Vercel -->|"HTTPS · Cookie HttpOnly"| Azure["Azure Container Apps (Brazil South)<br/>2 vCPU · 4 GiB RAM · Scale-to-Zero<br/>FastAPI + MiniLM + Cross-Encoder + RapidOCR + Whisper"]
    GHCR["GitHub Actions → GHCR<br/>ghcr.io/ainoolau/vezo-api:&lt;sha&gt;"] -.->|"Deploy imutável"| Azure
    Azure -->|"HTTPS SAS · Backup em escritas"| Blob[("Azure Blob Snapshot Sync<br/>vezo.db persistente (db_persistent=true)")]
    Azure -->|"HTTPS + API Key"| QCloud["Qdrant Cloud (sa-east-1 · Free 1 GB)<br/>Base Demo (265 chunks) + Coleção Privada"]
    Azure -->|"HTTPS + API Key"| Groq["Groq Cloud API<br/>openai/gpt-oss-20b"]
```

### Papel de cada camada em produção

| Camada | Serviço | Por que escolhemos | Detalhe operacional |
| :--- | :--- | :--- | :--- |
| **Frontend PWA** | **Vercel** | Deploy contínuo a partir de `frontend/`, HTTPS automático e proxy same-origin (`/api/*` → Azure), garantindo cookies `HttpOnly` no iOS/Android sem bloqueio cross-site. | Variáveis `NEXT_PUBLIC_API_URL=/api` e `API_PROXY_TARGET=https://vezo-api.bluepond-e78cd2bf.brazilsouth.azurecontainerapps.io`. |
| **Backend API + IA** | **Azure Container Apps (`Brazil South`)** | **Azure for Students** em perfil *Consumption* com **`2 vCPU` e `4 GiB RAM`** — executa FastAPI, MiniLM, **Cross-Encoder Reranker (`VEZO_ENABLE_RERANKER=true`)**, RapidOCR ONNX (`latin`) e Whisper `tiny` com baixa latência em São Paulo. | `Active Revisions Mode = Single`, `minReplicas: 0`, `maxReplicas: 1`. Aquecer `GET /api/health` 2 minutos antes da apresentação (~15–25 s de cold start). |
| **Persistência Durável** | **SQLite + Azure Blob Snapshot Sync (`src/api/blob_sync.py`)** | Contorna a limitação de Express Environments do Azure for Students (que não montam Azure Files) com stdlib pura + `sqlite3.Connection.backup`, restaurando no startup e enviando snapshots apenas em escritas (`GET` = 0 PUT). | Segredo `VEZO_DB_BLOB_SAS_URL` via `secretref` no Azure; expõe **`"db_persistent": true`** em `GET /api/health`. |
| **Registro de Imagem** | **GitHub Container Registry (GHCR)** | `.github/workflows/docker-publish.yml` compila `linux/amd64` com `PRELOAD_MODELS=true` (embutindo MiniLM, Cross-Encoder, Whisper `tiny` e os 3 `.onnx` do RapidOCR `latin`) sem custo de ACR. | Tags imutáveis `ghcr.io/ainoolau/vezo-api:<git-sha>` e `:latest`. |
| **Banco Vetorial** | **Qdrant Cloud (`sa-east-1`)** | Plano gratuito permanente (1 GB RAM / 4 GB disco) na América do Sul, conectado via `QDRANT_URL` + `QDRANT_API_KEY`. | Base demo em `rotina_estudante_multimodal` + coleção privada `vezo_user_private` criada sob demanda com filtro estrito por `user_id`. |
| **LLM** | **Groq Cloud** | Inferência rápida do `openai/gpt-oss-20b` (`max_completion_tokens=2048`), com pacing `VEZO_LLM_MIN_CALL_INTERVAL=1.5` e tratamento explícito de `HTTP 429`. | `GROQ_API_KEY` configurada exclusivamente como segredo no ambiente do contêiner. |

!!! tip "Guia operacional passo a passo"
    Para provisionar uma nova instância do zero (comandos `az`, criação da SAS URL `rcw`, variáveis de ambiente exatas e contorno de Express Environments), consulte [Guia de Deploy Público do MVP](../deploy_mvp.md).
