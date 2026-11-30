# Guia Passo a Passo de Deploy Público do MVP (`TASK-F5-07`)

> **Arquitetura escolhida (100% gratuita):**
> **Vercel** (PWA Next.js) + **Hugging Face Spaces Docker** (API FastAPI + Embeddings + Multiagentes, com **16 GB RAM / 2 vCPU**) + **Qdrant Cloud** (Banco Vetorial 1 GB) + **Groq Cloud** (LLM `openai/gpt-oss-20b`).

Este guia foi escrito para quem já conhece a **Vercel**, mas vai usar **Qdrant Cloud** e **Hugging Face Spaces** pela primeira vez. Seguindo os 4 passos na ordem, o deploy fica no ar em cerca de **25–35 minutos**.

---

## 0. Por que Hugging Face Spaces (e não Render/Railway Free)?

O backend do Vezo carrega **PyTorch + `paraphrase-multilingual-MiniLM-L12-v2`** (e opcionalmente Whisper e Cross-Encoder). Isso consome ~700 MB a 1,3 GB de RAM — o que derruba serviços gratuitos limitados a 512 MB (OOM / erro 502).

No **Hugging Face Spaces (Docker SDK — CPU Basic)**:

- **RAM:** `16 GB` (sobra memória até para ligar o Reranking `VEZO_ENABLE_RERANKER=true`!)
- **CPU:** `2 vCPUs`
- **Disco efêmero:** `50 GB` (suficiente para imagem Docker + cache dos modelos, mas **zera** quando o Space reinicia — por isso a base vetorial fica no **Qdrant Cloud**).
- **Funcionamento:** o Space funciona igual a um repositório Git com um `Dockerfile` na raiz e um `README.md` com um cabeçalho YAML dizendo `sdk: docker`. Quando você dá `git push` no Space, ele faz `docker build` e sobe seu servidor automaticamente em `https://<seu-usuario>-<nome-do-space>.hf.space`!

!!! warning "Atenção ao modo *Sleep* do plano gratuito"
    Spaces gratuitos hibernam após **48 horas sem acesso**. Quando alguém acessa de novo, ele acorda sozinho em ~30–60s. **Antes da apresentação aos mentores**, abra `https://<seu-space>.hf.space/health` 2 minutos antes para deixar tudo acordado e aquecido!

---

## Passo 1 — Criar o Banco Vetorial no Qdrant Cloud (~5 min)

1. Acesse [cloud.qdrant.io](https://cloud.qdrant.io/) e crie uma conta gratuita (pode usar login com GitHub).
2. Clique em **Create Cluster** e escolha o plano **Free Forever** (1 GB RAM / 4 GB disco, região `us-east` ou a mais próxima disponível).
3. Ao final, copie e guarde em local seguro (nunca no Git!):
   - **`QDRANT_URL`** (ex.: `https://xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx.us-east4-0.gcp.cloud.qdrant.io:6333`)
   - **`QDRANT_API_KEY`** (chave gerada na criação do cluster)
4. **Popule a base demo oficial (25 documentos, 265 chunks)** rodando uma única vez do seu computador (com o `.venv` ativo):

```powershell
# PowerShell (Windows) — substitua pelos seus valores reais
$env:QDRANT_URL="https://SEU-CLUSTER.cloud.qdrant.io:6333"
$env:QDRANT_API_KEY="SUA-CHAVE-QDRANT"
.\.venv\Scripts\python.exe -m src.data_pipeline.ingestion
```

5. Confirme no painel do Qdrant Cloud que a coleção **`rotina_estudante_multimodal`** apareceu com ~**265 pontos** e dimensão **384 (Cosine)**.

---

## Passo 2 — Subir o Backend Docker no Hugging Face Spaces (~15 min)

### 2.1. Criar o Space no Hugging Face

1. Crie uma conta (ou faça login) em [huggingface.co](https://huggingface.co/).
2. Clique em **+ New → Space** (`huggingface.co/new-space`):
   - **Space name:** `vezo-api` (ou nome de sua preferência)
   - **License:** `mit`
   - **Select the Space SDK:** escolha **Docker** → template **Blank**
   - **Space hardware:** `CPU basic · 2 vCPU · 16 GB RAM · Free`
   - **Visibility:** **Public** (necessário para o proxy da Vercel conseguir acessar sem token extra)
3. Clique em **Create Space**.

### 2.2. Configurar Secrets e Variáveis no Space

Dentro do seu Space recém-criado, clique na aba **Settings → Variables and secrets**:

#### Secrets (clique em *New secret* — valores ocultos):

| Nome do Secret | Valor |
| :--- | :--- |
| `GROQ_API_KEY` | Sua chave `gsk_...` da Groq |
| `QDRANT_URL` | URL `https://...:6333` do Qdrant Cloud (Passo 1) |
| `QDRANT_API_KEY` | API Key do Qdrant Cloud (Passo 1) |

#### Variables (clique em *New variable* — configurações públicas):

| Nome da Variável | Valor Recomendado | Por quê |
| :--- | :--- | :--- |
| `PORT` | `8000` | Combina com `app_port: 8000` e `Dockerfile` |
| `QDRANT_COLLECTION` | `rotina_estudante_multimodal` | Coleção demo oficial |
| `VEZO_COOKIE_SECURE` | `true` | Produção em HTTPS |
| `VEZO_CORS_ORIGINS` | `https://SEU-APP.vercel.app,http://localhost:3000` | Atualize depois de obter a URL da Vercel no Passo 3 |
| `VEZO_MLFLOW_ENABLED` | `false` | Evita overhead/tentativas contra `localhost:5000` sem servidor MLflow remoto |
| `VEZO_LLM_MIN_CALL_INTERVAL` | `1.5` | Mantém respostas bem abaixo do timeout (~25–30s) do proxy da Vercel |
| `VEZO_ENABLE_RERANKER` | `false` *(ou `true` se quiser ativar o Cross-Encoder nos 16 GB de RAM)* | Comece com `false` para cold start mais rápido; depois teste `true` |

!!! info "Detalhes importantes já blindados para nuvem"
    - **`QDRANT_URL` sempre com `:6333`:** informe a porta explícita (ex.: `https://...cloud.qdrant.io:6333`) para o healthcheck `GET /health` validar o cluster corretamente.
    - **Índices do Qdrant Cloud:** a ingestão já cria automaticamente os índices `KEYWORD` (`user_id`, `corpus_scope`, `source`) exigidos pelo modo estrito do Qdrant Cloud.
    - **Modelos pré-baixados na imagem:** o `Dockerfile` já baixa `paraphrase-multilingual-MiniLM-L12-v2` e `whisper tiny` no build, eliminando o risco de timeout na 1ª consulta.
    - **Uploads via proxy da Vercel (Hobby):** o proxy da Vercel limita o corpo de requisições a **4,5 MB** — use arquivos de demonstração abaixo desse tamanho ao testar pelo link da Vercel.

### 2.3. Enviar o código do Vezo para o Space

Você vai precisar de um **Access Token (Write)** do Hugging Face:
- Em [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens), clique em **Create new token** → tipo **Write** → copie o token `hf_...`.

O `Dockerfile` na raiz do Vezo já está 100% compatível com o Hugging Face Spaces (Python 3.11, `UID 1000` no usuário `vezo`, Tesseract PT-BR, FFmpeg e `uvicorn` ouvindo `0.0.0.0:${PORT}`).

A única diferença que o Hugging Face Spaces pede é que o `README.md` na raiz do Space tenha o cabeçalho YAML (`sdk: docker` + `app_port: 8000`). Já deixamos o modelo pronto em **`infra/deploy/huggingface/README.md`**!

Para fazer o primeiro push limpo sem alterar o `README.md` do GitHub:

```powershell
# 1. Crie uma pasta temporária fora do repo para montar o push do Space
git clone https://huggingface.co/spaces/SEU-USUARIO/vezo-api ..\vezo-hf-space
cd ..\vezo-hf-space

# 2. Copie do repositório do Vezo apenas o necessário para o Docker
Copy-Item "..\Challenge-2---Assistente-de-rotina-universitaria-\Dockerfile" .
Copy-Item "..\Challenge-2---Assistente-de-rotina-universitaria-\.dockerignore" .
Copy-Item "..\Challenge-2---Assistente-de-rotina-universitaria-\requirements.txt" .
Copy-Item "..\Challenge-2---Assistente-de-rotina-universitaria-\pyproject.toml" .
Copy-Item "..\Challenge-2---Assistente-de-rotina-universitaria-\infra\deploy\huggingface\README.md" .\README.md
Copy-Item "..\Challenge-2---Assistente-de-rotina-universitaria-\src" .\src -Recurse -Force
Copy-Item "..\Challenge-2---Assistente-de-rotina-universitaria-\scripts" .\scripts -Recurse -Force
New-Item -ItemType Directory -Force -Path .\data | Out-Null
Copy-Item "..\Challenge-2---Assistente-de-rotina-universitaria-\data\samples" .\data\samples -Recurse -Force

# 3. Faça commit e push (use seu usuário HF e o token hf_... como senha)
git add .
git commit -m "deploy: Vezo Backend API (FastAPI + RAG Multimodal)"
git push
```

Acompanhe a aba **Logs → Build** no Hugging Face Spaces. O primeiro build leva ~4–6 minutos (baixa PyTorch CPU, Tesseract e FFmpeg). Quando ficar **Running**, teste no navegador:

- `https://SEU-USUARIO-vezo-api.hf.space/health`

A resposta esperada deve mostrar `"status": "ok"`, `"db_ok": true`, `"qdrant_ok": true`, `"llm_configured": true`!

!!! note "Qual é a URL direta do Space?"
    A URL da API **não** é `huggingface.co/spaces/...` — é sempre no formato **`https://<usuario>-<nome-do-space>.hf.space`** (tudo em minúsculas). Você pode confirmar clicando no menu `⋮` do Space → **Embed this Space** → **Direct URL**.

---

## Passo 3 — Publicar o PWA na Vercel (~5 min)

Como você já conhece a Vercel, esta parte é super rápida — só fique atento a **3 campos cruciais**:

1. No painel da Vercel, clique em **Add New → Project** e importe o repositório `Challenge-2---Assistente-de-rotina-universitaria-`.
2. Em **Root Directory**, clique em **Edit** e selecione **`frontend`** (muito importante!).
3. Em **Environment Variables**, cadastre exatamente estas 2 variáveis:

| Variável na Vercel | Valor | Por quê |
| :--- | :--- | :--- |
| `NEXT_PUBLIC_API_URL` | `/api` | Faz o PWA chamar o proxy same-origin do Next.js (mantém cookie `HttpOnly` funcionando no iOS/Android sem bloqueio de terceiros!) |
| `API_PROXY_TARGET` | `https://SEU-USUARIO-vezo-api.hf.space` | Destino real do rewrite `/api/:path*` configurado em `frontend/next.config.ts` |

4. Clique em **Deploy**.
5. Assim que a Vercel gerar a URL final (ex.: `https://vezo-app.vercel.app`), volte em **Settings → Variables** no Hugging Face Space e atualize `VEZO_CORS_ORIGINS` para incluir essa URL exata.

---

## Passo 4 — Checklist de Validação Pós-Deploy (Antes da Demo)

### 4.1. Teste automático pelo terminal (`smoke_e2e.py`)

```powershell
.\.venv\Scripts\python.exe scripts/smoke_e2e.py --api-only --api-url https://SEU-USUARIO-vezo-api.hf.space
```

Todos os 8 checks devem dar **`[PASS]`**:
- `API GET /health` (`db_ok=True`, `qdrant_ok=True`)
- `POST /sessions` com cookie `HttpOnly`
- `GET /sessions/me`
- `POST /schedule` + trava `409` de sono protegido
- `POST /schedule/optimize` + rejeição sem efeitos colaterais
- `GET /schedule/export.ics`

### 4.2. Teste real no celular (experiência dos mentores)

1. Abra `https://SEU-APP.vercel.app` no celular (Chrome Android ou Safari iOS).
2. Verifique a Splash Screen animada e conclua o **Onboarding** (fuso + sono + consentimento).
3. Cadastre um compromisso fixo, adicione uma meta e clique em **Otimizar semana** → confirme a proposta.
4. Teste o botão **Exportar .ics** e verifique o download do `vezo-agenda.ics`.
5. No **Chat**:
   - Teste 1 pergunta na base **Demo** (ex.: *"Quando é a aula de Econometria?"*) → verifique resposta com citação literal clicável.
   - Teste 1 pergunta **fora de domínio** (ex.: *"Qual foi a nota de corte de Medicina na UnB?"*) → verifique **abstenção segura** sem alucinação.
   - Teste 1 upload de arquivo ou gravação de áudio no escopo **Privado**.
6. Teste **"Adicionar à Tela Inicial"** (instalação como PWA).

### 4.3. Plano B de Segurança para a Apresentação

- **2 minutos antes de apresentar:** abra `https://SEU-USUARIO-vezo-api.hf.space/health` e faça 1 pergunta no chat para garantir que o Space saiu do *sleep* e o modelo de embeddings já está carregado na RAM.
- **SQLite efêmero:** como o disco do HF Spaces reinicia em rebuilds, sempre deixe uma sessão de demonstração recém-criada na manhã da apresentação.
- **Fallback local:** mantenha `docker compose -f infra/docker-compose.yml up -d` testado na máquina local como backup caso o Wi-Fi do evento oscile.
