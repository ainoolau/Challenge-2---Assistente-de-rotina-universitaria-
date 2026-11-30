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

Para a demonstração pública dos mentores sem custo de nuvem, o maior gargalo técnico de qualquer app com **RAG + embeddings locais** é a **memória RAM**: o PyTorch + `paraphrase-multilingual-MiniLM-L12-v2` (e opcionalmente Whisper/Cross-Encoder) ultrapassa facilmente os 512 MB dos planos gratuitos de PaaS tradicionais (como Render Free).

Por isso, desenhamos uma arquitetura 100% gratuita e realista em 3 camadas:

```mermaid
flowchart LR
    User["Celular / Desktop dos Mentores"] --> Vercel["Vercel (Free)<br/>PWA Next.js + Proxy /api/*"]
    Vercel -->|"HTTPS (Same-Origin Proxy)"| HF["Hugging Face Spaces (Docker Free)<br/>16 GB RAM · 2 vCPU · 50 GB disco<br/>FastAPI + Embeddings + Multiagentes"]
    HF -->|"HTTPS + API Key"| QCloud["Qdrant Cloud (Free Tier 1 GB)<br/>Base Demo (265 chunks) + Coleção Privada"]
    HF -->|"HTTPS + API Key"| Groq["Groq Cloud API<br/>openai/gpt-oss-20b"]
    HF --> SQLite[("SQLite local<br/>Sessões de demonstração")]
```

### Por que essa combinação funciona tão bem?

| Camada | Serviço | Por que escolhemos | Atenção importante |
| :--- | :--- | :--- | :--- |
| **Frontend PWA** | **Vercel** | Deploy contínuo direto do diretório `frontend/`, HTTPS automático e proxy same-origin (`/api/*` → Backend) para manter o cookie `HttpOnly` funcionando no celular (iOS/Android). | Configurar `NEXT_PUBLIC_API_URL=/api` e `API_PROXY_TARGET=https://<seu-space>.hf.space`. |
| **Backend API + IA** | **Hugging Face Spaces (Docker SDK)** | Plano gratuito oferece **16 GB de RAM e 2 vCPU** — comporta com folga FastAPI, `sentence-transformers`, `Whisper` e até o Cross-Encoder (`VEZO_ENABLE_RERANKER=true`)! | O HF Spaces exige porta **`7860`** (configurável via variável `PORT`), usuário não-root UID `1000`, e entra em *sleep* após 48h sem acesso (o primeiro acesso acorda em ~30–60s). |
| **Banco Vetorial** | **Qdrant Cloud** | Plano gratuito permanente (1 GB RAM / 4 GB disco), já suportado nativamente pelo Vezo via `QDRANT_URL` + `QDRANT_API_KEY`. | Rodar `python -m src.data_pipeline.ingestion` uma única vez apontando para o cluster Cloud antes da demo. |
| **LLM** | **Groq Cloud** | Inferência ultrarrápida do `openai/gpt-oss-20b`, com pacing já embutido contra HTTP 429. | Configurar `GROQ_API_KEY` nos **Secrets** do Space (nunca no repositório). |

!!! tip "Guia completo passo a passo para o dia do deploy"
    O checklist detalhado — incluindo como criar o Space Docker no Hugging Face, variáveis de ambiente exatas, ingestão no Qdrant Cloud e validação pós-deploy — está pronto em [Guia de Deploy Público do MVP](../deploy_mvp.md).
