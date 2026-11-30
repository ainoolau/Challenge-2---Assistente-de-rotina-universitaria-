# Guia de Estudos — Pipeline Multimodal & RAG Inteligente

> **Objetivo desta página:** explicar de forma clara, intuitiva e tecnicamente fiel como um PDF, uma foto de horário ou um áudio do estudante entra no Vezo e vira uma resposta confiável com citação verificada.

---

## 1. O que é RAG (e por que ele existe)?

Imagine fazer uma prova **sem consulta** versus fazer uma prova **com consulta aos seus cadernos oficiais**:

- **LLM Puro (Zero-Shot)** é a prova sem consulta: o modelo só sabe o que viu durante o treinamento meses atrás. Se você perguntar *"Quando é minha aula de Econometria?"*, ele não tem como saber — e pode inventar uma resposta convincente (**alucinação**).
- **RAG (*Retrieval-Augmented Generation*)** é a prova com consulta: antes de o LLM escrever uma única palavra, o Vezo **pesquisa na base de documentos** os trechos mais relevantes e entrega esses trechos junto com a pergunta, exigindo que a resposta use **apenas** aquelas evidências.

```mermaid
flowchart LR
    subgraph Ingest["Etapa A — Ingestão (preparar a biblioteca)"]
        Files["PDF / Imagem / Áudio / TXT"] --> Ext["Extratores<br/>PyMuPDF · Tesseract · Whisper"]
        Ext --> San["Sanitizador LGPD<br/>Remove PII (CPF, e-mail, tel)"]
        San --> Chk["Chunking Estrutural<br/>+ Cabeçalho Contextual (<=128 tokens)"]
        Chk --> Emb1["Embeddings 384d<br/>MiniLM Multilíngue"]
        Emb1 --> Q[("Qdrant<br/>Banco Vetorial")]
    end

    subgraph Query["Etapa B — Consulta (responder uma pergunta)"]
        Perg["Pergunta do estudante"] --> Emb2["Vetor da pergunta (384d)"]
        Emb2 --> Search["Busca por Cosseno no Qdrant"]
        Q --> Search
        Search --> Rerank["Opcional: Reranking<br/>Cross-Encoder Top-10 → Top-3"]
        Rerank --> Gate{"Guardrail Pré-LLM<br/>score >= limiar?"}
        Gate -->|Não| Abst["Abstenção Segura<br/>(0 chamadas ao LLM)"]
        Gate -->|Sim| LLM["Multiagentes + LLM<br/>Resposta com citações [C1]"]
    end
```

---

## 2. Etapa 1 — Extração Multimodal & Privacidade (LGPD)

:material-file-code-outline: **Onde está no código:** [`src/data_pipeline/extractors.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/src/data_pipeline/extractors.py) e [`src/data_pipeline/sanitizer.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/src/data_pipeline/sanitizer.py)

Para que o banco vetorial entenda todos os formatos da vida universitária, tudo é convertido primeiro para texto limpo:

| Formato | Ferramenta | Como o Vezo trata |
| :--- | :--- | :--- |
| **PDF digital** | `PyMuPDF` (`fitz`) | Extrai o texto preservando a ordem de leitura e páginas. |
| **PDF escaneado** | `PyMuPDF` + `Tesseract OCR` | Se o PDF não tiver texto selecionável, renderiza a página em 2x e roda OCR em português (`lang="por"`). |
| **Imagens (prints/fotos)** | `Tesseract OCR` (`--psm 6`) | Lê grades horárias, avisos e prints de WhatsApp em português. |
| **Áudios (`.ogg`, `.mp3`, `.wav`, `.webm`, `.m4a`)** | `OpenAI Whisper` (`tiny`, `pt`) | Transcreve áudios enviados ou gravados direto no microfone do PWA. |
| **Word / Texto** | `python-docx` / UTF-8 | Extrai parágrafos e células de tabelas sem perder colunas. |

Antes de indexar qualquer trecho, o **Sanitizador LGPD (`sanitizer.py`)** mascara padrões de dados pessoais (como e-mails, CPFs, telefones e matrículas) para evitar que dados sensíveis fiquem soltos nos embeddings.

---

## 3. Etapa 2 — Chunking Estrutural & Contextual Retrieval

:material-file-code-outline: **Onde está no código:** [`src/data_pipeline/ingestion.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/src/data_pipeline/ingestion.py)

### Por que "cortar a cada 500 caracteres" não bastava?

No começo do projeto, usávamos o fatiamento clássico: cortar todo texto de 500 em 500 caracteres. Quando auditamos os erros do Golden Set (`M-05`), descobrimos **dois problemas graves**:

1. **Cortes cegos:** uma tabela de calendário ou o formulário com 8 perfis de estudantes (`perfis_rotina_forms.txt`) era cortado no meio — o chunk ficava com a rotina de um estudante sem o nome dele, misturando perfis diferentes!
2. **Truncamento silencioso de tokens:** o modelo de embeddings `paraphrase-multilingual-MiniLM-L12-v2` só enxerga até **128 tokens** por vez. Se um chunk tinha 180 tokens, os últimos 52 tokens eram **jogados fora em silêncio** na hora de gerar o vetor!

### A solução que implementamos (`INGESTION_VERSION = "3.0.2"`)

1. **Fatiamento que entende o documento:** perfis são separados por delimitador de estudante; linhas de tabela nunca são cortadas no meio; editais respeitam seções/cláusulas.
2. **Controle pelo tokenizador real:** cada chunk é medido no tokenizador oficial do modelo para caber dentro de `MAX_EMBEDDING_TOKENS = 128`.
3. **Contextual Retrieval (cabeçalho compacto):** cada trecho recebe um "crachá" no topo antes de virar vetor:

=== "Antes (chunk cego — 500 chars)"

    ```text
    ...quarta e sexta das 08h às 18h. Terça e quinta trabalho remoto.
    Aulas à noite de 19h às 22h30. Dificuldade para dormir antes de 00h...
    ```
    *Problema: de quem é essa rotina? De qual arquivo veio?*

=== "Depois (Chunking Estrutural + Cabeçalho Contextual)"

    ```text
    [Documento: perfis_rotina_forms.txt | Perfil: Estudante 04 — Residência + Trabalho]
    Segunda, quarta e sexta: Residência em IA (08h–18h).
    Terça e quinta: trabalho remoto. Aulas noturnas: 19h–22h30.
    ```
    *Resultado: o vetor carrega o "quem" e o "onde" junto com o conteúdo!*

---

## 4. Etapa 3 — Embeddings e Qdrant (como a busca "entende significado")

:material-file-code-outline: **Onde está no código:** [`src/data_pipeline/retrieval.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/src/data_pipeline/retrieval.py)

### O que é um Embedding, sem mistério?

Um **embedding** transforma uma frase em uma lista de números (no Vezo, **384 números** — um ponto no espaço). Frases com significados parecidos ficam **perto** umas das outras, mesmo usando palavras diferentes:

- *"Quando preciso entregar o trabalho?"* e *"Prazo final de submissão da atividade"* ficam muito próximas no espaço de 384 dimensões.
- *"Nota de corte de Medicina na UnB"* fica longe de todos os trechos da rotina do estudante.

Para medir essa proximidade, usamos **similaridade de cosseno** (`COSINE`, entre `0` e `1`) no banco vetorial **Qdrant**:

- **Coleção Demo (`rotina_estudante_multimodal`):** os 25 documentos anonimizados (`265` chunks na v3.0.2) usados no benchmark e no modo demonstração.
- **Coleção Privada (`vezo_user_private`):** documentos que cada usuário envia no chat + o espelho automático da agenda dele, sempre filtrados por `user_id = session_id` (isolamento total entre sessões).

!!! info "IDs determinísticos e ingestão idempotente"
    Cada chunk recebe um ID gerado via `uuid5` a partir do documento e conteúdo. Se você rodar a ingestão duas vezes sobre o mesmo arquivo sem mudanças, o Vezo detecta o hash e não duplica vetores no Qdrant!

---

## 5. Etapa 4 — Guardrail Pré-LLM (o porteiro contra alucinação)

Antes de gastar dinheiro/tokens chamando o LLM, o Vezo olha para o **maior score de similaridade** (`top_score`) retornado pela busca:

- **No modo Bi-Encoder padrão:** se `top_score < 0,50`, a pergunta é **barrada na porta**.
- **No modo Reranking ativado:** se `top_score < 0,24`, a pergunta é **barrada na porta**.

O estudante recebe uma **abstenção segura e honesta** (*"Não encontrei evidência suficiente nos seus documentos para responder com segurança"*), com **`0` chamadas ao LLM** e **`0` tokens gastos**.

---

## 6. Etapa 5 — Reranking em 2 Etapas (Por que `alpha = 0,50`?)

:material-file-code-outline: **Onde está no código:** [`src/data_pipeline/reranker.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/src/data_pipeline/reranker.py)

Existe uma diferença clássica em sistemas de busca modernos entre dois tipos de modelos:

| Modelo | Analogia | Ponto forte | Limitação |
| :--- | :--- | :--- | :--- |
| **Bi-Encoder** (`paraphrase-multilingual-MiniLM-L12-v2`) | Bibliotecário que olha as fichas do catálogo | **Muito rápido (~25 ms)** — compara vetores pré-calculados contra milhões de trechos | Vê pergunta e trecho **separadamente** |
| **Cross-Encoder** (`mmarco-mMiniLMv2-L12-H384-v1`) | Especialista que lê a pergunta e o trecho **lado a lado** | **Muito preciso** — entende nuances entre palavras da pergunta e da resposta | Mais lento (~340 ms) e usa ~470 MB extras de RAM |

### O pulo do gato que descobrimos nos testes (`M-08`)

Usamos os dois em sequência: o **Bi-Encoder** pega os **Top-10** candidatos rapidamente no Qdrant, e o **Cross-Encoder** reordena para entregar o **Top-3**.

Mas quando usamos o Cross-Encoder **sozinho (`100%`)**, descobrimos algo importante: ele foi incrível em PDFs limpos, mas **puniu demais transcrições ruidosas do Whisper** (que têm pequenos erros de fala) e esmagou a margem do guardrail!

A solução validada por estudo de ablação foi a **fusão convexa 50/50**:

```text
score_final = 0.50 * sigmoid(logit_cross_encoder) + 0.50 * score_cosseno
```

- Mantém o score no intervalo `[0, 1]`.
- Elevou o Golden Set para **`Hit@1 = 90,9%`** e **`MRR = 0,9318`**.
- Manteve a robustez em áudios transcritos (`EVAL_DATASET Hit@3 = 90,9%`).
- Deixou uma margem limpa entre perguntas reais (`>= 0,2667`) e fora de domínio (`GS-12 = 0,2166`), com limiar recalibrado em **`0,24`**.

!!! tip "Flag de deploy enxuto"
    Em ambientes com pouca RAM (ou no CI), o reranker vem desativado por padrão (`VEZO_ENABLE_RERANKER=false`), usando o Bi-Encoder rápido com limiar `0,50`. Em servidores com mais RAM (como o Hugging Face Spaces com 16 GB), basta ligar `VEZO_ENABLE_RERANKER=true`!
