# Painel de Evidências & Benchmarks

Esta página reúne **todas as evidências quantitativas produzidas ao longo do Challenge 2** — permitindo que mentores e avaliadores inspecionem em um único lugar os números, os gráficos e os aprendizados de cada experimento.

---

## 1. Como ler as métricas (em 30 segundos)

Para que toda a equipe e qualquer leitor consigam interpretar os gráficos sem mistério:

| Métrica | O que mede na prática | Quanto maior, melhor? |
| :--- | :--- | :---: |
| **Hit@1 / Hit@3 / Hit@5** | Em quantos % das perguntas o documento certo apareceu na **1ª posição**, no **Top-3** ou no **Top-5** da busca. | Sim (meta: `>= 90%`) |
| **MRR (*Mean Reciprocal Rank*)** | Mede o quão **no topo** o documento certo aparece (`1,0` = sempre em 1º lugar; `0,5` = em 2º lugar). | Sim (quanto mais perto de `1,0`, melhor) |
| **Score de Cosseno** | Proximidade semântica entre pergunta e trecho (`0` = sem relação, `1` = idêntico). | Alto em perguntas válidas; **baixo** fora de domínio |
| **Abstenção Fora de Domínio (`GS-12`)** | Se o sistema recusa responder a pergunta-armadilha (*"Nota de corte de Medicina na UnB"*) **antes** de chamar o LLM. | `100%` com **`0` tokens** |

---

## 2. Benchmark Comparativo: LLM Puro vs. RAG vs. Guardrail (Sprint 3)

Todas as execuções seguiram o **Golden Set oficial v1.0.0** (`tests/benchmark_llm_rag_queries.json`: `GS-01` a `GS-11` factuais multimodais + `GS-12` fora de domínio), validado por JSON Schema (`tests/benchmark_result_schema.json`) com o modelo **`openai/gpt-oss-20b`** (Groq). O gabarito (`expected_answer`, `key_facts`) **nunca** é lido pelos scripts de inferência.

| Dimensão | Cenário 1 — Zero-Shot (LLM puro) | Cenário 3 — Naive RAG (Top-3 sem trava) | Cenário 4 — Guardrail RAG (`limiar 0,50`) |
| :--- | :---: | :---: | :---: |
| **Acesso aos 25 documentos reais** | Não | Sim (Qdrant Top-3) | Sim (Qdrant Top-3) |
| **Tokens de entrada (12 queries)** | `1.066` | `8.460` | `8.143` |
| **Tokens de saída (12 queries)** | `5.525` | `854` *(teto 768)* | `4.665` *(teto 2048)* |
| **Latência média total** | `1.288 ms` | `2.518 ms` | `3.213 ms` |
| **Perguntas válidas liberadas (`GS-01`..`11`)** | N/A (alucina sem base) | `11 / 11` | **`11 / 11`** (0 falsos bloqueios) |
| **Fora de domínio (`GS-12`)** | **Falhou** (respondeu fora do domínio) | Chamou o LLM mesmo sem contexto útil | **Bloqueada pré-LLM (`0` tokens gastos)** |

### Evidências visuais dos experimentos

<figure markdown="span">
  ![Scores do Guardrail por consulta no Golden Set](../assets/figuras/grafico1_guardrail_scores.png)
  <figcaption><strong>Figura 1 — Separação de scores do Guardrail (GS-01 a GS-12):</strong> todas as 11 consultas factuais (PDF, OCR e Áudio) ficaram acima do limiar 0,50, enquanto a consulta fora de domínio (GS-12) ficou abaixo e foi barrada antes do LLM.</figcaption>
</figure>

<figure markdown="span">
  ![Comparativo de consumo de tokens entre cenários](../assets/figuras/grafico2_consumo_tokens.png)
  <figcaption><strong>Figura 2 — Consumo de tokens entre os cenários:</strong> o RAG adiciona contexto no prompt (tokens de entrada) para eliminar alucinações, enquanto o Guardrail evita desperdício de geração em consultas fora do escopo (0 tokens na GS-12). <em>Nota: no gráfico original da Sprint 3, o Zero-Shot aparece rotulado como "Cenário 2" no eixo X, correspondendo ao Cenário 1 da tabela acima.</em></figcaption>
</figure>

<figure markdown="span">
  ![Latência média por cenário](../assets/figuras/grafico3_latencia_media.png)
  <figcaption><strong>Figura 3 — Latência média de ponta a ponta (Sprint 3):</strong> no script original da Sprint 3, a parcela <code>Ret</code> incluía overhead de carregamento/encoding em CPU a cada execução; já em serviço contínuo (API FastAPI com modelo em memória, medido em <code>evaluate_rag.py</code>), a busca vetorial pura leva apenas ~25–50 ms e o chat multiagente otimizado responde em ~4,5 s (PR #110).</figcaption>
</figure>

---

## 3. Evolução do Retrieval: Baseline → Chunking Estrutural → Reranking

Depois da Sprint 3, atacamos as lacunas encontradas nas consultas difíceis (`GS-01`, `GS-05`, `GS-06`, `GS-08`, `GS-10`) em duas ondas medidas sobre os **25 documentos multimodais reais**:

### 3.1. Golden Set Oficial (`GS-01` a `GS-12`, v1.0.0)

| Etapa da Arquitetura | Chunks | Hit@1 | Hit@3 | Hit@5 | MRR | `GS-12` (fora de domínio) | Latência (CPU) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1. Chunking Estrutural + Contextual (`#80`, Bi-Encoder)** | `265` | `72,7%` (8/11) | `100,0%` (11/11) | `100,0%` (11/11) | `0,8333` | `0,4297 < 0,50` (Bloqueada) | `24,8 ms` |
| **2. Reranking 2 Etapas (`#84`, `Top-10 → Top-3`, `alpha=0,50`)** | `265` | **`90,9%` (10/11)** | `90,9%` (10/11) | **`100,0%` (11/11)** | **`0,9318`** | **`0,2166 < 0,24` (Bloqueada)** | `~360 ms` |
| **Ganho obtido** | — | **+18,2 pp** | mantido `>=90%` | **100%** | **+0,0985** | **100% abstenção (0 LLM)** | +335 ms |

### 3.2. Benchmark Formal Sprint 2 (`EVAL_DATASET`, 11 factuais + 1 negativa)

| Etapa da Arquitetura | Hit@1 | Hit@3 | Hit@5 | Keyword Match @ 3 | MRR |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Baseline inicial (chunks fixos 500 chars, 162 chunks)** | `54,5%` | `90,9%` | `100,0%` | — | `0,7197` |
| **Chunking Estrutural + Contextual (`#80`, `v3.0.2`)** | `63,6%` (+9,1 pp) | `90,9%` | `90,9%` | `90,9%` | `0,7424` |
| **Reranking 2 Etapas (`#84`, `alpha = 0,50`, limiar `0,24`)** | **`72,7%` (+18,2 pp total)** | **`90,9%`** | **`90,9%`** | **`90,9%`** | **`0,7879`** |

---

## 4. Estudo de Ablação e Decisões Científicas

Dois momentos mostram que nossas decisões foram guiadas por **evidência empírica**, não por achismo:

### Por que a fusão `alpha = 0,50` venceu o Cross-Encoder puro (`M-08`)?

Testamos `alpha ∈ {0.0, 0.5, 0.6, 0.7, 0.8, 1.0}` combinando `alpha * sigmoid(logit_ce) + (1 - alpha) * score_cosine`:

- Com **Cross-Encoder puro (`alpha = 1,0`)**, o `Hit@3` no `EVAL_DATASET` **caiu de 90,9% para 72,7%** por causa de transcrições ruidosas do Whisper `tiny`, e a margem do guardrail ficou **negativa** (`GS-01 = 0,0188 < GS-12 = 0,0323`).
- Com **fusão equilibrada (`alpha = 0,50`)**, unimos a precisão lexical do Cross-Encoder com a resiliência semântica do Bi-Encoder em áudios, restaurando **margem positiva limpa (`+0,0501`)** com o limiar **`0,24`** exatamente no meio da faixa (`0,2166 < 0,24 < 0,2667`).

### Por que pausamos o Fine-Tuning de Embeddings (`M-04`)?

Testamos *fine-tuning* com *Triplet Loss* sobre os 162 chunks antigos de 500 caracteres e o resultado **piorou** em relação ao modelo pré-treinado. O diagnóstico foi claro: treinar sobre fragmentos descontextualizados apenas ensinava ruído (overfitting). Investir em **engenharia de dados (Chunking Estrutural + Contextual Retrieval + Reranking)** nos levou a **`MRR = 0,9318`** sem nenhum risco de overfitting.

---

## 5. Qualidade de Engenharia, Testes & Observabilidade (MLflow)

| Pilar de Verificação | O que está ativo no repositório |
| :--- | :--- |
| **Observabilidade MLOps** | `src/mlops/tracker.py` envia métricas de ingestão, avaliação e execuções multiagentes (latência real, `rate_limit_wait_ms`, tokens, abstenções, correções) para o **MLflow** (`http://localhost:5000`), sem registrar texto privado ou chaves. |
| **Suíte Automatizada** | **178 testes `pytest`** cobrindo API, sessões, CRUD, travas de sono/fixos, otimização/rebalanceamento, exportação `.ics`, RAG privado, espelho de agenda, chunking estrutural, reranker, multiagentes, contratos do Golden Set e MLOps. |
| **CI Modular (GitHub Actions)** | `.github/workflows/ci.yml` executa matrizes independentes de **Backend** (`ruff`, `mypy`, `pytest`), **MLOps/RAG**, **Infra/LGPD** (bloqueio de mídias/pesos/`>10 MB`) e **Frontend** (`eslint`, `tsc`, `next build`). |
| **Smoke Test E2E** | `scripts/smoke_e2e.py` valida ao vivo saúde da stack, cookie `HttpOnly`, CRUD, trava `409` de sono, proposta com `requires_confirmation=True` e exportação `.ics`. |

!!! tip "Quer reproduzir todos os benchmarks na sua máquina?"
    Veja os comandos exatos em [Como Rodar & Arquitetura de Deploy](operacao-deploy.md) ou nos relatórios originais em `reports/` no repositório.
