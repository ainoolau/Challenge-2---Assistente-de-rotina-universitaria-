# Relatório Técnico — Fase 3 (`RF-03`): Tabelas em PDFs (`find_tables`) e Spike A/B OCR (`RapidOCR latin` vs. Tesseract)

> **Data:** `07/12/2026` · **Branch:** `feat/ocr-tables-spike`
> **Escopo:**
> 1. **Parte A (entrega direta em produção, 0 MB extra):** ativação de `pymupdf.find_tables()` em `src/data_pipeline/extractors.py::extrair_paginas_pdf()` com renderização Markdown, preservação de espaçamento/acentuação via `get_text("text", clip=cell)` e deduplicação linha a linha.
> 2. **Parte B (spike A/B isolado):** comparativo reproduzível (`scripts/benchmark_ocr_ab.py`) nas **8 imagens reais de `data/samples/`** + foto sintética sem texto + avaliação de impacto em retrieval nos **25 documentos** em Qdrant `:memory:`.
> **Decisão Go/No-Go para a Fase 4 (`RF-04`):** **GO (Aprovado com folga)** para migração de `extrair_texto_imagem()` e fallback OCR de PDF escaneado para **RapidOCR (`onnxruntime`, `Rec.lang_type=LangRec.LATIN`, `PP-OCRv5 mobile`) + reconstrução geométrica `(x, y)`**.

---

## 1. Parte A — Extração Tabular em PDFs Digitais (`pymupdf.find_tables()`)

Ativada diretamente em `src/data_pipeline/extractors.py` (`_renderizar_tabela_pdf_markdown()` + `_extrair_texto_pagina_pdf_digital()`):

- **Preservação de espaços e acentos:** evita a concatenação de palavras de `table.extract()` (ex.: `AmostragemAplicada`) usando `pagina.get_text("text", clip=pymupdf.Rect(cell))` por célula e podando colunas inteiramente vazias (útil em cronogramas tipo Gantt).
- **Zero duplicação e ordem vertical preservada:** filtra linhas fora das tabelas no nível de linha (`pagina.get_text("dict")`, descarte apenas quando sobreposição com `table.bbox >= 50%`) e ordena todos os blocos por `(y0, x0)`.
- **Zero regressão em PDFs sem tabela:** páginas sem tabelas válidas (`>= 2` linhas, `>= 2` colunas úteis, `>= 3` células preenchidas) retornam `pagina.get_text("text").strip()` inalterado.

### Validação nos 8 PDFs Reais de `data/samples/`

| Documento PDF | Tabelas Detectadas | Chars Antes | Chars Depois | Razão | Palavras Perdidas |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `calendario_academico_01.pdf` | `0` | `2082` | `2082` | `1,00x` | `0` |
| `calendario_academico_02.pdf` | `6` | `9177` | `9921` | `1,08x` | `0` |
| `edital_residencia_01.pdf` | `0` | `10521` | `10521` | `1,00x` | `0` |
| `edital_residencia_02.pdf` | `1` *(Gantt p. 9)* | `17939` | `18358` | `1,02x` | `0` |
| `edital_residencia_03.pdf` | `0` | `969` | `969` | `1,00x` | `0` |
| `grade_aluno_01.pdf` | `1` *(7×5)* | `1637` | `1756` | `1,07x` | `0` |
| `grade_aluno_04.pdf` | `0` | `1053` | `1053` | `1,00x` | `0` |
| `grade_aluno_07.pdf` | `2` *(4×5 + 8×8)* | `1662` | `1934` | `1,16x` | `0` |

Testes unitários adicionados em `tests/test_fix_lgpd_uploads_persistence.py` (com `pytest.importorskip("pymupdf")` mantendo o CI leve verde).

---

## 2. Parte B — Spike A/B: Tesseract Atual vs. RapidOCR (`latin` + Layout `(x, y)`)

**Configuração do candidato (`Motor B`):**
- Pacote: `rapidocr` (`3.10.0`) sobre `onnxruntime` (CPU, 100% local/LGPD, `0` tokens de visão/LLM).
- Modelos: `PP-OCRv6_det_small.onnx` (detecção) + `ch_ppocr_mobile_v2.0_cls_mobile.onnx` (orientação) + **`latin_PP-OCRv5_rec_mobile.onnx`** (`7,54 MB`, reconhecimento latino com acentuação PT-BR).
- Reconstrução geométrica `(x, y)`: classifica automaticamente **cards paralelos lado a lado** (`grade_aluno_02.jpeg`), **tabelas com ou sem bordas pretas** (`calendario_academico_03.png`, `grade_aluno_03/05/06/08`) e **texto corrido** (`comunicado_monitoria_05.jpg`, `edital_pibic_04.jpg`), mantendo gate determinístico anti-foto-sem-texto.

### 2.1. Comparativo Consolidado (8 Imagens Reais + Foto Sintética Sem Texto)

| Critério de Decisão (Go/No-Go) | Motor A — Tesseract Atual | Motor B — RapidOCR `latin` + `(x, y)` | Variação / Veredito |
| :--- | :---: | :---: | :--- |
| **Imagens processadas OK** | `8 / 8` | **`8 / 8`** | Empate (`100%`) |
| **Gate anti-foto-sem-texto** | `PASS` | **`PASS`** | Rejeição imediata (`0` caixas) |
| **Acentos PT-BR preservados** | `180` | **`207`** | **+15,0%** (`+27` acentos) |
| **Dias da semana lidos** | `6` | **`12`** | **+100%** (lê headers coloridos) |
| **Dias corrompidos (`Soxta-foira` etc.)** | `2` | **`0`** | **Eliminado** |
| **Horários `HH:MM` extraídos** | `83` | **`89`** | **+7,2%** |
| **Linhas de tabela Markdown (sem bordas pretas)** | `0` | **`63`** | **Salto estrutural decisivo** |
| **Latência CPU (média / p95)** | `779,5 ms` / `1101,1 ms` | `1705,0 ms` / `2731,8 ms` | Aceitável para upload (`< 3s` em `3300×1276`) |
| **Cold start do motor** | `3756 ms` *(inclui import do módulo)* | **`998 ms`** | `< 1s` |
| **RAM RSS (pós-carga / pós-lote / pico)** | `297,9` / `305,0` / `331,0 MB` *(com import Torch/Whisper)* | **`59,6` / `123,7` / `451,5 MB`** | **Cabe com folga nos `4096 MB` do Azure Container Apps** |

### 2.2. Destaques Qualitativos por Imagem

- **`calendario_academico_03.png` (tabela semanal colorida sem bordas pretas):** Tesseract falhou no detector de bordas e despejou os horários soltos sem os dias da semana; RapidOCR reconstruiu a grade inteira 6×9 em Markdown (`Horário | Segunda-feira | Terça-feira | Quarta-feira | Quinta-feira | Sexta-feira`) com `conf = 0,9974` e ordem top-to-bottom intacta dentro das células multi-linha.
- **`grade_aluno_02.jpeg` (3 cartões coloridos lado a lado):** Tesseract leu `Soxta-foira` com baixa confiança; RapidOCR isolou `[Card 1]`, `[Card 2]` e `[Card 3]` com `Sexta-feira` intacto (`conf = 0,9881`), mantendo cada disciplina colada ao seu horário e datas de início/encerramento.
- **`grade_aluno_05.jpeg` e `grade_aluno_08.jpeg` (grades SIGAA sem bordas grossas):** Tesseract corrompeu códigos (`Eco00s0o`, `FEFOSOS`) e separou códigos das disciplinas/horários; RapidOCR reconstruiu tabelas Markdown 5 colunas alinhadas (`| MUS0139 | CANTO CORAL 1 ... | 02 | MATRICULADO(A) | 35M34 |`, `FEF0505`, `EC00050`, `EC00054`) preservando o vínculo código → disciplina → horário.

---

## 3. Impacto em Retrieval (25 Documentos Reais, Qdrant `:memory:`)

Reindexação controlada comparando os 25 documentos com **apenas o motor de OCR alterado** (mesmos PDFs com `find_tables()`, mesmos áudios Whisper `tiny`, mesmo `INGESTION_VERSION = "3.0.2"`):

| Benchmark / Modo | Motor A — Tesseract | Motor B — RapidOCR `latin` | Variação |
| :--- | :---: | :---: | :--- |
| **Golden Set (`GS-01`–`GS-12`) — Bi-Encoder** | `Hit@1: 72,7%` · `Hit@3: 90,9%` · `MRR: 0,8030` | `Hit@1: 72,7%` · `Hit@3: 90,9%` · `MRR: 0,8030` | Mantido (`GS-12` bloqueada; margem `+0,0974` vs `+0,0862`) |
| **Golden Set (`GS-01`–`GS-12`) — Reranker (`α=0,50`)** | `Hit@1: 81,8%` · `Hit@3: 90,9%` · `MRR: 0,8636` | `Hit@1: 81,8%` · `Hit@3: 90,9%` · `MRR: 0,8636` | Mantido (`GS-12` bloqueada; margem `+0,0526` vs `+0,0456`) |
| **Sprint 2 (`EVAL_DATASET`) — Bi-Encoder** | `Hit@1: 54,5%` · `Hit@3: 81,8%` · `MRR: 0,6515` | **`Hit@1: 72,7%` · `Hit@3: 90,9%` · `MRR: 0,8030`** | **+18,2 pp Hit@1 · +9,1 pp Hit@3 · +0,1515 MRR** |
| **Sprint 2 (`EVAL_DATASET`) — Reranker (`α=0,50`)** | `Hit@1: 63,6%` · `Hit@3: 63,6%` · `MRR: 0,6818` | **`Hit@1: 72,7%` · `Hit@3: 81,8%` · `MRR: 0,7955`** | **+9,1 pp Hit@1 · +18,2 pp Hit@3 · +0,1137 MRR** |

---

## 4. Veredito Go/No-Go e Observações para a Fase 4 (`RF-04`)

**Veredito:** **GO** — o `RapidOCR` (`onnxruntime` + `latin_PP-OCRv5_rec_mobile.onnx`) + reconstrução geométrica `(x, y)` superou o Tesseract em **todos** os critérios qualitativos (acentuação PT-BR, banners coloridos, tabelas sem borda, cards lado a lado e retrieval OCR) mantendo `100%` do gate anti-ruído e consumo de RAM seguro (`~60 MB` em repouso / `~452 MB` pico transitório frente aos `4096 MB` do container).

### Cuidados Operacionais Registrados para a Fase 4 (`feat/ocr-migration`)
1. **Permissões no `Dockerfile` (`USER vezo`):** por padrão, o `rapidocr` baixa os arquivos `.onnx` em `site-packages/rapidocr/models/` (somente leitura para o usuário não-root `vezo`). Na Fase 4, pré-baixar o modelo `latin` no build **antes** de `USER vezo` (ou apontar `model_dir` para `/app/.cache/rapidocr` com `chown vezo:vezo`), **nunca** versionando `.onnx` no Git.
2. **Remoção de remendos do Tesseract:** com a migração, podem ser removidos `_PRESERVED_LOW_CONF_OCR_TOKEN_RE`, `_ocr_com_metricas()`, `_extrair_tabelas_grade_imagem()` (borda preta frágil) e a dependência de sistema `tesseract-ocr` / `tesseract-ocr-por` no `Dockerfile` (reduzindo complexidade de ambiente Windows/Linux).
3. **Compatibilidade com `document_import.py`:** manter compatibilidade total com `has_concrete_schedule_signals()` e `_try_extract_structured_grid_operations()` (adaptando/expandindo suporte para tabelas Markdown `| ... |` caso necessário).
4. **Reprodução local:**
   ```bash
   HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python scripts/benchmark_ocr_ab.py --output-json reports/spike_ocr_ab_results.json
   ```
