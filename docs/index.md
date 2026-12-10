---
hide:
  - navigation
---

<div class="vezo-hero" markdown="1">

# Vezo — Sua rotina, no seu ritmo.

Assistente inteligente de rotina e gestão de tempo universitária para estudantes em **multijornada** — unindo **RAG Multimodal com Reranking**, **Extração Híbrida (RapidOCR + PyMuPDF + Whisper)**, **Sistema Multiagentes Auditável**, **Motor Determinístico de Agenda** e **PWA instalável em produção**.

<div class="vezo-badge-row">
  <span class="vezo-pill vezo-pill--lime">Challenge 2 · Residência em IA</span>
  <span class="vezo-pill vezo-pill--outline">UnB · Instituto Eldorado · Softex</span>
  <span class="vezo-pill vezo-pill--outline">Big Idea: Qualidade de Vida</span>
  <span class="vezo-pill vezo-pill--outline">MVP em Produção · Entrega 11/12 · Banca 14/12/2026</span>
</div>

<div class="vezo-actions">
  <a class="vezo-btn vezo-btn--lime" href="https://vezo-iota.vercel.app/" target="_blank" rel="noopener">Abrir App em Produção</a>
  <a class="vezo-btn vezo-btn--ghost" href="portal/evidencias/">Painel de Evidências (Mentores)</a>
  <a class="vezo-btn vezo-btn--ghost" href="portal/guia-rag/">Guia de Estudos (Equipe)</a>
</div>

</div>

---

## O problema que resolvemos

Universitários em **multijornada** conciliam aulas presenciais e remotas, residência, trabalho ou estágio, pesquisa (PIBIC), monitorias e deslocamentos. As informações que definem a semana ficam fragmentadas em **PDFs de editais e planos de ensino**, **prints de grades horárias**, **mensagens** e **áudios**.

Um chatbot genérico (LLM puro) **não conhece os documentos reais do estudante**, alucina datas quando não sabe e erra contas de fuso horário ou invade horários de descanso.

O **Vezo** nasce com três compromissos inegociáveis:

1. **Responder apenas com base em evidências verificadas:** busca semântica em 2 etapas (Bi-Encoder + Cross-Encoder Reranker) sobre PDFs tabulares (`pymupdf.find_tables()`), imagens (`RapidOCR ONNX latin` híbrido) e áudios (`Whisper tiny`), com **citações literais checadas em código** e **abstenção segura** antes do LLM quando não há evidência.
2. **Proteger o bem-estar por código, nunca por "promessa de prompt":** recorrência semanal real, janelas de sono protegido (`22h–06h` padrão, fuso IANA com suporte a virada de meia-noite e DST), buffers de deslocamento, prazos e conflitos são calculados por um **motor determinístico em Python** — e **nenhuma alteração entra na agenda sem confirmação explícita** (`requires_confirmation=True`).
3. **Funcionar no dia a dia real (celular e desktop):** **PWA instalável** em produção (`Vercel + Azure Container Apps + Qdrant Cloud + Azure Blob Snapshot Sync`), com Dark Mode, visão semanal em 7 colunas no Desktop (`DOM–SAB`), upload multimodal e gravação de áudio no navegador, pareamento multiplataforma via **QR Code sem PII** e exportação `.ics`.

---

## Números que comprovam o projeto

<div class="vezo-kpi-grid">
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">90,9%</div>
    <div class="vezo-kpi__label">Hit@1 no Golden Set</div>
    <div class="vezo-kpi__detail">Salto de +18,2 pp com Chunking Estrutural v3.0.2 + Reranking (Hit@5 = 100%)</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">0,9318</div>
    <div class="vezo-kpi__label">MRR (Ranking)</div>
    <div class="vezo-kpi__detail">Evolução de 0,7197 → 0,9318 com fusão 50/50 Bi-Encoder + Cross-Encoder</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">100%</div>
    <div class="vezo-kpi__label">Bloqueio Fora de Domínio</div>
    <div class="vezo-kpi__detail">GS-12 barrada pré-LLM com 0 tokens consumidos e margem positiva limpa</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">+15%</div>
    <div class="vezo-kpi__label">Acentos PT-BR no OCR</div>
    <div class="vezo-kpi__detail">RapidOCR ONNX latin: 0 dias corrompidos e +18,2 pp Hit@1 no EVAL_DATASET</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">237</div>
    <div class="vezo-kpi__label">Testes Automatizados</div>
    <div class="vezo-kpi__detail">17 suítes pytest + CI modular 24/24 + Smoke E2E 10/10 PASS em produção</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">0</div>
    <div class="vezo-kpi__label">Invasões de Sono / Fixos</div>
    <div class="vezo-kpi__detail">Motor Python auditado (audit_plan) + trava HTTP 409 + confirmação explícita</div>
  </div>
</div>

---

## Escolha sua trilha de leitura

Este portal foi estruturado para **dois públicos complementares**:

<div class="grid cards" markdown>

-   :material-presentation: **Para Mentores e Avaliadores**

    ---

    Inspecione o rigor científico, as decisões guiadas por ablação e as evidências reais em produção:

    1. [Painel de Evidências & Métricas](portal/evidencias.md) — benchmarks LLM vs. RAG vs. Guardrail, evolução do retrieval, Spike A/B de OCR e validação ao vivo em produção.
    2. [Jornada do Projeto (Sprints 1–5 + Reta Final)](portal/jornada.md) — linha do tempo real, incidentes diagnosticados e cortes conscientes de escopo.
    3. [Como Rodar & Arquitetura de Produção](portal/operacao-deploy.md) — stack pública (Vercel + Azure Container Apps + Qdrant Cloud + Blob Sync) e reprodução local.

-   :material-school: **Para a Equipe (Base de Estudos)**

    ---

    Entenda *por dentro* como cada camada do Vezo funciona — explicações diretas, analogias, diagramas e ponteiros exatos para o código:

    1. [Pipeline Multimodal, OCR & RAG](portal/guia-rag.md) — `pymupdf.find_tables()`, RapidOCR híbrido, Whisper, sanitização LGPD, Chunking Estrutural `v3.0.2`, Guardrail e Reranking.
    2. [Multiagentes, Recorrência & Motor de Agenda](portal/guia-multiagentes.md) — os 3 agentes, contratos Pydantic, importação determinística de grades e `planning.py`.
    3. [API FastAPI, Segurança, QR Code, `.ics` & PWA](portal/guia-api-pwa.md) — cookie `HttpOnly`, Azure Blob Sync, pareamento zero-PII, `.ics` e Design System 60-30-10.

</div>

---

## O que está entregue e rodando no MVP hoje

| Capacidade | Como funciona na prática |
| :--- | :--- |
| **Agenda com Recorrência Semanal Real** | Compromissos avulsos ou séries semanais (`schedule_rules` + exceções `skip`/`override`) com horários, modalidades e buffers de deslocamento independentes por dia da semana. |
| **Proteção de Sono & Qualidade de Vida** | Bloqueio determinístico de sono no fuso IANA (`HTTP 409` na API) e 4 faixas graduadas de saúde na UI (`Acordar → Dormir`), impedindo alocações na madrugada. |
| **Assistente Multiagentes + RAG Privado** | Upload de PDFs, imagens (RapidOCR), Word/TXT e gravação de áudio no navegador (Whisper), espelho automático da agenda (`minha_agenda_vezo.txt`), citações verificadas e abstenção segura pré-LLM. |
| **Importação Determinística de Grades** | O LLM extrai regras semanais compactas (com gate pré-LLM anti-ementa) e o código Python expande 100% das datas reais sem erro de calendário, sempre exigindo revisão antes de salvar. |
| **Acesso Multiplataforma sem PII** | Sincronização entre celular e computador via **QR Code SVG gerado localmente** + código curto de 5 minutos (`/conectar`), sem exigir e-mail, senha ou cadastro. |
| **PWA 60-30-10, Dark Mode & `.ics`** | Visões Hoje, Semana (grade horizontal 7 colunas `DOM–SAB` no Desktop) e Mês, Chat recolhível, Drawer `Planejar`, Dark Mode sem FOUC e exportação RFC 5545 (`.ics`). |

---

## Visão geral da arquitetura (10 segundos)

```mermaid
flowchart LR
    User["Estudante<br/>Celular (PWA) / Desktop"] --> Vercel["Vercel — PWA Next.js + shadcn/ui<br/>Proxy Same-Origin /api/*"]
    Vercel -->|"Cookie HttpOnly · HTTPS"| API["Azure Container Apps (Brazil South)<br/>FastAPI · 2 vCPU / 4 GiB RAM"]

    subgraph Core["Núcleo Determinístico & Inteligente"]
        API --> Plan["Motor de Agenda & Recorrência<br/>src/core/planning.py + recurrence.py"]
        API --> Imp["Importação Híbrida<br/>RapidOCR + PyMuPDF + Whisper"]
        API --> Orch["MultiAgentOrchestrator (3 agentes)"]
        Orch --> Res["1. ResearchAgent<br/>Qdrant + Cross-Encoder + Gate"]
        Res --> Ana["2. AnalysisPlanningAgent"]
        Ana --> Val["3. ValidationAgent<br/>Código + Auditoria LLM"]
    end

    subgraph Data["Dados, Persistência & Integrações"]
        API --> DB[("SQLite + Azure Blob Sync<br/>db_persistent = true")]
        Res --> Qdrant[("Qdrant Cloud (sa-east-1)<br/>Demo 265 chunks + Privado LGPD")]
        Orch --> Groq["Groq Cloud<br/>openai/gpt-oss-20b"]
        Orch --> MLflow[("MLflow<br/>Métricas & Latência")]
        API --> Ext["Exportação .ics (RFC 5545)<br/>+ Pareamento QR Code (Zero PII)"]
    end
```

!!! tip "Princípio central do Vezo"
    **IA interpreta linguagem; código garante regras.**  
    O LLM sintetiza evidências citadas e interpreta pedidos em linguagem natural, enquanto o código Python calcula datas, recorrências, fusos horários, proteção de sono e exige confirmação humana explícita antes de gravar qualquer mudança.
