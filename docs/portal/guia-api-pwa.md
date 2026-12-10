# Guia de Estudos — API FastAPI, Segurança, QR Code, `.ics` & PWA

> **Objetivo desta página:** mostrar como o backend em Python (Azure Container Apps), a persistência durável (SQLite + Azure Blob Sync), o pareamento multiplataforma sem PII e o PWA instalável (Vercel) se conectam ponta a ponta.

---

## 1. Como o PWA conversa com a API (Cookie `HttpOnly` + Proxy Same-Origin)

No Vezo, o **PWA Next.js** (`frontend/`) se comunica com a **API FastAPI** (`src/api/main.py`) através de um **proxy same-origin (`/api/*`)** configurado em `frontend/next.config.ts` — funcionando de forma idêntica localmente e em produção (**Vercel ↔ Azure Container Apps**):

```mermaid
sequenceDiagram
    actor Estudante
    participant PWA as PWA Next.js (Vercel)
    participant Proxy as Proxy Same-Origin (/api/*)
    participant API as FastAPI (Azure Container Apps)
    participant DB as SQLite + Azure Blob Sync

    Estudante->>PWA: Conclui Onboarding (Acordar→Dormir + fuso + LGPD)
    PWA->>Proxy: POST /api/sessions (consent_accepted=true)
    Proxy->>API: POST /sessions
    API->>DB: Cria sessão + token hash (SHA-256) + snapshot Blob
    API-->>Proxy: 201 Created + Set-Cookie: vezo_session (HttpOnly, 30d)
    Proxy-->>PWA: Cookie salvo pelo navegador (JS nunca lê o token!)

    Estudante->>PWA: Abre Drawer "Planejar" e clica em "Otimizar"
    PWA->>Proxy: POST /api/schedule/optimize (credentials: include)
    Proxy->>API: Calcula proposta com planning.py + audit_plan()
    API->>DB: Salva proposta status="pending" (base_version=v1)
    API-->>PWA: Retorna blocos propostos (borda tracejada)

    Estudante->>PWA: Clica em "Confirmar e aplicar"
    PWA->>Proxy: POST /api/schedule/proposals/{id}/confirm
    API->>DB: Reaudita + checa version==v1 + aplica + sync Blob
    API-->>PWA: 200 OK (schedule_version=v2)
```

!!! info "Por que Cookie `HttpOnly` + Proxy Same-Origin?"
    Salvar tokens no `localStorage` expõe a sessão a scripts maliciosos (XSS). Com cookie **`HttpOnly`** (30 dias, *sliding expiration*, `Cache-Control: no-store, private`), o JavaScript nunca lê o token e o proxy `/api/*` evita bloqueios de cookies cross-site no Safari/iOS e Chrome Android.

---

## 2. Persistência Durável: SQLite + Azure Blob Snapshot Sync (`M-11`)

:material-file-code-outline: [`src/api/storage.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/api/storage.py) e [`src/api/blob_sync.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/api/blob_sync.py)

O **Azure Container Apps** no plano *Azure for Students* provisiona ambientes *Express* (que não suportam montagem de volumes Azure Files) com `minReplicas: 0` (*scale-to-zero*). Para garantir que a rotina dos estudantes nunca se perca quando o contêiner hiberna ou recebe novo deploy:

1. **Startup:** o `VezoStore` baixa o snapshot mais recente de `vezo.db` via HTTPS SAS URL (`VEZO_DB_BLOB_SAS_URL`, armazenada como `secretref` no Azure).
2. **Escritas consistentes:** apenas operações de escrita disparam `sqlite3.Connection.backup` + PUT atômico para o Blob (`GET` = zero chamadas ao Blob).
3. **Shutdown gracioso + segurança:** faz flush no encerramento, nunca loga a SAS URL e sinaliza **`"db_persistent": true`** em `GET /api/health` (operando em modo `Single` com `maxReplicas: 1`).

---

## 3. Acesso Multiplataforma sem PII (QR Code + Código Curto)

:material-file-code-outline: [`src/api/main.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/api/main.py) e [`frontend/src/lib/qrcode-svg.ts`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/frontend/src/lib/qrcode-svg.ts)

Para permitir que o estudante use a mesma agenda no celular e no notebook **sem criar conta, e-mail ou senha (Zero PII)**:

1. No aparelho já conectado (**Ajustes → Conectar outro dispositivo**), `POST /sessions/pairing-code` gera um código único de **12 caracteres (60 bits de entropia, TTL de 5 minutos)** e renderiza um **QR Code SVG 100% local** (ISO/IEC 18004, sem API externa de QR) apontando para `/conectar#code=...` *(o código vai no fragmento `#`, nunca em query string de logs de servidor)*.
2. No segundo aparelho, a página `/conectar` envia `POST /sessions/link`, que consome o código atomicamente (com rate-limit por `X-Forwarded-For`), emite um novo token independente na tabela `session_tokens` e grava o cookie `HttpOnly`.
3. **Controle total LGPD:**
   - `POST /sessions/logout`: desconecta apenas o aparelho atual.
   - `DELETE /sessions/devices/others`: desconecta todos os outros aparelhos conectados.
   - `DELETE /sessions/me`: revoga **todos os dispositivos** (`ON DELETE CASCADE`), apaga agenda/preferências do SQLite e limpa todos os pontos privados da sessão no Qdrant.

---

## 4. Mapa dos Endpoints da API (`src/api/main.py`)

Todos os payloads são validados por **Pydantic v2** (`src/api/schemas.py`) e documentados automaticamente no Swagger (`/docs`).

| Grupo | Endpoints | O que faz na prática |
| :--- | :--- | :--- |
| **Saúde, Sessão & LGPD** | `GET /health`<br/>`POST /sessions` · `GET /sessions/me`<br/>`GET/PUT/PATCH /preferences`<br/>`POST /sessions/logout`<br/>`DELETE /sessions/devices/others`<br/>`DELETE /sessions/me` | Saúde completa (`git_sha`, `db_persistent`, `qdrant_ok`, `llm_configured`); sessão anônima com consentimento LGPD obrigatório (`403` sem aceite); preferências (`Acordar → Dormir`, `4h–14h`) e revogação total. |
| **Pareamento Multiplataforma** | `POST /sessions/pairing-code`<br/>`POST /sessions/link` | Gera e consome códigos curtos de 5 minutos (uso único, rate-limit) para conectar celular e desktop sem PII. |
| **Agenda & Recorrência Semanal** | `GET/POST /schedule`<br/>`PATCH/DELETE /schedule/{item_id}`<br/>`GET/POST /schedule/rules`<br/>`PATCH/DELETE /schedule/rules/{rule_id}`<br/>`POST /schedule/rules/{rule_id}/exceptions` | Compromissos avulsos, séries semanais flexíveis por dia da semana e exceções (`skip`/`override`). Bloqueia com **`HTTP 409`** invasão de sono ou edição acidental de fixos. |
| **Exportação `.ics`** | `GET /schedule/export.ics` | Gera arquivo iCalendar padrão **RFC 5545** para Google Agenda, Apple Calendar e Outlook. |
| **Metas & Planejamento** | `GET/POST/DELETE /goals`<br/>`POST /schedule/optimize`<br/>`POST /schedule/reallocate`<br/>`POST /schedule/proposals/{id}/confirm\|reject` | Persiste metas de estudo, gera propostas determinísticas ou rebalanceamento por imprevistos e só grava após confirmação explícita com trava de versão (`schedule_version`). |
| **RAG Privado & Importação** | `POST /documents/upload`<br/>`GET /documents` · `DELETE /documents/{filename}`<br/>`POST /documents/extract-schedule`<br/>`POST /schedule/imports/from-message`<br/>`POST /schedule/imports/{id}/confirm\|reject` | Recebe TXT (1 MB), DOCX (3 MB) e PDF/imagem/áudio (4 MB; até 10 arquivos/sessão), indexa em `vezo_user_private` isolado por `session_id` e extrai regras/eventos determinísticos com revisão obrigatória. |
| **Chat Multiagentes** | `POST /chat/query`<br/>`GET /chat/history` | Sincroniza o espelho `minha_agenda_vezo.txt` sob demanda (`schedule_sync.py`), executa o `MultiAgentOrchestrator` (`private` ou `demo`), trata `HTTP 429` explicitamente e salva histórico com citações. |

---

## 5. Exportação iCalendar (`.ics` — RFC 5545)

:material-file-code-outline: [`src/api/ics_export.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/api/ics_export.py) · `tests/test_ics_export.py`

- **Zero dependências externas:** serializador em Python puro seguindo estritamente a **RFC 5545** (`CRLF`, escape de caracteres reservados e *line folding* de 75 octetos UTF-8 sem quebrar acentos).
- **UTC (`...Z`) + `X-WR-TIMEZONE`:** compatível com Google Agenda, Apple Calendar e Outlook, incluindo eventos expandidos das regras recorrentes.
- **UIDs determinísticos (`<item_id>@vezo`):** reimportações atualizam os eventos sem criar duplicatas.
- **Filtros & LGPD:** aceita `horizon_start`/`horizon_end` (até 366 dias) e `include_sleep=true`; arquivo somente leitura sem `session_id`, tokens ou cookies.

---

## 6. Design System, Identidade Visual & PWA (`frontend/`)

:material-file-code-outline: [`frontend/src/styles/tokens.css`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/frontend/src/styles/tokens.css) · [`frontend/src/components/brand/vezo-mark.ts`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/frontend/src/components/brand/vezo-mark.ts) · [`docs/DESIGN.md`](../DESIGN.md)

Construído em **Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui**, o PWA adota estética limpa e autoral (sem gradientes genéricos nem poluição visual), guiada pela **Paleta Oficial 60-30-10**:

| Proporção | Cor Oficial | Hex | Papel na Interface |
| :--- | :--- | :---: | :--- |
| **60% Principal** | Cinza Concreto | `#F4F5F6` | Superfícies neutras e respiro visual (no Dark Mode, Ameixa Profundo `#160D17`) |
| **30% Secundária** | Roxo Vibrante | `#4A154B` | Identidade da marca, navegação, aulas fixas e ações primárias |
| **10% Destaque** | Limão Siciliano | `#C4E834` | Check da marca, selos de proposta da IA e acentos de alto contraste no Dark Mode |

### Principais recursos de UX entregues (`UX-01`–`UX-06`)

- **Nova Logo Oficial SVG + Splash Screen:** marca vetorizada (`V.` check Limão Siciliano em squircle Roxo) com animação de desenho respeitando `prefers-reduced-motion`, ícones PWA (`/icon/192`, `/icon/512`, `/icon/maskable`) e **Dark Mode sem FOUC**.
- **Visão Hoje / Semana / Mês (`DOM–SAB`):** no Desktop, quando o Chat é recolhido, a aba **Semana** ativa automaticamente uma **grade horizontal de 7 colunas** (estilo Planner) com cards compactos; no mobile, preserva layout focado com seletor de horário acessível (`TimePickerField`, passos de 5 min).
- **Chat Assistente Recolhível & Drawer `Planejar`:** painel lateral recolhível no Desktop preservando o histórico, botão unificado **`+ Novo`** (*Data única | Toda semana | Meta de estudo*), botão **`Planejar`** no topo abrindo o Drawer de Metas & Otimização, upload multimodal e gravador de áudio direto do microfone.
- **Linguagem visual semântica (WCAG AAA):**
  - **Fixos (Aulas/Trabalho):** bloco sólido com barra lateral marcada.
  - **Sono protegido:** faixa hachurada suave.
  - **Proposta da IA (pendente):** **borda tracejada** + selo Limão Siciliano (impossível confundir sugestão com item confirmado).
  - **Conflito detectado:** alerta vermelho com escopo temporal exato (pinta apenas a data realmente em conflito) e atalho para rebalancear.
  - **Estudo confirmado:** bloco sólido verde calmo após clique em **Confirmar e aplicar**.
