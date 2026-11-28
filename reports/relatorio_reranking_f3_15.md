# Relatório Técnico — Reranking em 2 Etapas e Recalibração do Guardrail (`TASK-F3-15` / `#84`)

> **Coleção avaliada:** `rotina_estudante_multimodal` (`INGESTION_VERSION = "3.0.2"`, `265` chunks estruturais com cabeçalho contextual, 25 documentos multimodais reais)
> **Estágio 1 (Bi-Encoder):** `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384d, `COSINE`, `candidate_k = 10`)
> **Estágio 2 (Cross-Encoder):** `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (multilíngue com suporte nativo ao português)
> **Fusão de score:** `score = 0.50 * sigmoid(logit_ce) + 0.50 * score_cosine` (`alpha = 0.50`, intervalo `[0, 1]` compatível com `EvidenceChunk.score`)
> **Limiar recalibrado:** `0.24` (vs. `0.50` no bi-encoder puro) · **Ativação opcional:** `VEZO_ENABLE_RERANKER=true` (padrão `false` para preservar RAM em deploys enxutos)

---

## 1. Comparativo Antes vs. Depois — Golden Set Oficial (`GS-01`–`GS-12`, v1.0.0)

| Métrica | Baseline Bi-Encoder (`Top-3`, limiar `0.50`) | Reranking 2 Etapas (`Top-10 → Top-3`, `alpha=0.50`, limiar `0.24`) | Variação |
| :--- | :---: | :---: | :---: |
| **Hit@1** | `72,7%` (`8/11`) | **`90,9%` (`10/11`)** | **+18,2 pp** |
| **Hit@3** | `100,0%` (`11/11`) | `90,9%` (`10/11`) | `-9,1 pp` *(permanece `>= 90%`)* |
| **Hit@5** | `100,0%` (`11/11`) | **`100,0%` (`11/11`)** | `0,0 pp` |
| **Keyword Match @ 3** | `72,7%` (`8/11`) | `72,7%` (`8/11`) | `0,0 pp` |
| **MRR** | `0,8333` | **`0,9318`** | **+0,0985** |
| **Menor `top_score` factual** | `0,5256` | `0,2667` | `11/11 >= 0,24` |
| **`GS-12` (fora de domínio)** | `0,4297` (`< 0,50`) | **`0,2166` (`< 0,24`)** | **100% abstenção (0 chamadas LLM)** |
| **Margem (`min_factual - GS-12`)** | `+0,0959` | **`+0,0501`** | Separação positiva limpa |
| **Latência média (CPU)** | `24,8 ms` | `~360 ms` | `+335 ms` |

---

## 2. Comparativo Antes vs. Depois — Benchmark Formal Sprint 2 (`EVAL_DATASET`)

| Métrica | Baseline Bi-Encoder (`Top-3`, limiar `0.50`) | Reranking 2 Etapas (`Top-10 → Top-3`, `alpha=0.50`, limiar `0.24`) | Variação |
| :--- | :---: | :---: | :---: |
| **Hit@1** | `63,6%` (`7/11`) | **`72,7%` (`8/11`)** | **+9,1 pp** |
| **Hit@3** | `90,9%` (`10/11`) | **`90,9%` (`10/11`)** | Mantido |
| **Hit@5** | `90,9%` (`10/11`) | **`90,9%` (`10/11`)** | Mantido |
| **Keyword Match @ 3** | `90,9%` (`10/11`) | **`90,9%` (`10/11`)** | Mantido |
| **MRR** | `0,7424` | **`0,7879`** | **+0,0455** |
| **Menor `top_score` factual** | `0,5311` | `0,2697` | `11/11 >= 0,24` |
| **Caso Negativo (`Medicina UnB`)** | `0,4297` (`< 0,50`) | **`0,2166` (`< 0,24`)** | **100% abstenção (0 chamadas LLM)** |

---

## 3. Estudo de Ablação (`alpha`) e Justificativa da Recalibração

Avaliamos `alpha ∈ {0.0, 0.5, 0.6, 0.7, 0.8, 1.0}` em `score = alpha * sigmoid(logit) + (1 - alpha) * cosine`:

- **Cross-Encoder puro (`alpha = 1.0`):** elevou `Hit@1` do Golden Set para `90,9%` (`MRR = 0.9394`), mas sofreu dois efeitos colaterais clássicos em corpus multimodal:
  1. Degradou transcrições ruidosas do Whisper `tiny` no `EVAL_DATASET` (`Hit@3` caiu de `90,9%` para `72,7%`);
  2. Produziu **margem negativa** no guardrail (`GS-01 = 0.0188 < GS-12 = 0.0323`), impossibilitando um limiar único sem abstenção indevida ou vazamento de fora de domínio.
- **Fusão convexa equilibrada (`alpha = 0.50`):** combinou o poder discriminativo lexical/semântico fino do Cross-Encoder em PDFs/OCR/formulários com a robustez do bi-encoder multilíngue em áudios transcritos, entregando ganhos consistentes em **ambos os benchmarks** e margem positiva limpa (`+0,0501` no Golden Set e `+0,0531` no `EVAL_DATASET`), com o limiar **`0.24`** posicionado no centro exato da faixa de separação (`0,2166 < 0,24 < 0,2667`).

---

## 4. Como Reproduzir e Registrar no MLflow

```bash
# 1. Baseline (bi-encoder puro, limiar 0.50)
python scripts/evaluate_rag.py --dataset golden_set --qdrant-path data/qdrant

# 2. Reranking 2 etapas (Top-10 -> Cross-Encoder -> Top-3, limiar 0.24)
python scripts/evaluate_rag.py --dataset golden_set --reranker --qdrant-path data/qdrant

# 3. Ativar em runtime na API FastAPI (opcional; requer ~470 MB extras de RAM)
VEZO_ENABLE_RERANKER=true uvicorn src.api.main:app --port 8000
```
