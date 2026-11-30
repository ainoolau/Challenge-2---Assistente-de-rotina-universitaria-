# Guia de Estudos — API FastAPI, Segurança, `.ics` & PWA

> **Objetivo desta página:** mostrar como o backend em Python e o aplicativo web instalável (PWA) trabalham juntos para entregar uma experiência rápida, segura e agradável no celular e no desktop.

---

## 1. Como o Frontend (PWA) conversa com a API (FastAPI)

No Vezo, a comunicação entre o **PWA Next.js** (`frontend/`) e a **API FastAPI** (`src/api/main.py`) foi pensada para funcionar tanto em desenvolvimento local quanto em produção (Vercel + Docker/HF Spaces) sem dor de cabeça com cookies bloqueados entre domínios.

```mermaid
sequenceDiagram
    actor Estudante
    participant PWA as PWA Next.js (frontend/)
    participant Proxy as Proxy Same-Origin (/api/*)
    participant API as FastAPI (src/api/main.py)
    participant DB as SQLite (vezo.db)

    Estudante->>PWA: Conclui Onboarding (sono + fuso + consentimento)
    PWA->>Proxy: POST /api/sessions
    Proxy->>API: POST /sessions
    API->>DB: Cria sessão + token hash (SHA-256)
    API-->>Proxy: 201 Created + Set-Cookie: vezo_session (HttpOnly)
    Proxy-->>PWA: Cookie salvo pelo navegador (JS não lê!)

    Estudante->>PWA: Clica em "Otimizar semana"
    PWA->>Proxy: POST /api/schedule/optimize (credentials: include)
    Proxy->>API: Calcula proposta com planning.py + audit_plan()
    API->>DB: Salva proposta como status="pending" (base_version=v1)
    API-->>PWA: Retorna blocos propostos (borda tracejada)

    Estudante->>PWA: Clica em "Confirmar e aplicar"
    PWA->>Proxy: POST /api/schedule/proposals/{id}/confirm
    API->>DB: Reaudita + checa version==v1 + aplica em transação atômica
    API-->>PWA: 200 OK (schedule_version=v2)
```

!!! info "Por que usar Cookie `HttpOnly` + Proxy Same-Origin?"
    Guardar tokens de sessão no `localStorage` expõe o usuário a roubo de token via scripts (XSS). Usando cookie **`HttpOnly`**, o JavaScript da página **nunca consegue ler o token** — o navegador envia automaticamente em cada chamada (`credentials: "include"`). Com o proxy em `frontend/next.config.ts` (`/api/*` → backend), o PWA e a API parecem estar no **mesmo domínio**, evitando bloqueios de cookies de terceiros no Safari/iOS e Chrome!

---

## 2. Mapa dos Endpoints da API (`src/api/main.py`)

Todos os payloads entram e saem validados por **Pydantic v2** (`src/api/schemas.py`). Quando o backend está rodando, a documentação interativa Swagger fica em `/docs`.

| Grupo | Endpoints | O que faz na prática |
| :--- | :--- | :--- |
| **Saúde & Sessão** | `GET /health`<br/>`POST /sessions`<br/>`GET /sessions/me`<br/>`GET/PUT/PATCH /preferences` | Verifica saúde de SQLite, Qdrant e Groq; cria sessão anônima de MVP com cookie `HttpOnly`; gerencia fuso IANA, janela de sono e consentimento LGPD. |
| **Agenda (CRUD)** | `GET /schedule`<br/>`POST /schedule`<br/>`PATCH /schedule/{item_id}`<br/>`DELETE /schedule/{item_id}` | Lista compromissos, conflitos (`input_conflicts`) e janelas livres (`free_windows`). Bloqueia com **`HTTP 409`** qualquer tentativa de invadir o sono protegido ou editar/apagar item fixo sem `force_fixed=true`. |
| **Exportação `.ics`** | `GET /schedule/export.ics` | Gera arquivo iCalendar padrão **RFC 5545** para Google Agenda, Apple Calendar e Outlook (detalhes na seção 4 abaixo). |
| **Metas & Planejamento** | `GET/POST/DELETE /goals`<br/>`POST /schedule/optimize`<br/>`POST /schedule/reallocate`<br/>`POST /schedule/proposals/{id}/confirm\|reject` | Persiste metas de estudo, gera propostas determinísticas ou rebalanceamento por imprevistos e só grava após confirmação explícita com trava de versão (`409` se a agenda mudou no meio tempo). |
| **RAG Privado & Importação** | `POST /documents/upload`<br/>`GET /documents`<br/>`POST /documents/extract-schedule`<br/>`POST /schedule/imports/from-message`<br/>`POST /schedule/imports/{id}/confirm\|reject` | Recebe PDFs, imagens, Word/TXT e áudios (até 10 MB), indexa na coleção privada `vezo_user_private` isolada por `session_id` e extrai propostas de compromissos com confirmação obrigatória. |
| **Chat Multiagentes** | `POST /chat/query`<br/>`GET /chat/history` | Espelha automaticamente a agenda da sessão no RAG privado (`schedule_sync.py`), executa o `MultiAgentOrchestrator` (escopo `private` ou `demo`) e salva histórico + citações. |

---

## 3. RAG Privado + Espelho Automático da Agenda

Uma das funcionalidades mais legais do Vezo é que o chat **conhece a rotina atualizada do estudante sem precisar que ele digite tudo de novo**:

1. Quando você pergunta no chat no modo privado (`scope: "private"`), o módulo `src/api/schedule_sync.py` gera um resumo estruturado e atualizado da sua agenda + metas e sincroniza na coleção `vezo_user_private` sob a fonte reservada `agenda_vezo_atual.txt` (usando hash para só reindexar quando algo mudou!).
2. Ao mesmo tempo, qualquer PDF, print de grade ou áudio gravado direto no microfone do PWA entra na mesma coleção privada, **sempre filtrado por `user_id == session_id`**.
3. Nenhuma sessão consegue enxergar documentos ou agenda de outra sessão (validado em `tests/test_api.py` e `tests/test_ics_export.py`).

---

## 4. Exportação iCalendar (`.ics` — RFC 5545)

:material-file-code-outline: `src/api/ics_export.py` · `tests/test_ics_export.py` · Botão **"Exportar .ics"** no Dashboard

Para que o estudante leve sua rotina do Vezo para o **Google Agenda**, **Apple Calendar** ou **Outlook**, implementamos o endpoint `GET /schedule/export.ics` com decisões simples e robustas:

- **Zero dependências externas novas:** serializador enxuto em Python puro seguindo estritamente a **RFC 5545** (quebras de linha `CRLF`, escape de vírgulas/ponto-e-vírgula/quebras de texto e *line folding* em 75 octetos UTF-8 sem cortar letras acentuadas no meio).
- **Horários em UTC (`...Z`) + `X-WR-TIMEZONE`:** garante compatibilidade universal entre calendários sem depender de blocos `VTIMEZONE` frágeis — o app de calendário converte automaticamente para o fuso local do celular.
- **UIDs determinísticos (`<item_id>@vezo`):** se o estudante exportar de novo depois de ajustar a rotina, o calendário externo atualiza os eventos em vez de duplicá-los.
- **Filtros opcionais:** aceita `horizon_start`/`horizon_end` (até 366 dias) e `include_sleep=true` para quem quiser bloquear visualmente o sono no calendário externo.
- **LGPD:** o arquivo exportado é **somente leitura** e **não contém `session_id`, cookies ou tokens**.

---

## 5. Design System & PWA Instalável (`frontend/`)

:material-file-code-outline: `frontend/src/styles/tokens.css` · `docs/DESIGN.md`

O frontend foi construído em **Next.js (App Router) + TypeScript + Tailwind CSS + shadcn/ui**, evitando a estética genérica de *vibe coding* (sem gradientes roxo-para-azul nem bolhas decorativas) e seguindo a **Paleta Oficial 60-30-10 votada pela equipe**:

| Proporção | Cor Oficial | Hex | Papel na Interface |
| :--- | :--- | :---: | :--- |
| **60% Principal** | Cinza Concreto | `#F4F5F6` | Superfícies neutras e respiro visual (reduz fadiga em uso diário) |
| **30% Secundária** | Roxo Vibrante | `#4A154B` | Identidade da marca, navegação, aulas fixas e ações primárias |
| **10% Destaque** | Limão Siciliano | `#C4E834` | Destaques pontuais, selos de proposta da IA e acentos no modo escuro |

### Linguagem visual semântica da rotina

Todo tipo de bloco na agenda tem uma assinatura visual única (pensada também para daltonismo e alto contraste **WCAG AAA**):

- **Aulas / Trabalho (fixos):** bloco sólido com barra lateral marcada (nunca movidos automaticamente).
- **Sono protegido:** faixa hachurada suave (bloqueio visual imediato).
- **Proposta da IA (pendente):** **borda tracejada** oliva + selo Limão Siciliano — deixando impossível confundir uma sugestão ainda não confirmada com um compromisso já salvo.
- **Conflito detectado:** alerta vermelho acionável com atalho direto para resolver no Assistente ou rebalancear blocos flexíveis.
- **Estudo confirmado:** bloco sólido verde calmo após clique em **Confirmar e aplicar**.
