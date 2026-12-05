# MEMORY — Memória Técnica, Decisões Arquiteturais e Lições Aprendidas

> Registro vivo de decisões consolidadas, incidentes diagnosticados e armadilhas conhecidas no projeto **Vezo**. Todo agente ou desenvolvedor deve consultar este arquivo antes de alterar retrieval, prompts, modelos, infraestrutura ou contratos.

---

## 1. Decisões de Arquitetura e Produto

### `M-01` — Migração para Embeddings Multilíngues (384d)
- **Contexto:** O modelo inicial `all-MiniLM-L6-v2` (voltado ao inglês) apresentou baixa qualidade de recuperação em consultas em português sobre grades, editais e áudios transcritos.
- **Decisão:** Padronizar `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384 dimensões, distância `COSINE`) na ingestão, retrieval, benchmark e multiagentes.
- **Armadilha conhecida:** `.env.example` ainda referencia `all-MiniLM-L6-v2` de uma fase anterior — **não reverter** o código para o modelo antigo. Qualquer troca futura de encoder exige recriar toda a coleção `rotina_estudante_multimodal`.

### `M-02` — Limite de Tokens de Saída com `openai/gpt-oss-20b` (Groq)
- **Contexto:** Mesmo com `include_reasoning=False`, o parâmetro `reasoning_effort="low"` consome tokens internos dentro do orçamento de `max_completion_tokens`. Limites de `512` e `1024` causaram truncamento (`finish_reason="length"`) em perguntas como `GS-07`, `GS-08` e `GS-11`.
- **Decisão:** Padronizar **`max_completion_tokens=2048`** nos executores Groq (`zero_shot.py`, `guardrail_rag.py` e `src/agents/llm.py`) e rejeitar qualquer resposta cujo `finish_reason != "stop"`.

### `M-03` — Política de Retries, `User-Agent` (HTTP 403) e Pacing contra Cota (HTTP 429)
- **Incidentes diagnosticados:**
  1. Requisições `urllib.request` com `User-Agent` padrão do Python receberam **HTTP 403** na Groq. Adicionar `User-Agent` explícito (`vezo-benchmark/1.0` e `vezo-multiagents/1.0`) resolveu o problema.
  2. Execuções multiagentes sequenciais dispararam **HTTP 429** por taxa de requisições na Groq.
- **Decisão:** Manter `User-Agent` explícito; **não fazer retries ocultos** que mascarem falhas; aplicar pacing configurável (`--min-call-interval 15` no modo `live`) separando no trace `rate_limit_wait_ms` da latência HTTP real (`latency_ms`).

### `M-04` — Fine-Tuning de Embeddings (Triplet Loss) Pausado
- **Evidência:** Testes preliminares de fine-tuning com Triplet Loss sobre os 162 chunks atuais degradaram o retrieval em comparação ao modelo pré-treinado original, pois os fragmentos de 500 caracteres continham informação incompleta/descontextualizada.
- **Decisão:** **Não** investir em novos experimentos de fine-tuning antes de implementar **Chunking Estrutural + Contextual Retrieval** e reavaliar a base.

### `M-05` — Causa Raiz das Lacunas de Retrieval (`GS-01`, `GS-05`, `GS-06`, `GS-08`, `GS-10`)
- **Diagnóstico:** O fatiamento fixo de `500` caracteres (`overlap=50`) separa linhas de tabelas/calendários, quebra cláusulas de editais e descola o identificador do estudante de sua rotina em `perfis_rotina_forms.txt` (gerando mistura de perfis em `GS-10` e abstenções por falta de contexto em `GS-01/05/06/08`). Além disso, o `paraphrase-multilingual-MiniLM-L12-v2` no SentenceTransformers possui `max_seq_length = 128` tokens reais (truncando silenciosamente o fim de chunks maiores).
- **Resolução (`#80` / `INGESTION_VERSION = "3.0.2"`):** Implementado chunking estrutural por documento (isolamento estrito de perfis/campos em `perfis_rotina_forms.txt`, preservação de linhas de tabelas/calendários e quebra por seções/parágrafos com janela `900`/`160`), cabeçalho contextual compacto (`[Documento: ... | Perfil/Seção/Localização: ...]`, com proteção contra títulos/cláusulas longas) e controle pelo tokenizador real (`MAX_EMBEDDING_TOKENS = 128`).
- **Evidência Antes vs. Depois (25 docs reais):** `Hit@1` subiu de `54,5%` para `63,6%` (+9,1 pp), `MRR` subiu de `0,7197` para `0,7424`, `Hit@3` manteve `90,9%` e `GS-12` (fora de domínio) permaneceu seguro em `0,430` (`< 0,50`). **Ponto de atenção:** `Hit@5` passou de `100%` para `90,9%` (1 query caiu fora do Top-5 com o maior número de chunks granulares <= 128 tokens) — a ser endereçado na próxima etapa de **Reranking Top-10 → Top-3 (`#84`)**.

### `M-06` — Motor de Agenda 100% Determinístico e Sem Escrita Automática
- **Decisão:** Cálculos de intervalo, proteção de sono (padrão `22h–06h` no fuso IANA, incluindo virada de meia-noite e transição de horário de verão/DST), detecção de conflitos pré-existentes (`input_conflicts`) e auditoria (`audit_plan`) pertencem exclusivamente a `src/agents/planning.py`.
- **Regra inegociável:** O LLM **nunca** calcula horários em prosa, **nunca** altera a agenda diretamente (`requires_confirmation=True`) e **nunca** pode anular uma reprovação determinística do `ValidationAgent`.

### `M-07` — Direção Oficial de Produto e Frontend (Alinhada em `19/11/2026`)
- **Decisão:**
  - **Entrega final:** `11/12/2026`.
  - **Backend:** FastAPI (`src/api/`) expondo RAG, multiagentes e **sessões persistentes**.
  - **Frontend:** **PWA responsivo** instalável no celular em **Next.js / React + Tailwind CSS + shadcn/ui** (`frontend/`), com Dashboard (Hoje/Semana/Mês), visualizador de cenário/prioridades/conflitos e chat integrado.
  - **Estética:** limpa e autoral — **proibido** visual genérico de *vibe coding* (gradientes roxo-para-azul, excesso de ícones em bolhas super-arredondadas).
  - **Paleta:** ainda em discussão pela equipe (candidata externa fora do repositório); usar **tokens semânticos CSS** desacoplados para troca trivial posterior.
  - **Integrações externas (`.ics`, Google Calendar):** escopo plus / pós-MVP se sobrar tempo.

### `M-08` — Reranking em 2 Etapas (Top-10 → Top-3) e Recalibração do Limiar (`#84`)
- **Modelo adotado:** `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (multilíngue com suporte a português) sobre os `Top-10` candidatos do Qdrant (`paraphrase-multilingual-MiniLM-L12-v2`, `INGESTION_VERSION = "3.0.2"`, `265` chunks).
- **Por que fusão convexa (`alpha = 0.50`) em vez de Cross-Encoder puro (`alpha = 1.0`):**
  - Cross-Encoder puro (`sigmoid(logit)`) elevou `Hit@1` no Golden Set (`72,7% → 90,9%`), mas colapsou scores em transcrições ruidosas do Whisper `tiny` (`EVAL_DATASET Hit@3: 90,9% → 72,7%`) e gerou margem negativa (`GS-01 = 0.0188 < GS-12 = 0.0323`).
  - A fusão `0.50 * sigmoid(logit) + 0.50 * cosine` preserva o intervalo `[0, 1]` (compatível com `EvidenceChunk.score`), mantém **`Hit@1 = 90,9%`** (+18,2 pp) e **`MRR = 0.9318`** (+0.0985) no Golden Set (`Hit@5 = 100%`), melhora o `EVAL_DATASET` (`Hit@1: 63,6% → 72,7%`, `MRR: 0.7424 → 0.7879`, `Hit@3 = 90,9%`) e restabelece margem positiva limpa (`+0.0501`) entre factuais (`min = 0.2667`) e `GS-12` (`0.2166`).
- **Limiar recalibrado:** **`0.24`** quando `VEZO_ENABLE_RERANKER=true` (mantendo **`0.50`** no bi-encoder padrão). `GS-12` permanece 100% bloqueado com `0` chamadas ao LLM.
- **Guardrail de memória/deploy:** `VEZO_ENABLE_RERANKER` vem `false` por padrão para não adicionar ~470 MB de RAM em deploys enxutos nem exigir download em CI; pode ser ativado por ambiente (`VEZO_ENABLE_RERANKER=true`). Ver [`reports/relatorio_reranking_f3_15.md`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/reports/relatorio_reranking_f3_15.md).

### `M-09` — Fechamento da Frente F2 e Corte Formal de Escopo Pós-MVP (`28/11/2026`)
- **Contexto:** Com o pipeline multimodal completo entregue na `develop` (ingestão batch idempotente `#50`, sanitização LGPD/PII e segregação do corpus `#51`, chunking estrutural + Contextual Retrieval `#80`, RAG privado por sessão `#81`, upload multimodal e gravação de áudio ao vivo via navegador no PR `#107`), restavam apenas duas tasks opcionais em `Backlog` na Frente F2 (`#52` e `#53`), além do histórico de fine-tuning (`#16`).
- **Decisão (priorização rumo à entrega final `11/12/2026`):**
  - **`#52` (`[TASK-F2-04]` Extrator JSON estruturado de datas/horários com origem verificável):** formalmente **adiada para Pós-MVP** (`not planned` no ciclo atual). O fluxo de consulta a prazos/horários com citação literal verificada e proposta de agenda sujeita a confirmação já é atendido ponta a ponta pelo `ResearchAgent` + `planning.py` + `ChatProposal`.
  - **`#53` (`[TASK-F2-05]` Fixtures sintéticas extras e validação de qualidade da base):** formalmente **cortada do MVP** (a própria especificação previa corte caso os testes P0 já cobrissem os três formatos). A cobertura já existe em `tests/test_ingestion_audit.py`, `tests/test_chunking_structural.py`, `tests/test_reranker.py`, `tests/test_api.py` e no benchmark real sobre os 25 documentos multimodais.
  - **`#37` (`[US-F2-02]`) e `#30` (`[EPIC-F2-01]`):** fechados como **concluídos para o escopo do MVP** após entrega de `#3`, `#36`, `#50`, `#51`, `#80`, `#81` e PR `#107`.
  - **Itens mantidos fora do escopo crítico do MVP (registro consolidado):** `#16` (`[TASK-F3-02]` Fine-Tuning de Embeddings — preservado em `Backlog` como referência histórica `M-04`), `#52` (`[TASK-F2-04]` — pós-MVP), `#53` (`[TASK-F2-05]` — dispensado por cobertura P0) e `#70` (`[TASK-F4-06]` Exportação `.ics` — `P2`, somente se sobrar tempo após `#83` Deploy Público e `#85` Pitch/Demo Final).

### `M-10` — Fixes de Produção Pós-Testes Mobile (`PR #112`) e Próximas Frentes em Avaliação (`02/12/2026`)
- **Consolidado em `develop` (`PR #112`):**
  - **Persistência:** cookie `vezo_session` com `Max-Age=2592000` (30d) + sliding expiration + `Cache-Control: no-store, private` + `VezoStore` endurecido (`RLock`, `journal_mode=DELETE`, `busy_timeout=15000`, `synchronous=FULL`) para montagem de **Azure Files em `/data`** (`nobrl`, `docs/deploy_mvp.md §3.1`).
  - **LGPD & Ajustes:** `POST /sessions` exige `consent_accepted=True`, `/preferences` bloqueia `false`, `require_session` bloqueia sessões sem aceite (`403`), novo `DELETE /sessions/me` limpa Qdrant privado + SQLite + cookie; navegação oculta antes do aceite e rota dedicada `/ajustes` sem checkbox desmarcável.
  - **Uploads multimodais & CI leve:** constantes e `ExtractionValidationError` isolados em `src/data_pipeline/limits.py` (sem dependências pesadas como `pymupdf`/`whisper`, mantendo o CI leve verde); limites por tipo alinhados ao teto de `4,5 MB` da Vercel Hobby (TXT 1 MB, DOCX 3 MB, PDF/imagem/áudio 4 MB, 10 arquivos/sessão), gate anti-silêncio/alucinação Whisper e gate OCR `image_to_data` calibrados `25/25` em `data/samples/`; novo `DELETE /documents/{filename}`.
  - **UX Mobile:** `TimePickerField` (passos de 5 min) substituindo `<input type="time">` (evita corte no Android), layout mobile compacto do Chat com modal de Meus Arquivos e cartão educativo de escopo.
- **Frentes registradas para debate na próxima sessão (após QA externo):** ver [`docs/proposta_multiplataforma_e_ux_clean.md`](proposta_multiplataforma_e_ux_clean.md) — contém especificação comparativa de **Acesso Multiplataforma** (Opção A: QR Code + Código curto 5 min sem PII vs. Opção B: conta leve) e a **Auditoria de Poluição Visual do PWA** (7 focos + roadmap `UX-01..UX-05` + skills públicas `vercel-labs/agent-skills: web-design-guidelines` e `anthropics/skills: frontend-design`).

### `M-11` — Pacote Pós-QA: Recorrência Real, Horários Flexíveis, UX Clean, Dark Mode e Multiplataforma (`03/12/2026`)
- **Decisão de Banco de Dados (SQLite mantido no MVP + Azure Blob Snapshot Sync):** os incidentes de produção pós-QA (`405 Method Not Allowed` em `DELETE /sessions/me` e *"Sessão anterior não encontrada"*) foram causados por **drift de deploy** (Vercel à frente de uma revisão antiga do `vezo-api` no Azure Container Apps, pois `docker-publish.yml` não atualizava a revisão), ausência de persistência em `/data` e uma *race condition* no submit do onboarding (`onboarding-view.tsx`) — **não** por limitação do SQLite. Como o **Azure for Students** provisiona Container Apps em modo **Express** (onde `Storage`/Azure Files retorna `ExpressEnvironmentResourceNotSupported`), adotamos **SQLite + Azure Blob Snapshot Sync via HTTPS SAS URL** (`src/api/blob_sync.py`, stdlib pura, `sqlite3.Connection.backup`, push apenas em escritas + flush no shutdown, segredo armazenado como `secretref` no Azure e nunca logado), mantendo `Active Revisions Mode = Single`, `maxReplicas: 1`, `minReplicas: 0` e `"db_persistent": true` em `GET /health`. *(MySQL/MariaDB descartado: Azure MariaDB foi aposentado e MySQL exigiria reescrita de DDL/upserts sem ganho no MVP; caso escale horizontalmente no pós-MVP, evoluir para PostgreSQL gerenciado.)*
- **Recorrência Semanal Real + Horários Flexíveis por Dia:** novas tabelas `schedule_rules` (`day_entries_json` com `WeekdayCode` `"sun".."sat"`, horários, modalidade e deslocamento independentes por dia) + `schedule_rule_exceptions` (`skip`/`override`) + expansor puro `src/api/recurrence.py` (`ZoneInfo` DST-safe). Preserva 100% os contratos de `src/core/planning.py`, `src/agents/planning.py` e `src/agents/schemas.py`, integrando-se em `GET /schedule` (horizonte até 62d no Mês), `optimize`, `reallocate`, `chat/query`, `schedule_sync.py` e `export.ics`.
- **Proteção de Qualidade de Vida (Sono):** ordem invertida para **Acordar → Dormir** (Onboarding e Ajustes), validação dura em `src/api/schemas.py` (`4h` a `14h` → `422`) + 4 faixas graduadas na UI (`<4h` / `>14h` bloqueio com botão *"Inverter horários"*; `4h–5h59` trava suave com confirmação consciente + *"Ajustar para 7h"*; `6h–6h59` dica leve; `>=7h` limpo).
- **Acesso Multiplataforma (Opção A — Zero PII):** tabelas `session_tokens` (backfill idempotente de `sessions.token_hash`) e `pairing_codes` (código 12 chars / 60 bits / TTL 5 min / consumo atômico / rate-limit por `X-Forwarded-For`), QR Code SVG 100% local (ISO/IEC 18004 em `frontend/src/lib/qrcode-svg.ts`) via fragmento seguro `/conectar#code=...`, `POST /sessions/logout` (sair só deste aparelho), `DELETE /sessions/devices/others` e `DELETE /sessions/me` revogando todos os aparelhos via `ON DELETE CASCADE`.
- **Calendário, UX Clean, Dark Mode e Auditoria `skills.sh`:** semana padronizada em `DOM–SAB`, scroll independente no Chat Desktop (`sticky top-16 h-[calc(100dvh-4rem)]`), Dark Mode sem FOUC (`ThemeProvider` + `color-scheme: dark`), todos os 7 focos de despoluição (`UX-01..UX-05`) e auditoria aplicada com `vercel-labs/agent-skills: web-design-guidelines` + `anthropics/skills: frontend-design`.

### `M-12` — Fixes de Captura de Grades, Escopo de Conflitos e Gargalo Estrutural de OCR vs. VLM (`05/12/2026`)
- **Bugs estruturais corrigidos (`fix/schedule-ocr-import-conflicts`):**
  1. **OCR descartando dias da semana em banners coloridos (`src/data_pipeline/extractors.py`):** `_ocr_com_metricas` filtrava `conf >= 30` na reconstrução de linhas e apagava tokens que o próprio Tesseract havia lido corretamente (`Quarta-feira` com `conf=2..6` sobre faixa colorida). Mantido o gate de qualidade intacto (`conf >= 45`), mas preservando tokens temporais/dias da semana (`_PRESERVED_LOW_CONF_OCR_TOKEN_RE`) com `0 <= conf < 30`.
  2. **Invariantes determinísticas na importação (`src/api/document_import.py`):** `audit_extracted_operations` agora recebe `now` para bloquear deterministicamente eventos no passado (`end_dt <= now`) e deduplicar sobreposições internas entre **Prova/PS/Substitutiva** e **Aula** no mesmo horário (prevalecendo a avaliação, zero auto-conflito); prompt reforçado para restringir aulas recorrentes exclusivamente aos dias da semana informados via `dates_by_weekday`.
  3. **Escopo temporal de conflitos no Frontend (`frontend/src/components/features/routine/schedule-utils.ts`):** `itemHasConflict()` comparava apenas `msg.includes(item.label)`, pintando todos os dias da semana de vermelho quando apenas 1 data tinha conflito. Agora valida também o timestamp ISO emitido por `detect_input_conflicts` contra `[item.start, item.end)` e ignora itens `allow_overlap=True`.
  4. **Contrato HTTP 429 explícito (`src/api/main.py`):** `/documents/extract-schedule` agora retorna `HTTP 429` (em vez de `503`) em rate limit de TPM da Groq, exibindo a mensagem clara em português no frontend.
- **Diagnóstico Arquitetural — Limite do Tesseract + Expansão por Prompt (Decisão pendente para entrega final `14/12` vs. justificativa de gargalo):**
  - **Por que NÃO adotar VLM em nuvem como extrator padrão:** (a) consome ~500–1.500 *vision tokens* por imagem, agravando o teto de TPM (`HTTP 429`) no free tier da Groq; (b) fere o princípio de **LGPD local**, pois hoje o texto é extraído no container da Azure e mascarado por `sanitizer.py` *antes* de qualquer envio externo, enquanto um VLM em nuvem receberia a imagem bruta (possivelmente contendo nome/matrícula/PII).
  - **Arquitetura alvo em 3 camadas (caso seja priorizada até `14/12` ou documentada como evolução no pitch):**
    1. **Camada 1 — Document Understanding / OCR *layout-aware* local (0 tokens, 100% LGPD local):** substituir Tesseract puro em imagens por motor neural leve em ONNX/CPU (ex.: **RapidOCR / PaddleOCR PP-Structure**) e adotar `pymupdf.find_tables()` (ou **Docling**) em PDFs tabulares, preservando cards, colunas e tabelas sem bordas pretas antes do `sanitizer.py`.
    2. **Camada 2 — Dívida Técnica Prioritária (Revisão Arquitetural pós-`07/12`):** `src/api/document_import.py` foi criado em `29/11` (`79e4f59`), *antes* de `src/api/recurrence.py` (`03/12`), e ainda delega ao LLM a expansão de aulas recorrentes em datas ISO soltas — violando a fronteira *"IA interpreta linguagem; código garante regras"* e causando erros de calendário no `gpt-oss-20b`. **Ação mapeada para auditoria/refatoração pós-segunda:** o LLM deve extrair apenas a especificação semântica/regra compacta (`label`, `weekdays`, `start_time`, `end_time`, `until_date`, `modality`), delegando 100% do cálculo de datas reais ao motor determinístico (`recurrence.py` + `planning.py`), o que elimina erros de dia da semana e reduz tokens em ~70%.
    3. **Camada 3 (Opcional / Fallback) — VLM sob demanda:** acionado apenas quando o OCR local falhar em imagens visuais muito caóticas (ex.: foto de lousa/quadro), mediante ciência do usuário.
  - **Triagem de upload em lote (ponto levantado em equipe sobre subir 5 arquivos mistos, ex.: 4 planos + 1 edital):** manter upload separado da extração de agenda (evita `HTTP 429` em lote) e evoluir futuramente para um **gate determinístico de sinais concretos de agenda** (exigindo pares dia/data + horário `HH:MM`, e não apenas vocabulário acadêmico como *"Disciplina"* ou *"Carga Horária"*, já que testes reais mostraram que usuários frequentemente enviam **grades curriculares/ementas** sem horário de aula).

---

## 2. Armadilhas Operacionais e Contratos Críticos

| Área | Armadilha / Regra | Como Proceder |
| :--- | :--- | :--- |
| **Python** | Versões `>=3.12` quebram dependências de IA do projeto. | Usar estritamente **Python 3.11.x** (`requires-python = ">=3.11,<3.12"`). |
| **Qdrant: Docker vs. Disco** | `ingestion.py` grava no Qdrant HTTP (`localhost:6333`), mas `retrieval.py` cai para `data/qdrant` se `QDRANT_URL` não estiver definida (e modo local aceita só 1 processo por vez). | Definir `QDRANT_URL=http://localhost:6333` ao usar o container Docker. Nunca rodar ingestão e leitura simultâneas sobre `data/qdrant`. |
| **API do `qdrant-client`** | `client.search(...)` foi removido/depreciado em versões recentes. | Usar sempre `client.query_points(...)`. |
| **Dependência `groq` SDK** | `naive_rag.py` e `guardrail_rag.py` importam o pacote `groq`, que não está listado em `pyproject.toml` nem `requirements.txt`. | Instalar `groq` separadamente para rodar Cenários 3/4. `zero_shot.py` e `src/agents/llm.py` usam apenas `urllib.request`. |
| **Separação de Contratos** | O sistema multiagentes (`src/agents/schemas.py`) e o benchmark (`tests/benchmark_result_schema.json`) têm finalidades distintas. | Não alterar o contrato `1.0.0` do benchmark ao evoluir multiagentes/API; não comparar métricas multiagente (até 5 chunks/refinamento) diretamente com Top-3 simples da Sprint 3. |
| **Guardrails CI / LGPD** | CI bloqueia pesos de modelos (`.bin`, `.pt`, `.pth`, `.gguf`, `.safetensors`, `.onnx`) em todo o repo, e mídias/PDFs/`>10 MB` fora de `data/samples/`. | Nunca versionar pesos, `.env`, `reports/multiagents/` ou arquivos de mídia fora de `data/samples/`. |
| **Gabarito do Golden Set** | `tests/benchmark_llm_rag_queries.json` contém `expected_answer`, `key_facts` e `evidence`. | Scripts de inferência devem ler **somente** `query_id` e `question`. |
| **Tesseract / FFmpeg no Windows** | Instalador do Tesseract traz apenas `eng`; `winget` do FFmpeg pode falhar. | Configurar `TESSERACT_CMD` e `TESSDATA_PREFIX` (com `por.traineddata`) e usar `imageio-ffmpeg` se necessário. |
