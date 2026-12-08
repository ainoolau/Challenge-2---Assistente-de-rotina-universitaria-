# Guia de Deploy Público do MVP (`TASK-F5-07`)

> **Arquitetura em Produção (100% gratuita via Azure for Students + Free Tiers):**
> **Vercel** (PWA Next.js + Proxy same-origin `/api/*`) + **Azure Container Apps (`Brazil South`, 2 vCPU / 4 GiB RAM)** (API FastAPI + Embeddings MiniLM + **Cross-Encoder Reranker ativo** + Whisper `tiny` + Multiagentes) + **GitHub Container Registry (`ghcr.io`)** (CI/CD automático via GitHub Actions) + **Qdrant Cloud (`sa-east-1`)** (Banco Vetorial 1 GB) + **Groq Cloud** (LLM `openai/gpt-oss-20b`).

- **URL Pública do PWA (Vercel):** `https://vezo-iota.vercel.app/`
- **Healthcheck via Proxy Same-Origin:** `https://vezo-iota.vercel.app/api/health`
- **API Direta (Azure Container Apps — Brazil South):** `https://vezo-api.bluepond-e78cd2bf.brazilsouth.azurecontainerapps.io/health`
- **Imagem Docker Publicada (GHCR):** `ghcr.io/ainoolau/vezo-api:latest`

---

## 0. Por que Azure Container Apps + GHCR (e não PaaS de 512 MB)?

O backend do Vezo executa **PyTorch CPU + `paraphrase-multilingual-MiniLM-L12-v2` + Cross-Encoder Reranker (`mmarco-mMiniLMv2-L12-H384-v1`) + Whisper `tiny` + RapidOCR (`onnxruntime`, `latin`)**. Esse conjunto exige ~1,3–2,3 GB de RAM em runtime — derrubando planos gratuitos limitados a 512 MB (erro OOM / 502).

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
>
> **Deploy automático no Azure Container Apps (anti-drift Vercel ↔ Azure):** o job `deploy-azure` do workflow `.github/workflows/docker-publish.yml` atualiza automaticamente o `vezo-api` com a tag imutável `ghcr.io/ainoolau/vezo-api:<git-sha>` e executa `scripts/smoke_e2e.py` (incluindo `DELETE /sessions/me`) sempre que os 3 secrets OIDC estiverem configurados em **Settings → Secrets and variables → Actions**: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` e `AZURE_SUBSCRIPTION_ID` (além das variables opcionais `AZURE_RESOURCE_GROUP`, `AZURE_CONTAINERAPP_NAME` e `VEZO_PUBLIC_API_URL`). Em `GET /api/health`, confirme `git_sha` atualizado e `db_persistent: true`.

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
| `VEZO_COOKIE_MAX_AGE` | `2592000` | Opcional: duração do cookie HttpOnly em segundos (padrão: 30 dias) |
| `VEZO_CORS_ORIGINS` | `https://vezo-iota.vercel.app,http://localhost:3000` | Origem do PWA na Vercel |
| `VEZO_MLFLOW_ENABLED` | `false` | Evita chamadas locais sem MLflow remoto |
| `VEZO_LLM_MIN_CALL_INTERVAL` | `1.5` | Pacing otimizado contra HTTP 429 |
| `VEZO_ENABLE_RERANKER` | `true` | Ativa Cross-Encoder em 2 etapas (4 GiB RAM) |

!!! tip "Contorno do erro `AppLogsConfiguration.Destination` no Portal do Azure"
    Se o assistente automático do Portal falhar na criação do `managedEnvironment` com *"Azure Monitor Log Destination is not supported on express environments"*, clique em **Reimplantar → Editar modelo** e remova o bloco `"appLogsConfiguration"` do recurso `Microsoft.App/managedEnvironments` (mantendo `"workloadProfiles"` e `"scale": {"minReplicas": 0, "maxReplicas": 1}`).

### 3.1. Persistência do SQLite (`/data/vezo.db`) com Azure Blob Snapshot Sync *(recomendado para Express Environments)* ou Azure Files

> **Nota sobre Azure for Students (Express Environments):** ambientes *Express* do Azure Container Apps **não suportam montagem de volumes `Storage` (Azure Files)** (`ExpressEnvironmentResourceNotSupported`). Nesse caso, use o **Azure Blob Snapshot Sync** embutido em `src/api/blob_sync.py` (~US$ 0,02/mês, zero dependências extras, sobrevive a *scale-to-zero* `minReplicas: 0`, restarts e deploys).

#### Opção A (Express Environment — Recomendada): Azure Blob Snapshot Sync via `VEZO_DB_BLOB_SAS_URL`

1. Registre `Microsoft.Storage`, crie o Storage Account (se ainda não existir), crie o container privado `vezo-db` e gere uma SAS URL com escopo mínimo (`rcw`, HTTPS-only):

```bash
az provider register --namespace Microsoft.Storage --wait

STORAGE_ACCOUNT="<SEU_STORAGE_ACCOUNT>" # ex.: stvezomvpf21520
STORAGE_KEY=$(az storage account keys list -g rg-vezo-mvp -n "$STORAGE_ACCOUNT" --query "[0].value" -o tsv)

az storage container create \
  --name vezo-db \
  --account-name "$STORAGE_ACCOUNT" \
  --account-key "$STORAGE_KEY" \
  --public-access off

EXPIRY=$(date -u -d "+90 days" '+%Y-%m-%dT%H:%MZ')
SAS_TOKEN=$(az storage container generate-sas \
  --name vezo-db \
  --account-name "$STORAGE_ACCOUNT" \
  --account-key "$STORAGE_KEY" \
  --permissions rcw \
  --expiry "$EXPIRY" \
  --https-only -o tsv)

BLOB_SAS_URL="https://${STORAGE_ACCOUNT}.blob.core.windows.net/vezo-db/vezo.db?${SAS_TOKEN}"

az containerapp secret set -n vezo-api -g rg-vezo-mvp --secrets "vezo-db-blob-sas-url=$BLOB_SAS_URL"
az containerapp update -n vezo-api -g rg-vezo-mvp --set-env-vars "VEZO_DB_BLOB_SAS_URL=secretref:vezo-db-blob-sas-url"
```

2. Com `Active Revisions Mode = Single` e `maxReplicas = 1`, o `VezoStore` restaura `/data/vezo.db` no startup, envia snapshots consistentes (`sqlite3.Connection.backup`) após cada escrita (zero PUT em leituras `GET`) e faz flush no shutdown gracioso. Em `GET /api/health`, confirme **`"db_persistent": true`**.

#### Opção B (Ambientes Standard com Workload Profiles): Volume Azure Files em `/data`

Para ambientes Standard (não-Express), também é possível montar um **Azure File Share (`Standard_LRS`, 1 GiB)** em `/data`:

1. No Azure CLI (ou Portal → Contas de Armazenamento), crie o File Share e conecte-o ao ambiente do Container App (use os mesmos nomes do seu grupo de recursos/ambiente):

```bash
# 1) Criar Storage Account Standard_LRS (Brazil South) e File Share de 1 GiB
az storage account create \
  --name stvezomvpdata \
  --resource-group rg-vezo-mvp \
  --location brazilsouth \
  --sku Standard_LRS

STORAGE_KEY=$(az storage account keys list \
  --resource-group rg-vezo-mvp \
  --account-name stvezomvpdata \
  --query "[0].value" -o tsv)

az storage share-rm create \
  --resource-group rg-vezo-mvp \
  --storage-account stvezomvpdata \
  --name vezo-data \
  --quota 1

# 2) Registrar o File Share no Container App Environment (substitua <ENV_NAME>)
az containerapp env storage set \
  --name <ENV_NAME> \
  --resource-group rg-vezo-mvp \
  --storage-name vezo-data-storage \
  --azure-file-account-name stvezomvpdata \
  --azure-file-account-key "$STORAGE_KEY" \
  --azure-file-share-name vezo-data \
  --access-mode ReadWrite
```

2. Monte o volume no Container App `vezo-api` no caminho **`/data`** com **`mountOptions`** contendo **`nobrl`** (obrigatório para SQLite seguro sobre SMB/CIFS no Linux) e `uid=1000,gid=1000` (usuário `vezo` do `Dockerfile`):
   - `mountOptions`: `uid=1000,gid=1000,dir_mode=0770,file_mode=0770,nobrl,nosharesock,cache=strict`
   - Mantenha **`Active Revisions Mode = Single`** e **`maxReplicas: 1`** (evita dois contêineres gravando simultaneamente no mesmo arquivo SQLite).
   - O `VezoStore` (`src/api/storage.py`) já aplica `threading.RLock()`, `PRAGMA journal_mode = DELETE`, `PRAGMA busy_timeout = 15000` e `PRAGMA synchronous = FULL`, garantindo durabilidade sem corrupção sobre Azure Files.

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

**Resultado validado em produção (`10/10 [PASS]`):**
- `API GET /health` (`status=200`, `db_ok=True`, `db_persistent=True`, `qdrant_ok=True`, `llm_configured=True`)
- `POST /sessions` com cookie `HttpOnly` atravessando Vercel ↔ Azure
- `GET /sessions/me`
- `POST /schedule` + trava determinística `409` de sono protegido
- `POST /schedule/optimize` + rejeição sem efeitos colaterais
- `GET /schedule/export.ics` (`text/calendar; charset=utf-8`)
- `DELETE /sessions/me` (revogação completa LGPD + limpeza Qdrant/SQLite) e validação de ausência de `405`

### 5.2. Validação ao vivo de RAG + Cross-Encoder Reranker + Guardrail
- **Consulta factual** (*"Quando é a aula de Econometria?"*): `200 OK` em ~`4,18 s`, respondendo com citação literal `[C1: perfis_rotina_forms.txt]` (score `0.7042`).
- **Consulta fora de domínio** (*"Qual foi a nota de corte de Medicina na UnB em 2024?"*): `200 OK` em ~`2,41 s`, `status="abstained"`, `abstained=True` — zero alucinação.

### 5.3. Checklist rápido antes da apresentação aos mentores
1. **2 minutos antes:** abra `https://vezo-iota.vercel.app/api/health` e faça 1 pergunta no chat para aquecer a réplica do Azure (`minReplicas: 0`).
2. **Limites de upload em produção (alinhados ao teto de 4,5 MB da Vercel Hobby):** TXT até **1 MB**, DOCX até **3 MB**, PDF/imagens/áudio até **4 MB** (PDF máx. 25 páginas; áudio entre 0,8 s e 2 min; cota de 10 arquivos/sessão). Áudios sem fala e fotos sem texto legível são bloqueados com HTTP `422`.
3. **Persistência da sessão:** com o cookie `HttpOnly` de 30 dias (sliding expiration) e o **Azure Blob Snapshot Sync** (`VEZO_DB_BLOB_SAS_URL`, `"db_persistent": true`), a rotina e as preferências permanecem salvas ao fechar/reabrir o PWA e mesmo após o contêiner hibernar (*scale-to-zero*). Para resetar a sessão na demonstração, use **Ajustes → Privacidade e LGPD → Revogar consentimento e apagar meus dados**.
4. **Plano B local:** mantenha `docker compose -f infra/docker-compose.yml up -d` testado localmente caso o Wi-Fi do evento oscile.
