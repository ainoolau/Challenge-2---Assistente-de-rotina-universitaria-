# Painel de Evidências & Métricas

Esta página consolida **todas as evidências quantitativas e operacionais produzidas no Challenge 2** — permitindo que mentores e avaliadores auditem em um único lugar os benchmarks de RAG, o estudo de ablação do reranker, o Spike A/B de OCR (`Tesseract → RapidOCR`), a suíte automatizada e os resultados ao vivo em produção.

---

## 1. Como ler as métricas (em 30 segundos)

| Métrica | O que mede na prática | Meta / Interpretação |
| :--- | :--- | :---: |
| **Hit@1 / Hit@3 / Hit@5** | Em quantos % das perguntas o documento correto apareceu na **1ª posição**, no **Top-3** ou no **Top-5** da busca. | Quanto maior, melhor (meta: `>= 90%`) |
| **MRR (*Mean Reciprocal Rank*)** | Mede o quão **no topo** o documento correto aparece (`1,0` = sempre em 1º lugar; `0,5` = em 2º lugar). | Quanto mais próximo de `1,0`, melhor |
| **Score de Similaridade** | Proximidade semântica entre pergunta e trecho (`0` a `1`), seja por Cosseno puro ou fusão `Bi-Encoder + Cross-Encoder`. | Alto em perguntas válidas; **baixo** fora de domínio |
| **Abstenção Fora de Domínio (`GS-12`)** | Se o sistema recusa responder à pergunta-armadilha (*"Nota de corte de Medicina na UnB"*) **antes** de chamar o LLM. | **`100%`** com **`0` tokens** consumidos |

---

## 2. Benchmark Comparativo: LLM Puro vs. RAG vs. Guardrail (Sprint 3)

Todas as execuções utilizaram o **Golden Set oficial v1.0.0** (`tests/benchmark_llm_rag_queries.json`: `GS-01` a `GS-11` factuais multimodais cobrindo PDFs, imagens e áudios + `GS-12` fora de domínio), validado por JSON Schema Draft 2020-12 (`tests/benchmark_result_schema.json`) com o modelo **`openai/gpt-oss-20b`** (Groq). O gabarito (`expected_answer`, `key_facts`, `evidence`) **nunca** é lido pelos scripts de inferência.

| Dimensão | Cenário 1 — Zero-Shot (LLM puro) | Cenário 3 — Naive RAG (Top-3 sem trava) | Cenário 4 — Guardrail RAG (`limiar 0,50`) |
| :--- | :---: | :---: | :---: |
| **Acesso aos 25 documentos reais** | Não | Sim (Qdrant Top-3) | Sim (Qdrant Top-3) |
| **Tokens de entrada (12 queries)** | `1.066` | `8.460` | `8.143` |
| **Tokens de saída (12 queries)** | `5.525` | `854` *(teto 768)* | `4.665` *(teto 2048)* |
| **Latência média total** | `1.288 ms` | `2.518 ms` | `3.213 ms` |
| **Perguntas válidas liberadas (`GS-01`–`11`)** | N/A (alucina sem base) | `11 / 11` | **`11 / 11`** (0 falsos bloqueios) |
| **Fora de domínio (`GS-12`)** | **Falhou** (respondeu fora do domínio) | Chamou o LLM sem contexto útil | **Bloqueada pré-LLM (`0` tokens gastos)** |

### Evidências visuais da Sprint 3

<figure markdown="span">
  ![Scores do Guardrail por consulta no Golden Set](../assets/figuras/grafico1_guardrail_scores.png)
  <figcaption><strong>Figura 1 — Separação de scores do Guardrail (GS-01 a GS-12):</strong> todas as 11 consultas factuais (PDF, OCR e Áudio) ficaram acima do limiar 0,50, enquanto a consulta fora de domínio (GS-12) ficou abaixo e foi barrada antes do LLM.</figcaption>
</figure>

<figure markdown="span">
  ![Comparativo de consumo de tokens entre cenários](../assets/figuras/grafico2_consumo_tokens.png)
  <figcaption><strong>Figura 2 — Consumo de tokens entre os cenários:</strong> o RAG adiciona evidências no prompt (tokens de entrada) para eliminar alucinações, enquanto o Guardrail evita desperdício de geração em consultas fora do escopo (0 tokens na GS-12). <em>Nota: no gráfico original da Sprint 3, o Zero-Shot aparece rotulado como "Cenário 2" no eixo X, correspondendo ao Cenário 1 da tabela acima.</em></figcaption>
</figure>

<figure markdown="span">
  ![Latência média por cenário](../assets/figuras/grafico3_latencia_media.png)
  <figcaption><strong>Figura 3 — Latência média de ponta a ponta (Sprint 3):</strong> no script isolado da Sprint 3, a parcela <code>Ret</code> incluía carga de modelo em CPU a cada execução; na API FastAPI em produção (modelos pré-carregados na imagem Docker), a busca vetorial pura leva ~25–50 ms e a resposta multiagente completa com Cross-Encoder leva ~4–5 s.</figcaption>
</figure>

---

## 3. Evolução do Retrieval: Baseline → Chunking Estrutural → Reranking

Atacamos as lacunas qualitativas das consultas difíceis (`GS-01`, `GS-05`, `GS-06`, `GS-08`, `GS-10`) em duas ondas medidas sobre os **25 documentos multimodais reais**:

### 3.1. Golden Set Oficial (`GS-01` a `GS-12`, v1.0.0)

| Etapa da Arquitetura | Chunks | Hit@1 | Hit@3 | Hit@5 | MRR | `GS-12` (fora de domínio) | Latência (CPU) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1. Chunking Estrutural + Contextual (`#80`, Bi-Encoder)** | `265` | `72,7%` (8/11) | `100,0%` (11/11) | `100,0%` (11/11) | `0,8333` | `0,4297 < 0,50` (Bloqueada) | `24,8 ms` |
| **2. Reranking 2 Etapas (`#84`, `Top-10 → Top-3`, `alpha=0,50`)** | `265` | **`90,9%` (10/11)** | `90,9%` (10/11) | **`100,0%` (11/11)** | **`0,9318`** | **`0,2166 < 0,24` (Bloqueada)** | `~360 ms` |
| **Ganho obtido** | — | **+18,2 pp** | mantido `>= 90%` | **100%** | **+0,0985** | **100% abstenção (0 LLM)** | +335 ms |

### 3.2. Benchmark Formal Sprint 2 (`EVAL_DATASET`, 11 factuais + 1 negativa)

| Etapa da Arquitetura | Hit@1 | Hit@3 | Hit@5 | Keyword Match @ 3 | MRR |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Baseline inicial (chunks fixos 500 chars, 162 chunks)** | `54,5%` | `90,9%` | `100,0%` | — | `0,7197` |
| **Chunking Estrutural + Contextual (`#80`, `v3.0.2`)** | `63,6%` (+9,1 pp) | `90,9%` | `90,9%` | `90,9%` | `0,7424` |
| **Reranking 2 Etapas (`#84`, `alpha = 0,50`, limiar `0,24`)** | **`72,7%` (+18,2 pp total)** | **`90,9%`** | **`90,9%`** | **`90,9%`** | **`0,7879`** |

---

## 4. Spike A/B de Extração: Tabelas em PDF + Tesseract vs. RapidOCR (`M-14`)

Na reta final (`RF-03` e `RF-04`), conduzimos um experimento controlado A/B (`reports/relatorio_spike_ocr_ab_fase3.md`) sobre as **imagens reais de `data/samples/`** + foto sintética sem texto + reindexação completa dos **25 documentos**, além de ativar `pymupdf.find_tables()` em PDFs digitais tabulares:

| Indicador Medido | Motor A — Tesseract (Baseline anterior) | Motor B — RapidOCR ONNX `latin` Híbrido (Produção atual) | Ganho / Impacto |
| :--- | :---: | :---: | :--- |
| **Acentos PT-BR preservados (`ç`, `ã`, `é`, `á`, `ô`)** | `180` | **`207`** | **`+15,0%`** de fidelidade ortográfica |
| **Dias da semana íntegros / corrompidos** | `6` / `2` (`Soxta-foira`) | **`12` / `0`** | **100% dos dias corrompidos eliminados** |
| **Horários `HH:MM` capturados** | `83` | **`89`** | `+7,2%` sinais concretos de agenda |
| **Linhas Markdown em tabelas sem borda (SIGAA/cards)** | `0` | **`63`** | Reconstrução geométrica `(x, y)` em `ocr_layout.py` |
| **Gate anti-foto-sem-texto (HTTP 422)** | PASS | **PASS** | Proteção LGPD/ruído mantida |
| **`EVAL_DATASET` (Bi-Encoder): `Hit@1` / `MRR`** | `54,5%` / `0,6515` | **`72,7%` / `0,8030`** | **`+18,2 pp Hit@1` · `+0,1515 MRR`** |
| **`EVAL_DATASET` (Reranker): `Hit@1` / `Hit@3` / `MRR`** | `63,6%` / `63,6%` / `0,6818` | **`72,7%` / `81,8%` / `0,7955`** | **`+9,1 pp Hit@1` · `+18,2 pp Hit@3`** |
| **Margem Guardrail `GS-12` (Reranker)** | `+0,0456` | **`+0,0526`** | Margem de segurança ainda maior |
| **RAM RSS isolada (repouso / pico)** | — | **`59,6 MB` / `451,5 MB`** | Folga ampla nos **`4.096 MB`** da Azure |

Em PDFs digitais, `pagina.find_tables()` com extração por `clip=Rect(cell)` foi validado nos 8 PDFs reais de `data/samples/` com **zero palavras perdidas** e **zero regressão** em documentos sem tabelas.

---

## 5. Estudos de Ablação & Decisões Guiadas por Dados

Três decisões arquiteturais chave foram tomadas exclusivamente por evidência empírica:

1. **Por que fusão `alpha = 0,50` em vez de Cross-Encoder puro (`M-08`)?**
   Testamos `alpha ∈ {0.0, 0.5, 0.6, 0.7, 0.8, 1.0}` em `alpha * sigmoid(logit_ce) + (1 - alpha) * score_cosine`. Com Cross-Encoder puro (`alpha = 1,0`), o `Hit@3` no `EVAL_DATASET` caiu de `90,9% → 72,7%` em transcrições ruidosas do Whisper e a margem do guardrail ficou **negativa** (`GS-01 = 0,0188 < GS-12 = 0,0323`). A fusão `50/50` restabeleceu margem positiva limpa (`+0,0501`) com limiar **`0,24`** (`0,2166 < 0,24 < 0,2667`) e levou o Golden Set a **`MRR = 0,9318`**.
2. **Por que pausamos o Fine-Tuning de Embeddings (`M-04`)?**
   O experimento com *Triplet Loss* sobre os 162 chunks antigos de 500 caracteres degradou o retrieval por *overfitting* sobre fragmentos descontextualizados. Engenharia de dados (Chunking Estrutural + Contextual Retrieval + Reranking + RapidOCR) entregou ganhos muito superiores sem risco de sobreajuste.
3. **Por que OCR local (RapidOCR ONNX) em vez de VLM em nuvem (`M-12`)?**
   VLMs em nuvem consumiriam ~500–1.500 *vision tokens* por imagem (agravando `HTTP 429` de TPM no free tier da Groq) e exigiriam enviar imagens brutas (possivelmente com nome/matrícula) para fora do contêiner — violando o princípio de **sanitização LGPD local** (`sanitizer.py` antes de qualquer chamada externa).

---

## 6. Validação Ao Vivo em Produção, Qualidade & Observabilidade

### Evidência real em produção (`https://vezo-iota.vercel.app/` · revisão `c2abef4`)

| Verificação Executada | Resultado | Detalhe Auditado |
| :--- | :---: | :--- |
| **`GET /api/health` (Vercel → Azure Brazil South)** | **PASS** | `status=ok`, `git_sha=c2abef4`, `db_ok=true`, **`db_persistent=true`**, `qdrant_ok=true`, `llm_configured=true`, **`VEZO_ENABLE_RERANKER=true`** |
| **`scripts/smoke_e2e.py --api-only`** | **`10 / 10 PASS`** | Health, `POST /sessions` (`HttpOnly`), `GET /sessions/me`, `POST /schedule`, trava de sono `409`, `POST /schedule/optimize` (`requires_confirmation=True`), `reject`, `GET /schedule/export.ics` (RFC 5545), `DELETE /sessions/me` (LGPD) e pós-revogação `401` |
| **Rotas PWA em Produção** | **PASS** | `/`, `/onboarding`, `/conectar` e `/ajustes` retornando `200 OK` com títulos padronizados (`Vezo`) e Dark Mode sem FOUC |
| **Recorrência, Sono & Pareamento Zero-PII** | **PASS** | `POST /schedule/rules` (`201`), bloqueio de regra invadindo sono (`409`) e `POST /sessions/pairing-code` (`201`) |
| **Chat Guardrail `GS-12` + RAG Demo + Espelho Privado** | **PASS** | `GS-12` → `abstained=true` (`0` alucinação); Econometria (`demo`) → `completed` com citações; Espelho da agenda (`QA-06.7` com acentos) → `200 OK`, `completed`, citando `[C2: minha_agenda_vezo.txt]` |

### Qualidade de Engenharia & MLOps

| Pilar de Verificação | O que está ativo no repositório |
| :--- | :--- |
| **Suíte Automatizada (`pytest`)** | **237 testes** distribuídos em **17 suítes** cobrindo API, sessões, recorrência semanal, pareamento multiplataforma, Azure Blob Sync, hardening LGPD/uploads, travas de sono/fixos, otimização/rebalanceamento, `.ics`, RAG privado, espelho da agenda, chunking estrutural, reranker, multiagentes, Golden Set e MLOps. |
| **CI Modular (GitHub Actions)** | `.github/workflows/ci.yml` executa 5 matrizes independentes + gate consolidado `ci-verde` (**24 checks**): **Backend** (`ruff`, `mypy`, `pytest`), **MLOps/RAG**, **Infra/LGPD** (bloqueio de mídias/pesos/`>10 MB`/segredos), **Frontend** (`eslint`, `tsc`, `next build`) e **Runtime** (contrato Python 3.11 + smoke multiagentes simulado). |
| **Observabilidade MLOps (`MLflow`)** | `src/mlops/tracker.py` registra métricas de ingestão, avaliação e execuções multiagentes (latência real, `rate_limit_wait_ms`, tokens, abstenções, correções) sem expor segredos ou texto privado. |

!!! tip "Quer reproduzir todos os testes e benchmarks localmente?"
    Confira os comandos exatos em [Como Rodar & Arquitetura de Produção](operacao-deploy.md) e os relatórios originais em `reports/` no repositório.
