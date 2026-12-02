# Como Rodar & Arquitetura de Deploy

Esta página reúne tudo o que você precisa para **executar o Vezo localmente** (para desenvolvimento ou demonstração offline) e a **arquitetura de deploy público** planejada para a demonstração aos mentores (`TASK-F5-07`).

---

## 1. Rodar o Vezo localmente (Docker + PWA)

### Pré-requisitos
- **Docker Desktop** (com Docker Compose v2)
- **Node.js 20+** (para o PWA em `frontend/`)
- **Python 3.11.x** (para scripts locais, ingestão e testes — versões `>=3.12` têm incompatibilidades com dependências de IA)
- Uma chave da Groq (`GROQ_API_KEY`) no arquivo `.env` na raiz (copie de `.env.example`)

### Passo a passo rápido

=== "1. Subir Backend + Qdrant + MLflow"

    ```bash
    # Na raiz do repositório
    cp .env.example .env
    # Edite .env e preencha GROQ_API_KEY=...

    docker compose -f infra/docker-compose.yml up -d --build
    ```

    Serviços disponíveis:
    - **API FastAPI (Swagger):** `http://localhost:8000/docs`
    - **Qdrant Dashboard:** `http://localhost:6333/dashboard`
    - **MLflow UI:** `http://localhost:5000`

=== "2. Popular a base demo (25 docs)"

    ```bash
    # Com QDRANT_URL apontando para o Docker
    QDRANT_URL=http://localhost:6333 python -m src.data_pipeline.ingestion
    ```

=== "3. Validar fluxo ponta a ponta (Smoke E2E)"

    ```bash
    python scripts/smoke_e2e.py
    ```

=== "4. Rodar o PWA (Next.js)"

    ```bash
    cd frontend
    npm ci
    npm run dev
    # Acesse http://localhost:3000
    ```

---

## 2. Rodar testes e checagens de qualidade (paridade com CI)

```bash
# Lint e formatação Python
ruff check .
ruff format --check .

# Tipagem estática
mypy src --ignore-missing-imports --no-warn-return-any

# Suíte de testes offline (sem precisar de Docker ou Groq)
pytest tests/test_smoke.py tests/test_planning_core.py tests/test_multiagents.py \
       tests/test_api.py tests/test_ics_export.py tests/test_schedule_sync_and_import.py \
       tests/test_benchmark_golden_set.py tests/test_zero_shot.py tests/test_guardrail_rag.py \
       tests/test_chunking_structural.py tests/test_reranker.py tests/test_mlops.py -v

# 4 cenários multiagentes simulados (0 chamadas externas)
python scripts/demo_multiagents.py

# Qualidade e build de produção do PWA
cd frontend && npm run lint && npm run build
```

---

## 3. Arquitetura de Deploy Público (`TASK-F5-07`)

Para a demonstração pública dos mentores sem custo de nuvem, o maior gargalo técnico de qualquer app com **RAG + embeddings locais + reranker** é a **memória RAM**: o PyTorch + `paraphrase-multilingual-MiniLM-L12-v2` + Cross-Encoder (`mmarco-mMiniLMv2-L12-H384-v1`) + Whisper ultrapassa facilmente os 512 MB dos planos gratuitos tradicionais (como Render Free).

Por isso, implantamos o MVP em produção (`https://vezo-iota.vercel.app/`) com uma arquitetura 100% gratuita e de baixa latência no Brasil:

```mermaid
flowchart LR
    User["Celular / Desktop dos Mentores"] --> Vercel["Vercel (Free)<br/>PWA Next.js + Proxy /api/*"]
    Vercel -->|"HTTPS (Same-Origin Proxy)"| Azure["Azure Container Apps (Brazil South)<br/>2 vCPU · 4 GiB RAM · Scale-to-Zero<br/>FastAPI + Embeddings + Cross-Encoder + Multiagentes"]
    GHCR["GitHub Actions → GHCR<br/>ghcr.io/ainoolau/vezo-api:latest"] -.->|"Pull automático da imagem"| Azure
    Azure -->|"HTTPS + API Key"| QCloud["Qdrant Cloud (sa-east-1 · Free 1 GB)<br/>Base Demo (264 chunks) + Coleção Privada"]
    Azure -->|"HTTPS + API Key"| Groq["Groq Cloud API<br/>openai/gpt-oss-20b"]
    Azure --> SQLite[("SQLite local<br/>Sessões de demonstração")]
```

### Por que essa combinação funciona tão bem?

| Camada | Serviço | Por que escolhemos | Atenção importante |
| :--- | :--- | :--- | :--- |
| **Frontend PWA** | **Vercel** | Deploy contínuo direto do diretório `frontend/`, HTTPS automático e proxy same-origin (`/api/*` → Backend) para manter o cookie `HttpOnly` funcionando no celular (iOS/Android). | Configurar `NEXT_PUBLIC_API_URL=/api`, `API_PROXY_TARGET=https://vezo-api.bluepond-e78cd2bf.brazilsouth.azurecontainerapps.io`, `Root Directory = frontend` e `Framework Preset = Next.js`. |
| **Backend API + IA** | **Azure Container Apps (`Brazil South`)** | **Azure for Students** (US$ 100/ano sem cartão) no plano *Consumption* com **`2 vCPU` e `4 GiB RAM`** — roda FastAPI, MiniLM, Whisper, Tesseract e **Cross-Encoder Reranker 100% ativo (`VEZO_ENABLE_RERANKER=true`)** com latência local no Brasil! | Escala `minReplicas: 0` / `maxReplicas: 1` economiza créditos; aquecer `/api/health` 2 min antes da demo para evitar *cold start* (~15–25s). |
| **Registro de Imagem** | **GitHub Container Registry (GHCR)** | Workflow `.github/workflows/docker-publish.yml` compila o `Dockerfile` (`linux/amd64` com os 3 modelos pré-baixados) e publica grátis em `ghcr.io/ainoolau/vezo-api:latest` sem precisar pagar ACR. | Manter o pacote `vezo-api` com visibilidade **Public** no GitHub Packages. |
| **Banco Vetorial** | **Qdrant Cloud (`sa-east-1`)** | Plano gratuito permanente (1 GB RAM / 4 GB disco) na América do Sul, já suportado nativamente via `QDRANT_URL` + `QDRANT_API_KEY`. | Base demo ingerida em `rotina_estudante_multimodal`; coleção privada `vezo_user_private` é criada automaticamente sob demanda com filtro estrito por `user_id`. |
| **LLM** | **Groq Cloud** | Inferência ultrarrápida do `openai/gpt-oss-20b` (~4s E2E em produção), com pacing já embutido contra HTTP 429. | Configurar `GROQ_API_KEY` nas variáveis de ambiente do contêiner (nunca no repositório). |

!!! tip "Guia completo passo a passo e evidências de produção"
    O passo a passo detalhado — incluindo variáveis de ambiente exatas, contorno do `appLogsConfiguration` no Portal do Azure, ingestão no Qdrant Cloud e resultados do smoke test em produção — está documentado em [Guia de Deploy Público do MVP](../deploy_mvp.md).
