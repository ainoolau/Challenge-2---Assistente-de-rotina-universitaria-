# Jornada do Projeto — Como Construímos o Vezo

Esta página registra a evolução real de engenharia do **Vezo** da Sprint 1 até o congelamento do MVP (`11/12/2026`, com apresentação na banca em `14/12/2026`). Em vez de mostrar apenas o produto pronto, documentamos **cada gargalo encontrado, o que medimos empiricamente e o porquê de cada decisão técnica**.

---

## Linha do tempo de evolução

```mermaid
flowchart TD
    S2["Sprint 2 — Base Multimodal & Busca Vetorial<br/>25 docs LGPD · Qdrant 384d · Hit@3 90,9%"]
    S3["Sprint 3 — Benchmark LLM vs. RAG<br/>Golden Set (GS-01..12) · Zero-Shot vs. Naive vs. Guardrail"]
    M1["Evolução do RAG (#80 e #84)<br/>Chunking Estrutural v3.0.2 + Cross-Encoder alpha=0,50 → MRR 0,9318"]
    MA["Sistema Multiagentes + Motor Determinístico<br/>3 agentes Pydantic v2 · Sono protegido · Confirmação obrigatória"]
    MVP["MVP Integrado & Deploy Público<br/>FastAPI · SQLite + Azure Blob Sync · Vercel + Azure (4 GiB) + Qdrant Cloud"]
    RF["Reta Final Pós-QA (RF-01..RF-05)<br/>Recorrência Real · QR Code Zero-PII · RapidOCR Híbrido · UX-06 · Release main"]

    S2 --> S3 --> M1 --> MA --> MVP --> RF
```

---

## Fase 1 — Curadoria Multimodal e Privacidade (LGPD)

- **O desafio:** a rotina universitária vive espalhada em formatos heterogêneos (PDFs de editais e planos de ensino, prints de grades horárias, áudios de WhatsApp) frequentemente repletos de dados pessoais.
- **O que construímos:**
  - Curamos e anonimizamos **25 documentos reais** (`DOC-01` a `DOC-25`: 9 PDFs, 7 imagens, 8 áudios e 1 TXT com 8 perfis de rotina) em `data/samples/`.
  - Criamos o pipeline de extração multimodal (`src/data_pipeline/extractors.py`) e um **sanitizador local de PII** (`src/data_pipeline/sanitizer.py`) que mascara CPF, e-mail, telefone e matrícula **antes** de qualquer indexação ou chamada externa.
  - Adicionamos **guardrails automáticos no CI** bloqueando mídias fora de `data/samples/`, arquivos `> 10 MB`, `.env`, bancos locais e pesos de modelos (`.bin`, `.pt`, `.onnx`, `.safetensors`).
- **Lição aprendida (`M-01`):** o modelo inicial de embeddings (`all-MiniLM-L6-v2`, voltado ao inglês) falhava em buscas simples em português. A migração para **`paraphrase-multilingual-MiniLM-L12-v2` (384d, `COSINE`)** elevou o retrieval inicial para `Hit@3 = 90,9%`.

---

## Fase 2 — Prova Científica: LLM Puro vs. RAG vs. Guardrail

Antes de construir a interface, respondemos com métricas: **um LLM moderno sozinho resolve a rotina universitária, ou RAG + Guardrail são indispensáveis?**

Construímos o **Golden Set oficial v1.0.0** (`tests/benchmark_llm_rag_queries.json`): 11 perguntas factuais cobrindo PDFs, imagens e áudios (`GS-01`–`GS-11`) + 1 pergunta propositalmente fora de domínio (`GS-12` — nota de corte de Medicina na UnB), validado por JSON Schema Draft 2020-12.

| Experimento | O que descobrimos | Decisão resultante |
| :--- | :--- | :--- |
| **Cenário 1 — Zero-Shot (LLM puro)** | Sem acesso aos documentos, o modelo **alucinava** datas/horários e respondeu `GS-12` normalmente. Também diagnosticamos que `reasoning_effort="low"` consome orçamento interno de saída, levando à padronização de `max_completion_tokens=2048` (`M-02`). | LLM puro é inadequado para rotina acadêmica real. |
| **Cenário 3 — Naive RAG** | Passou a acertar fatos documentais, mas continuou chamando o LLM mesmo na `GS-12` com trechos irrelevantes. | RAG sem trava pré-LLM desperdiça tokens e mantém risco fora de escopo. |
| **Cenário 4 — Guardrail RAG** | Com trava pré-LLM (`top_score >= 0,50`), **11/11 perguntas válidas passaram** e **`GS-12` foi bloqueada com `0` tokens gastos**. | **Arquitetura aprovada** como núcleo oficial do Vezo. |

---

## Fase 3 — Diagnóstico Profundo e Evolução do Retrieval (`#80` e `#84`)

Auditando os erros qualitativos do Cenário 4, chegamos à **causa raiz** (`M-05`):

1. **Chunks fixos de 500 caracteres** cortavam tabelas no meio e separavam o identificador do estudante da sua rotina em `perfis_rotina_forms.txt`.
2. **Truncamento silencioso:** o encoder `paraphrase-multilingual-MiniLM-L12-v2` possui `max_seq_length = 128` tokens reais — tudo além disso era descartado em silêncio.
3. **Decisão científica sobre Fine-Tuning (`M-04`):** testamos *fine-tuning* com *Triplet Loss* sobre os 162 chunks antigos e as métricas **pioraram**. Em vez de insistir em overfitting sobre dados fragmentados, pausamos o fine-tuning e investimos em **engenharia de dados e ranking**.

### Resultados das duas ondas de melhoria

1. **Chunking Estrutural + Contextual Retrieval (`#80`, `INGESTION_VERSION = "3.0.2"`):**
   - Perfis isolados, preservação de linhas de tabelas, cabeçalho contextual compacto (`[Documento: ... | Perfil/Seção: ...]`) e controle estrito pelo tokenizador real (`MAX_EMBEDDING_TOKENS = 128`).
   - Resultado: `Hit@1` saltou de `54,5% → 63,6%` no `EVAL_DATASET` e alcançou `72,7%` (`Hit@3 = 100%`) no Golden Set.
2. **Reranking em 2 Etapas (`#84`):**
   - Busca `Top-10` via Bi-Encoder seguida de reordenação `Top-3` via Cross-Encoder multilíngue (`mmarco-mMiniLMv2-L12-H384-v1`).
   - Estudo de ablação demonstrou que a **fusão convexa `50% Cross-Encoder + 50% Cosseno` (`alpha = 0,50`)** superou o Cross-Encoder puro em transcrições do Whisper e preservou margem positiva limpa (`+0,0501`) no limiar **`0,24`**.
   - Resultado no Golden Set: **`Hit@1 = 90,9%` (+18,2 pp)** e **`MRR = 0,9318`**, mantendo **`100%` de bloqueio em `GS-12`**.

---

## Fase 4 — Sistema Multiagentes + Motor Determinístico

Separamos estritamente **interpretação linguística (IA)** de **cálculo e regras (código Python)**:

- **`ResearchAgent`**: decompõe perguntas compostas, consulta o Qdrant, aplica o guardrail pré-LLM e **verifica caractere por caractere** se cada citação existe literalmente no trecho recuperado.
- **`AnalysisPlanningAgent`**: redige afirmações vinculadas a `[C1: arquivo.ext]` e delega 100% da alocação de horários ao motor determinístico (`src/core/planning.py`).
- **`ValidationAgent`**: audita em **2 níveis** (1º regras estruturais e `audit_plan()` em código com `0` tokens; 2º auditoria semântica LLM), com no máximo **1 rodada de correção** (teto de 6 chamadas LLM) e abstenção segura em caso de falha persistente.
- **Motor `src/core/planning.py`**: aloca blocos sustentáveis (`30–60 min`) no fuso IANA, respeitando virada de meia-noite, horário de verão (DST), sono protegido, buffers e compromissos fixos — sempre com `requires_confirmation=True`.

---

## Fase 5 — Produto Integrado, Observabilidade e Deploy Público

- **API FastAPI (`src/api/`) + MLOps (`src/mlops/tracker.py`):** sessões com cookie `HttpOnly` (30 dias, sliding expiration), CRUD protegido (`HTTP 409` contra invasão de sono ou edição acidental de fixos), otimização/rebalanceamento com versionamento otimista, exportação `.ics` (RFC 5545), RAG privado (`vezo_user_private`) + gravação de áudio ao vivo e telemetria sanitizada no MLflow.
- **Infraestrutura Pública Gratuita (`M-11`):** **Vercel** (PWA + proxy same-origin `/api/*`) + **Azure Container Apps** (`Brazil South`, `2 vCPU / 4 GiB RAM`, `VEZO_ENABLE_RERANKER=true`) + **Qdrant Cloud (`sa-east-1`)** + **Azure Blob Snapshot Sync** (`src/api/blob_sync.py`, garantindo `"db_persistent": true` sobre Express Environments mesmo com *scale-to-zero*).

---

## Fase 6 — Hardening Pós-QA, Migração RapidOCR & Fechamento (`RF-01`–`RF-05`)

Os testes reais da equipe no celular e no desktop revelaram melhorias de altíssimo impacto entregues na reta final:

1. **Recorrência Semanal Real & Horários Flexíveis por Dia (`M-11`):** tabelas `schedule_rules` e `schedule_rule_exceptions` (`skip`/`override`) + expansor puro `src/api/recurrence.py` (`ZoneInfo` DST-safe), permitindo editar um dia isolado ou toda a série com horários e deslocamentos diferentes por dia da semana.
2. **Acesso Multiplataforma Zero-PII (`M-11`):** pareamento entre celular e computador via **QR Code SVG 100% local** (ISO/IEC 18004) e código curto de 5 minutos (`/conectar`), com `POST /sessions/logout`, `DELETE /sessions/devices/others` e `DELETE /sessions/me` (revogação total LGPD).
3. **Importação Determinística de Grades & Gate Anti-Ementa (`RF-02`, `M-13`):** refatoração de `src/api/document_import.py` para o LLM extrair apenas regras semanais compactas (~70% menos tokens), delegando 100% da expansão de datas ao `recurrence.py` + `planning.py`, com gate pré-LLM (`has_concrete_schedule_signals()`) que impede falsos positivos em ementas/grades curriculares sem horário.
4. **Tabelas em PDF + Migração para RapidOCR Híbrido (`RF-03`/`RF-04`, `M-14`):** ativação de `pymupdf.find_tables()` em PDFs digitais e **Spike A/B** provando superioridade do **RapidOCR (`onnxruntime`, `latin_PP-OCRv5_rec_mobile`)** sobre o Tesseract (`+15%` acentos PT-BR, `0` dias corrompidos, `63` linhas Markdown em tabelas sem borda, `+18,2 pp Hit@1` no `EVAL_DATASET`, `~60 MB` RSS em repouso). Migração concluída em modo híbrido (folha de contato em lote para grades com bordas + reconstrução geométrica `(x, y)` em `src/data_pipeline/ocr_layout.py`), removendo 100% do Tesseract do código e do `Dockerfile`.
5. **UX Desktop & Identidade Visual (`UX-06`, `M-15`):** nova logo oficial vetorizada em SVG (`V.` Limão Siciliano em squircle Roxo), Dark Mode sem FOUC, **grade semanal horizontal de 7 colunas (`DOM–SAB`)** no Desktop, Chat lateral recolhível preservando histórico e **Drawer `Planejar`** no topo.
6. **Rodada Final de QA & Prontidão para `main` (`PRs #123–#127`, `M-17`):** correções de sono/mobile, horários falados em áudio, contrato `HTTP 429` no chat e garantia do espelho da agenda (`minha_agenda_vezo.txt`) no Top-3 — culminando em **`237/237` testes verdes** e **`10/10 PASS`** ao vivo em produção (`c2abef4`).

!!! note "Gestão madura de escopo (`M-09` e `M-12`)"
    Para proteger a qualidade do congelamento em `11/12/2026`, registramos formalmente em [`MEMORY.md`](../MEMORY.md) os cortes conscientes para pós-MVP: fine-tuning de embeddings (`#16`), extrator JSON isolado (`#52`), fixtures redundantes (`#53`), busca híbrida BM25+Dense+RRF (`P2-06`), Google Calendar OAuth (`P2-02`) e fallback VLM sob demanda (`P2-04`).
