# Guia de Estudos — Pipeline Multimodal, OCR & RAG Inteligente

> **Objetivo desta página:** explicar de forma clara, intuitiva e tecnicamente fiel como um PDF tabular, uma foto de grade horária ou um áudio gravado no celular entra no Vezo e se transforma em uma resposta fundamentada com citação verificada.

---

## 1. O que é RAG (e por que ele existe)?

Imagine fazer uma prova **sem consulta** versus fazer uma prova **com consulta aos seus cadernos oficiais**:

- **LLM Puro (Zero-Shot)** é a prova sem consulta: o modelo só conhece o que viu durante o treinamento meses atrás. Se você perguntar *"Quando é minha aula de Econometria?"*, ele não tem acesso aos seus documentos — e pode inventar uma data convincente (**alucinação**).
- **RAG (*Retrieval-Augmented Generation*)** é a prova com consulta: antes de o LLM escrever uma única palavra, o Vezo **pesquisa na base vetorial** os trechos mais relevantes e entrega esses trechos junto com a pergunta, exigindo que a resposta use **exclusivamente** aquelas evidências.

```mermaid
flowchart LR
    subgraph Ingest["Etapa A — Ingestão (preparar a biblioteca)"]
        Files["PDF / Imagem / Áudio / DOCX / TXT"] --> Ext["Extração Multimodal<br/>PyMuPDF find_tables · RapidOCR Híbrido · Whisper"]
        Ext --> GateQ["Gates de Qualidade & Limites<br/>Anti-silêncio · Anti-foto-sem-texto · 4 MB"]
        GateQ --> San["Sanitizador LGPD Local<br/>Mascara CPF, e-mail, tel, matrícula"]
        San --> Chk["Chunking Estrutural v3.0.2<br/>+ Cabeçalho Contextual (<=128 tokens)"]
        Chk --> Emb1["Embeddings 384d<br/>MiniLM Multilíngue"]
        Emb1 --> Q[("Qdrant<br/>Base Demo + Privada")]
    end

    subgraph Query["Etapa B — Consulta (responder uma pergunta)"]
        Perg["Pergunta do estudante"] --> Emb2["Vetor da pergunta (384d)"]
        Emb2 --> Search["Busca Cosseno no Qdrant (Top-10)"]
        Q --> Search
        Search --> Rerank["Reranking 2 Etapas<br/>Cross-Encoder 50/50 (Top-3)"]
        Rerank --> Gate{"Guardrail Pré-LLM<br/>score >= limiar?"}
        Gate -->|Não| Abst["Abstenção Segura<br/>(0 chamadas ao LLM)"]
        Gate -->|Sim| LLM["Multiagentes + LLM<br/>Resposta com citações [C1]"]
    end
```

---

## 2. Etapa 1 — Extração Multimodal Híbrida & Privacidade (LGPD)

:material-file-code-outline: **Onde está no código:** [`src/data_pipeline/extractors.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/data_pipeline/extractors.py), [`src/data_pipeline/ocr_layout.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/data_pipeline/ocr_layout.py), [`src/data_pipeline/limits.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/data_pipeline/limits.py) e [`src/data_pipeline/sanitizer.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/data_pipeline/sanitizer.py)

Para que o banco vetorial entenda todos os formatos reais da vida universitária, tudo é convertido **localmente no servidor** para texto estruturado (incluindo tabelas Markdown `| col1 | col2 |`):

| Formato | Motor no Vezo | Como funciona por dentro |
| :--- | :--- | :--- |
| **PDF digital (com tabelas)** | `PyMuPDF` (`pagina.find_tables()`) | Detecta tabelas nativas, extrai cada célula com `get_text("text", clip=Rect(cell))` (preservando espaços), converte em tabela Markdown e mantém o texto fora das tabelas sem duplicar conteúdo. |
| **PDF escaneado** | `PyMuPDF` (2x) + `RapidOCR ONNX` | Se a página não tem texto selecionável, renderiza em alta resolução (2x) e aplica o mesmo motor RapidOCR em português. |
| **Imagens (grades/prints)** | `RapidOCR` (`onnxruntime`, `latin_PP-OCRv5_rec_mobile`) | **Arquitetura Híbrida:** (1) para grades compactas com bordas pretas (ex.: escala de residência), recorta células e empacota em uma **folha de contato em lote** (`1` única inferência RapidOCR); (2) para grades sem bordas, SIGAA, banners coloridos e cards lado a lado, aplica **reconstrução geométrica `(x, y)`** (`ocr_layout.py`). |
| **Áudios (`.ogg`, `.mp3`, `.wav`, `.webm`, `.m4a`)** | `OpenAI Whisper` (`tiny`, `pt`) | Transcreve áudios enviados ou gravados direto do microfone no PWA, com **gate anti-silêncio/alucinação** (bloqueando arquivos sem fala inteligível com `HTTP 422`). |
| **Word / Texto** | `python-docx` / UTF-8 | Extrai parágrafos e linhas de tabelas sem perder colunas. |

### Por que o Vezo usa OCR local em vez de enviar imagens para um VLM em nuvem?

1. **Privacidade LGPD local:** todo o texto é extraído dentro do contêiner do Vezo e passa pelo **Sanitizador PII (`sanitizer.py`)** — mascarando CPF, e-mail, telefone e matrícula — *antes* de qualquer envio para o LLM ou indexação vetorial. Um VLM externo receberia a imagem bruta contendo possíveis dados pessoais.
2. **Zero custo de *vision tokens* e sem dependência de binário no SO:** o RapidOCR roda sobre `onnxruntime` (3 modelos pré-embutidos no `Dockerfile` em `/app/.cache/rapidocr`, consumindo ~60 MB RSS em repouso), sem exigir Tesseract instalado no sistema operacional e sem estourar o limite de TPM (`HTTP 429`) da Groq.

!!! info "Gates de qualidade e limites alinhados à produção (`limits.py`)"
    Para proteger latência e o teto de payload da Vercel Hobby (`4,5 MB`), o Vezo valida cada upload antes de processar: **TXT até 1 MB**, **DOCX até 3 MB**, **PDF/imagem/áudio até 4 MB** (PDF até 25 páginas; áudio entre `0,8 s` e `2 min`; cota de `10` arquivos por sessão). Fotos sem texto legível e áudios mudos são barrados com mensagem clara (`HTTP 422`).

---

## 3. Etapa 2 — Chunking Estrutural & Contextual Retrieval

:material-file-code-outline: **Onde está no código:** [`src/data_pipeline/ingestion.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/data_pipeline/ingestion.py)

### Por que "cortar a cada 500 caracteres" não bastava?

Quando auditamos os erros iniciais do Golden Set (`M-05`), descobrimos **dois problemas ocultos**:

1. **Cortes cegos:** fatiar a cada 500 caracteres cortava linhas de tabelas no meio e separava o nome de um estudante da sua rotina em `perfis_rotina_forms.txt`, fazendo o modelo misturar perfis diferentes.
2. **Truncamento silencioso de tokens:** o modelo `paraphrase-multilingual-MiniLM-L12-v2` só enxerga até **128 tokens** por vez. Qualquer trecho com 180 tokens tinha os últimos 52 tokens **descartados silenciosamente** na hora de gerar o vetor.

### A solução implementada (`INGESTION_VERSION = "3.0.2"`)

1. **Fatiamento que entende o documento:** perfis são isolados por estudante, linhas de tabela nunca são cortadas no meio, subseções `### <atividade>` da agenda ficam íntegras e editais respeitam seções/cláusulas.
2. **Orçamento real pelo tokenizador:** cada chunk é medido no tokenizador oficial do modelo para caber dentro de `MAX_EMBEDDING_TOKENS = 128`.
3. **Contextual Retrieval (cabeçalho compacto):** cada trecho ganha um cabeçalho identificador antes de virar vetor:

=== "Antes (chunk cego — 500 chars)"

    ```text
    ...quarta e sexta das 08h às 18h. Terça e quinta trabalho remoto.
    Aulas à noite de 19h às 22h30. Dificuldade para dormir antes de 00h...
    ```
    *Problema: de quem é essa rotina? De qual documento veio?*

=== "Depois (Chunking Estrutural + Cabeçalho Contextual)"

    ```text
    [Documento: perfis_rotina_forms.txt | Perfil: Estudante 04 — Residência + Trabalho]
    Segunda, quarta e sexta: Residência em IA (08h–18h).
    Terça e quinta: trabalho remoto. Aulas noturnas: 19h–22h30.
    ```
    *Resultado: o vetor carrega o "quem" e o "onde" junto com o conteúdo!*

---

## 4. Etapa 3 — Embeddings, Qdrant & Espelho Vivo da Agenda

:material-file-code-outline: **Onde está no código:** [`src/data_pipeline/retrieval.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/data_pipeline/retrieval.py) e [`src/api/schedule_sync.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/api/schedule_sync.py)

### O que é um Embedding, sem mistério?

Um **embedding** transforma um trecho de texto em uma lista de **384 números** (um ponto em um espaço semântico). Frases com significados próximos ficam perto umas das outras, mesmo usando palavras diferentes:

- *"Quando preciso entregar o trabalho?"* e *"Prazo final de submissão da atividade"* ficam muito próximas no espaço de 384 dimensões.
- *"Nota de corte de Medicina na UnB"* fica distante de todos os documentos da rotina universitária.

No **Qdrant** (distância `COSINE`, IDs determinísticos `uuid5` e ingestão idempotente), mantemos duas coleções estritamente separadas:

- **Coleção Demo (`rotina_estudante_multimodal`):** os 25 documentos anonimizados (`265` chunks na `v3.0.2`) usados no benchmark e no modo demonstração.
- **Coleção Privada (`vezo_user_private`):** os documentos que o estudante envia no chat **+** o espelho automático da sua agenda (`minha_agenda_vezo.txt`, com cada atividade isolada em `### <atividade>`), sempre filtrados por `user_id == session_id` para isolamento total entre sessões (LGPD).

---

## 5. Etapa 4 — Guardrail Pré-LLM & Proteção do Espelho Pessoal

Antes de gastar tokens chamando o LLM, o Vezo inspeciona o **maior score de similaridade** (`top_score`):

- **Modo Bi-Encoder padrão (`VEZO_ENABLE_RERANKER=false`):** bloqueia se `top_score < 0,50`.
- **Modo Reranking ativo em produção (`VEZO_ENABLE_RERANKER=true`):** bloqueia se `top_score < 0,24`.

Se ficar abaixo do limiar, o estudante recebe uma **abstenção segura** (*"Não encontrei informações suficientes nos documentos disponíveis para responder a essa pergunta com segurança"*), com **`0` chamadas ao LLM**.

!!! tip "Como o Chat responde *'O que eu tenho amanhã?'* sem quebrar o Guardrail (`QA-06.7`)"
    Em perguntas genéricas sobre a própria agenda (*"Qual é a minha próxima aula?"*, *"O que eu tenho na minha agenda amanhã?"*), o título exato da disciplina não aparece na pergunta. No escopo privado (`vezo_user_private`), o `QdrantRetriever` detecta consultas explícitas sobre a agenda pessoal (`is_personal_schedule_query`), consulta diretamente `minha_agenda_vezo.txt` via bi-encoder, **prioriza chunks de compromissos/regras/metas sobre o cabeçalho de sono** (a menos que a pergunta seja sobre sono) e preenche todas as vagas livres do Top-3 (`PR #127`) — **sem nunca enfraquecer o bloqueio pré-LLM para perguntas fora de domínio (`GS-12`)**.

---

## 6. Etapa 5 — Reranking em 2 Etapas (Por que `alpha = 0,50`?)

:material-file-code-outline: **Onde está no código:** [`src/data_pipeline/reranker.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/data_pipeline/reranker.py)

Sistemas modernos de busca combinam dois tipos complementares de modelos:

| Modelo | Analogia | Ponto forte | Limitação |
| :--- | :--- | :--- | :--- |
| **Bi-Encoder** (`paraphrase-multilingual-MiniLM-L12-v2`) | Bibliotecário que consulta o catálogo | **Ultrarrápido (~25 ms)** — compara vetores pré-calculados contra toda a base | Codifica pergunta e trecho **separadamente** |
| **Cross-Encoder** (`mmarco-mMiniLMv2-L12-H384-v1`) | Especialista que lê pergunta e trecho **lado a lado** | **Altíssima precisão** em nuances entre pergunta e evidência | Mais custoso (~340 ms) e usa ~470 MB extras de RAM |

### A fusão convexa validada por ablação (`M-08`)

O Bi-Encoder busca os **Top-10** candidatos no Qdrant e o Cross-Encoder reordena para o **Top-3**. Como o Cross-Encoder puro (`100%`) punia transcrições ruidosas do Whisper e invertia a margem do guardrail, adotamos a **fusão equilibrada 50/50**:

```text
score_final = 0.50 * sigmoid(logit_cross_encoder) + 0.50 * score_cosseno
```

- Preserva o intervalo `[0, 1]` compatível com `EvidenceChunk.score`.
- Elevou o Golden Set para **`Hit@1 = 90,9%`** (+18,2 pp) e **`MRR = 0,9318`**.
- Mantém robustez em áudios transcritos (`EVAL_DATASET Hit@3 = 90,9%`) e margem limpa (`+0,0501`) no limiar **`0,24`**.
- **Em produção na Azure Container Apps (`2 vCPU / 4 GiB RAM`), o reranker roda 100% ativo (`VEZO_ENABLE_RERANKER=true`)**; no CI e em ambientes enxutos pode ser desligado via `VEZO_ENABLE_RERANKER=false`.
