# Jornada do Projeto — Como Construímos o Vezo

Esta página conta a história real de engenharia do **Vezo** da Sprint 1 até a entrega final (`11/12/2026`, com apresentação em `14/12/2026`). Em vez de mostrar apenas o resultado pronto, registramos **cada problema enfrentado, o que medimos e por que tomamos cada decisão**.

---

## Linha do tempo de evolução

```mermaid
flowchart TD
    S2["Sprint 2 — Base Multimodal & Busca Vetorial<br/>25 docs LGPD · OCR + Whisper · Qdrant · Hit@3 90,9%"]
    S3["Sprint 3 — Benchmark LLM vs. RAG<br/>Golden Set (GS-01..12) · Zero-Shot vs. Naive vs. Guardrail"]
    M1["Evolução do RAG (#80 e #84)<br/>Chunking Estrutural + Contextual Retrieval + Reranking → MRR 0,9318"]
    MA["Sistema Multiagentes + Motor Determinístico<br/>3 agentes Pydantic · Sono protegido · Confirmação obrigatória"]
    MVP["MVP Integrado (API + MLOps + PWA)<br/>FastAPI · SQLite · MLflow · RAG Privado · Áudio · Paleta 60-30-10 · .ics"]
    DEP["Documentação & Deploy Público<br/>Portal MkDocs Pages · Vercel PWA · Azure Container Apps (4 GiB) · Qdrant Cloud"]

    S2 --> S3 --> M1 --> MA --> MVP --> DEP
```

---

## Fase 1 — Curadoria Multimodal e Privacidade (LGPD)

- **O desafio:** dados universitários reais vêm em formatos muito diferentes (PDFs oficiais, fotos de horários, áudios do WhatsApp) e contêm dados pessoais sensíveis.
- **O que fizemos:**
  - Curamos e anonimizamos **25 documentos reais** (`DOC-01` a `DOC-25`: 9 PDFs, 7 imagens, 8 áudios e 1 TXT com 8 perfis de rotina) em `data/samples/`.
  - Criamos extratores dedicados em `src/data_pipeline/extractors.py` (PyMuPDF + fallback OCR Tesseract `por`, Whisper `tiny` para áudio em português e `python-docx`).
  - Adicionamos um **sanitizador de PII** (`src/data_pipeline/sanitizer.py`) e **guardrails automáticos no CI** que bloqueiam o envio de mídias privadas, arquivos `> 10 MB`, `.env` ou pesos de modelos fora das áreas permitidas.
- **Lição aprendida (`M-01`):** o primeiro modelo de embeddings (`all-MiniLM-L6-v2`, focado em inglês) errava buscas simples em português. Trocar para **`paraphrase-multilingual-MiniLM-L12-v2` (384d)** elevou imediatamente o retrieval para `Hit@3 = 90,9%`.

---

## Fase 2 — Prova Científica: LLM Puro vs. RAG vs. Guardrail

Antes de sair construindo a interface, precisávamos responder com dados a uma pergunta fundamental: **precisamos mesmo de RAG e de um guardrail, ou um LLM moderno sozinho dá conta?**

Criamos o **Golden Set oficial** (`tests/benchmark_llm_rag_queries.json`): 11 perguntas factuais cobrindo PDFs, OCR e áudios (`GS-01` a `GS-11`) + 1 pergunta propositalmente fora de domínio (`GS-12` — nota de corte de Medicina na UnB), todas validadas por contrato JSON Schema (`contract_version: 1.0.0`).

| Experimento | O que descobrimos | Decisão resultante |
| :--- | :--- | :--- |
| **Cenário 1 — Zero-Shot (LLM puro)** | Sem acesso aos documentos, o modelo **alucinava** datas/horários e respondeu `GS-12` normalmente. Também descobrimos que `reasoning_effort="low"` consome parte do orçamento de tokens, exigindo `max_completion_tokens=2048` (`M-02`). | LLM puro é inviável para rotina universitária real. |
| **Cenário 3 — Naive RAG** | Passou a acertar fatos dos documentos, mas continuava chamando o LLM mesmo na `GS-12` (gastando tokens à toa com trechos irrelevantes). | RAG sozinho ainda desperdiça tokens e corre risco de alucinar fora de domínio. |
| **Cenário 4 — Guardrail RAG** | Com trava pré-LLM (`top_score >= 0,50`), **11/11 perguntas válidas passaram** e **`GS-12` foi bloqueada antes do LLM (`0` tokens)**! | **Arquitetura aprovada** como núcleo oficial do Vezo. |

---

## Fase 3 — Diagnóstico Profundo e Evolução do Retrieval (`#80` e `#84`)

Mesmo com o Guardrail funcionando, analisamos os erros qualitativos do Cenário 4 e encontramos **a causa raiz** (`M-05`):

1. **Chunks fixos de 500 caracteres** cortavam linhas de tabelas no meio e separavam o nome de um estudante da sua rotina em `perfis_rotina_forms.txt`.
2. **Limite oculto de tokens:** descobrimos que o `paraphrase-multilingual-MiniLM-L12-v2` trunca silenciosamente qualquer texto acima de **128 tokens**!
3. **Experimento descartado com maturidade (`M-04`):** chegamos a testar *fine-tuning* de embeddings com *Triplet Loss* sobre os 162 chunks antigos — e os números **pioraram**. Em vez de forçar um modelo "ajustado" sobre dados quebrados, **pausamos o fine-tuning** e atacamos a causa real: a qualidade dos chunks e do ranking.

### O que fizemos e quanto melhorou

1. **Chunking Estrutural + Contextual Retrieval (`#80`, `INGESTION_VERSION = "3.0.2"`):**
   - Cada tipo de documento passou a ser fatiado respeitando sua estrutura (perfis isolados, linhas de tabela preservadas, seções inteiras) e respeitando o limite real de `128` tokens.
   - Cada chunk recebeu um cabeçalho compacto (`[Documento: ... | Perfil/Seção: ...]`).
   - Resultado: `Hit@1` saltou imediatamente (`54,5% → 63,6%` no Eval; `72,7%` e `Hit@3 = 100%` no Golden Set).
2. **Reranking em 2 Etapas (`#84`):**
   - Em vez de confiar só na busca rápida (Bi-Encoder Top-3), buscamos **Top-10** candidatos e reordenamos com um **Cross-Encoder multilíngue** (`mmarco-mMiniLMv2-L12-H384-v1`).
   - Fizemos um estudo de ablação e provamos que a **fusão equilibrada `50% Cross-Encoder + 50% Cosseno` (`alpha = 0,50`)** superou o Cross-Encoder puro (que sofria com transcrições ruidosas do Whisper!).
   - Resultado final no Golden Set: **`Hit@1 = 90,9%` (+18,2 pp)** e **`MRR = 0,9318`**, mantendo **`100%` de bloqueio em `GS-12`**.

---

## Fase 4 — Sistema Multiagentes + Motor Determinístico

Transformamos o RAG em um **assistente de ação segura** separando o que é **probabilístico** (linguagem) do que é **determinístico** (matemática de agenda):

- **`ResearchAgent`**: decompõe perguntas compostas, consulta o Qdrant, aplica o guardrail e **verifica em código** se cada citação existe literalmente no trecho recuperado.
- **`AnalysisPlanningAgent`**: sintetiza a resposta vinculada a `[C1: arquivo.ext]` e aciona o motor Python (`src/core/planning.py`).
- **`ValidationAgent`**: audita em **2 níveis** (1º regras exatas em código sem gastar LLM; 2º auditoria semântica). Se encontrar falha, dispara no máximo **1 rodada de correção**; se falhar de novo, abstém com segurança.
- **Motor `src/core/planning.py`**: aloca blocos de até 60 min respeitando fuso IANA, virada de meia-noite, horário de verão (DST), janelas de sono protegido, prazos e prioridades — sempre com `requires_confirmation=True`.

---

## Fase 5 — Produto Completo: API, Observabilidade, PWA e `.ics`

Com o núcleo sólido, construímos o produto ponta a ponta:

- **API FastAPI + SQLite (`src/api/`):** sessões persistentes com cookie `HttpOnly`, CRUD protegido contra invasão de sono (`HTTP 409`) e edição acidental de eventos fixos, otimização, rebalanceamento por imprevistos e versionamento otimista de propostas (`schedule_version`).
- **RAG Privado + Espelho de Agenda + Áudio ao vivo:** cada estudante pode subir seus próprios PDFs/imagens/áudios (ou gravar direto do microfone!) em uma coleção isolada (`vezo_user_private`), e sua agenda é espelhada automaticamente para consultas no chat — além de importar compromissos de documentos ou mensagens com confirmação.
- **Observabilidade MLOps (`src/mlops/tracker.py`):** latência real, tempo de pacing (`rate_limit_wait_ms`), tokens, abstenções e métricas de retrieval registrados no **MLflow** sem vazar chaves ou texto privado.
- **PWA Instalável (`frontend/`):** Next.js + Tailwind CSS + shadcn/ui com a **paleta oficial 60-30-10 votada pela equipe** (Cinza Concreto `#F4F5F6`, Roxo Vibrante `#4A154B`, Limão Siciliano `#C4E834`), Splash Screen animada e contraste WCAG AAA.
- **Exportação `.ics` (`TASK-F4-06`):** download da agenda no padrão RFC 5545 para Google Agenda, Apple Calendar e Outlook.

!!! note "Gestão madura de escopo (`M-09`)"
    Para proteger a qualidade da entrega de `11/12/2026`, formalizamos cortes conscientes de escopo pós-MVP (registrados em [`MEMORY.md`](../MEMORY.md)): fine-tuning supervisionado (`#16`), extrator JSON isolado (`#52`) e fixtures extras já cobertas pelos testes P0 (`#53`). Todo corte foi documentado com justificativa técnica.
