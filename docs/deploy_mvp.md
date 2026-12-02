# Guia de Deploy Público do MVP (`TASK-F5-07`)

> **Arquitetura em Produção (100% gratuita via Azure for Students + Free Tiers):**
> **Vercel** (PWA Next.js + Proxy same-origin `/api/*`) + **Azure Container Apps (`Brazil South`, 2 vCPU / 4 GiB RAM)** (API FastAPI + Embeddings MiniLM + **Cross-Encoder Reranker ativo** + Whisper `tiny` + Multiagentes) + **GitHub Container Registry (`ghcr.io`)** (CI/CD automático via GitHub Actions) + **Qdrant Cloud (`sa-east-1`)** (Banco Vetorial 1 GB) + **Groq Cloud** (LLM `openai/gpt-oss-20b`).

- **URL Pública do PWA (Vercel):** `https://vezo-iota.vercel.app/`
- **Healthcheck via Proxy Same-Origin:** `https://vezo-iota.vercel.app/api/health`
- **API Direta (Azure Container Apps — Brazil South):** `https://vezo-api.bluepond-e78cd2bf.brazilsouth.azurecontainerapps.io/health`
- **Imagem Docker Publicada (GHCR):** `ghcr.io/ainoolau/vezo-api:latest`

---

## 0. Por que Azure Container Apps + GHCR (e não PaaS de 512 MB)?

O backend do Vezo executa **PyTorch CPU + `paraphrase-multilingual-MiniLM-L12-v2` + Cross-Encoder Reranker (`mmarco-mMiniLMv2-L12-H384-v1`) + Whisper `tiny` + Tesseract OCR**. Esse conjunto exige ~1,2–2,2 GB de RAM em runtime — derrubando planos gratuitos limitados a 512 MB (erro OOM / 502).

Com **Azure for Students (US$ 100/ano sem cartão via e-mail institucional UnB)** + **Azure Container Apps (plano Consumption)**:

- **RAM & CPU sob medida:** **`2 vCPU` / `4 GiB RAM`** — roda **100% do pipeline intacto**, incluindo **`VEZO_ENABLE_RERANKER=true`** (Cross-Encoder ativo na mão dos mentores!).
- **Região `Brazil South` (São Paulo):** baixíssima latência ponta a ponta ao lado do cluster **Qdrant Cloud (`sa-east-1`)**.
- **Scale-to-Zero (`minReplicas: 0`, `maxReplicas: 1`):** o contêiner hiberna automaticamente quando ocioso, consumindo quase zero crédito.
- **CI/CD gratuito via GHCR (`.github/workflows/docker-publish.yml`):** o GitHub Actions constrói o `Dockerfile` (`linux/amd64`, pré-baixando os 3 modelos no build) e publica em `ghcr.io/ainoolau/vezo-api:latest` sem custo de Azure Container Registry (ACR).

!!! warning "Atenção ao *Cold Start* do Scale-to-Zero"
    Como `minReplicas: 0`, após alguns minutos sem tráfego a primeira requisição acorda o contêiner em ~15–25s (os modelos já estão embutidos na imagem Docker, evitando download em runtime). **2 minutos antes de apresentar aos mentores**, abra `https://vezo-iota.vercel.app/api/health` para aquecer a instância!

---

## Passo 1 — Banco Vetorial no Qdrant Cloud (`sa-east-1`)

1. Crie um cluster **Free Forever** (1 GB RAM / 4 GB disco) em [cloud.qdrant.io](https://cloud.qdrant.io/) na região mais próxima (`sa-east-1`).
2. Guarde em local seguro (nunca versionar no Git):
   - **`QDRANT_URL`** (ex.: `https://<seu-cluster>.sa-east-1-0.aws.cloud.qdrant.io:443`)
   - **`QDRANT_API_KEY`**
3. Popule a base demo oficial (25 documentos multimodais curados, ~264 chunks) uma única vez:

```powershell
# PowerShell (Windows) — substitua pelos seus valores reais
$env:QDRANT_URL="https://SEU-CLUSTER.cloud.qdrant.io:443"
$env:QDRANT_API_KEY="SUA-CHAVE-QDRANT"
.\.venv\Scripts\python.exe -m src.data_pipeline.ingestion
```

4. Confirme no painel do Qdrant Cloud que a coleção **`rotina_estudante_multimodal`** foi criada com dimensão **384 (`Cosine`)** e índices `KEYWORD` (`user_id`, `corpus_scope`, `source`).
   - **Coleção privada (`vezo_user_private`):** não precisa criar manualmente — o backend cria automaticamente no primeiro upload ou sincronização de agenda de qualquer usuário, com isolamento estrito por `user_id` (LGPD).

---

## Passo 2 — Publicação Automática da Imagem Docker no GHCR

O workflow `.github/workflows/docker-publish.yml` constrói o `Dockerfile` (`PRELOAD_MODELS=true`, pré-carregando Embeddings MiniLM, Cross-Encoder Reranker e Whisper `tiny`) em `linux/amd64` e publica em:

- `ghcr.io/ainoolau/vezo-api:latest`
- `ghcr.io/ainoolau/vezo-api:<git-sha>`

> **Configuração única no GitHub Packages:** após a primeira execução verde do workflow em **Actions**, abra `https://github.com/ainoolau?tab=packages` → pacote **`vezo-api`** → **Package settings → Change visibility → Public** para que o Azure Container Apps baixe a imagem sem exigir credencial privada.

---

## Passo 3 — Backend no Azure Container Apps (`Brazil South`)

1. Ative o **Azure for Students** em [azure.microsoft.com/free/students](https://azure.microsoft.com/free/students/) com e-mail universitário (sem cartão).
2. No Portal do Azure, acesse **Aplicativos de Contêiner (Container Apps) → + Criar**:
   - **Assinatura:** `Azure for Students`
   - **Grupo de recursos:** `rg-vezo-mvp`
   - **Nome:** `vezo-api`
   - **Região:** `Brazil South`
   - **Origem da imagem:** `Docker Hub ou outros registros` → Tipo `Pública` → Servidor `ghcr.io` → Imagem e marca `ainoolau/vezo-api:latest`
   - **Alocação de recursos:** Perfil `Consumption` · **`2 núcleos da CPU, 4 Gi de memória`**
   - **Escalonamento:** `minReplicas: 0`, `maxReplicas: 1`
   - **Entrada (Ingress):** Habilitado · Aceitar tráfego de qualquer lugar · Porta de destino **`8000`**
3. Configure as **9 variáveis de ambiente** no contêiner (sem espaços nas pontas):

| Nome | Valor | Observação |
| :--- | :--- | :--- |
| `GROQ_API_KEY` | `<sua-chave-groq>` | Chave da Groq (nunca no Git) |
| `QDRANT_URL` | `https://<seu-cluster>.cloud.qdrant.io:443` | Cluster Qdrant Cloud |
| `QDRANT_API_KEY` | `<sua-chave-qdrant>` | API Key do Qdrant Cloud |
| `QDRANT_COLLECTION` | `rotina_estudante_multimodal` | Base demo institucional |
| `VEZO_COOKIE_SECURE` | `true` | Produção em HTTPS |
| `VEZO_CORS_ORIGINS` | `https://vezo-iota.vercel.app,http://localhost:3000` | Origem do PWA na Vercel |
| `VEZO_MLFLOW_ENABLED` | `false` | Evita chamadas locais sem MLflow remoto |
| `VEZO_LLM_MIN_CALL_INTERVAL` | `1.5` | Pacing otimizado contra HTTP 429 |
| `VEZO_ENABLE_RERANKER` | `true` | Ativa Cross-Encoder em 2 etapas (4 GiB RAM) |

!!! tip "Contorno do erro `AppLogsConfiguration.Destination` no Portal do Azure"
    Se o assistente automático do Portal falhar na criação do `managedEnvironment` com *"Azure Monitor Log Destination is not supported on express environments"*, clique em **Reimplantar → Editar modelo** e remova o bloco `"appLogsConfiguration"` do recurso `Microsoft.App/managedEnvironments` (mantendo `"workloadProfiles"` e `"scale": {"minReplicas": 0, "maxReplicas": 1}`).

---

## Passo 4 — Publicar o PWA na Vercel

1. Importe o repositório `ainoolau/Challenge-2---Assistente-de-rotina-universitaria-` na Vercel.
2. Em **Settings → Environments → Production → Branch Tracking**, aponte para **`develop`** (ou `main` após o release final).
3. Em **Settings → Build and Deployment**:
   - **Framework Preset:** `Next.js`
   - **Root Directory:** `frontend`
   - Overrides de build/output desligados (padrão Next.js).
4. Em **Settings → Environment Variables** (*Production and Preview*):

| Variável | Valor | Por quê |
| :--- | :--- | :--- |
| `NEXT_PUBLIC_API_URL` | `/api` | Usa o proxy same-origin do Next.js (mantém cookie `HttpOnly` no iOS/Android) |
| `API_PROXY_TARGET` | `https://vezo-api.bluepond-e78cd2bf.brazilsouth.azurecontainerapps.io` | Destino do rewrite `/api/:path*` em `frontend/next.config.ts` |

5. Dispare o deploy e atualize `VEZO_CORS_ORIGINS` no Azure Container Apps com a URL gerada pela Vercel (`https://vezo-iota.vercel.app`).

---

## Passo 5 — Validação Pós-Deploy (Evidência Real Executada)

### 5.1. Smoke Test E2E pelo proxy same-origin da Vercel

```powershell
.\.venv\Scripts\python.exe scripts/smoke_e2e.py --api-only --api-url https://vezo-iota.vercel.app/api
```

**Resultado validado em produção (`8/8 [PASS]`):**
- `API GET /health` (`status=200`, `db_ok=True`, `qdrant_ok=True`, `llm_configured=True`)
- `POST /sessions` com cookie `HttpOnly` atravessando Vercel ↔ Azure
- `GET /sessions/me`
- `POST /schedule` + trava determinística `409` de sono protegido
- `POST /schedule/optimize` + rejeição sem efeitos colaterais
- `GET /schedule/export.ics` (`text/calendar; charset=utf-8`)

### 5.2. Validação ao vivo de RAG + Cross-Encoder Reranker + Guardrail
- **Consulta factual** (*"Quando é a aula de Econometria?"*): `200 OK` em ~`4,18 s`, respondendo com citação literal `[C1: perfis_rotina_forms.txt]` (score `0.7042`).
- **Consulta fora de domínio** (*"Qual foi a nota de corte de Medicina na UnB em 2024?"*): `200 OK` em ~`2,41 s`, `status="abstained"`, `abstained=True` — zero alucinação.

### 5.3. Checklist rápido antes da apresentação aos mentores
1. **2 minutos antes:** abra `https://vezo-iota.vercel.app/api/health` e faça 1 pergunta no chat para aquecer a réplica do Azure (`minReplicas: 0`).
2. **Uploads via Vercel Hobby:** mantenha arquivos de demonstração abaixo de **4,5 MB** (limite de body do proxy serverless da Vercel).
3. **Sessão limpa:** o SQLite do contêiner é efêmero entre revisões; crie uma sessão de demonstração recém-configurada na manhã da apresentação.
4. **Plano B local:** mantenha `docker compose -f infra/docker-compose.yml up -d` testado localmente caso o Wi-Fi do evento oscile.
