---
hide:
  - navigation
---

<div class="vezo-hero" markdown="1">

# Vezo — Sua rotina, no seu ritmo.

Assistente inteligente de rotina e gestão de tempo universitária para estudantes em **multijornada** — combinando **RAG Multimodal**, **Sistema Multiagentes Auditável**, **Motor Determinístico de Agenda** e **PWA instalável**.

<div class="vezo-badge-row">
  <span class="vezo-pill vezo-pill--lime">Challenge 2 · Residência em IA</span>
  <span class="vezo-pill vezo-pill--outline">UnB · Instituto Eldorado · Softex</span>
  <span class="vezo-pill vezo-pill--outline">Big Idea: Qualidade de Vida</span>
  <span class="vezo-pill vezo-pill--outline">MVP · Entrega 11/12 · Apresentação 14/12/2026</span>
</div>

</div>

---

## O problema que resolvemos

Universitários em **multijornada** conciliam aulas presenciais/EaD, residência, trabalho ou estágio, pesquisa (PIBIC), monitorias e deslocamentos. As informações que definem a semana ficam espalhadas em **PDFs de editais e calendários**, **prints de grades horárias**, **mensagens** e **áudios**.

Um chatbot comum (LLM puro) **não conhece os documentos reais do estudante**, inventa datas quando não sabe e erra contas de fuso horário ou invade horários de descanso.

O **Vezo** nasce com três compromissos inegociáveis:

1. **Responder apenas com base em evidências verificadas:** busca semântica em PDFs, imagens (OCR) e áudios transcritos (Whisper), com **citações literais checadas em código** e **abstenção segura** quando não há evidência.
2. **Proteger o bem-estar por código, nunca por "promessa de prompt":** todo cálculo de horários, sono protegido (`22h–06h` por padrão), fuso horário IANA, prazos e conflitos é feito por um **motor determinístico em Python**, e **nenhuma alteração entra na agenda sem confirmação explícita** do estudante.
3. **Ser útil no dia a dia real:** um **PWA responsivo** instalável no celular (Next.js + FastAPI), com upload de documentos privados, gravação de áudio no navegador, visão de Hoje/Semana/Mês e exportação `.ics` para Google Agenda, Apple Calendar e Outlook.

---

## Números que comprovam o projeto

<div class="vezo-kpi-grid">
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">90,9%</div>
    <div class="vezo-kpi__label">Hit@1 no Golden Set</div>
    <div class="vezo-kpi__detail">Subiu +18,2 pp com Chunking Estrutural + Reranking (Hit@5 = 100%)</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">0,9318</div>
    <div class="vezo-kpi__label">MRR (Ranking)</div>
    <div class="vezo-kpi__detail">Salto de 0,7197 → 0,9318 com fusão Bi-Encoder + Cross-Encoder</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">100%</div>
    <div class="vezo-kpi__label">Bloqueio Fora de Domínio</div>
    <div class="vezo-kpi__detail">GS-12 barrada antes do LLM com 0 tokens consumidos</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">0</div>
    <div class="vezo-kpi__label">Invasões de Sono / Fixos</div>
    <div class="vezo-kpi__detail">Motor Python auditado (audit_plan) + confirmação obrigatória</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">25 docs</div>
    <div class="vezo-kpi__label">Base Multimodal LGPD</div>
    <div class="vezo-kpi__detail">9 PDFs, 7 imagens (OCR), 8 áudios (Whisper) e 1 TXT (265 chunks)</div>
  </div>
  <div class="vezo-kpi">
    <div class="vezo-kpi__value">178+</div>
    <div class="vezo-kpi__label">Testes Automatizados</div>
    <div class="vezo-kpi__detail">API, motor de agenda, .ics, RAG, multiagentes, MLOps e CI modular</div>
  </div>
</div>

---

## Por onde começar?

Este portal foi escrito para **dois públicos** — escolha a trilha que faz mais sentido para você:

<div class="grid cards" markdown>

-   :material-presentation: **Para Mentores e Avaliadores**

    ---

    Quer ver o rigor técnico, como tomamos decisões com base em dados e quais evidências encontramos em cada experimento?

    1. [Jornada do Projeto (Sprints 1–5)](portal/jornada.md) — evolução completa e cortes conscientes de escopo.
    2. [Painel de Evidências & Benchmarks](portal/evidencias.md) — gráficos, tabelas dos 4 cenários e estudo de ablação.
    3. [Como Rodar & Arquitetura de Deploy](portal/operacao-deploy.md) — execução local e stack de produção.

-   :material-school: **Para a Equipe (Base de Estudos)**

    ---

    Quer entender *por dentro* como cada camada do Vezo funciona — sem jargão desnecessário, com analogias e ponteiros diretos para o código?

    1. [Pipeline Multimodal & RAG](portal/guia-rag.md) — OCR, Whisper, Embeddings, Chunking Estrutural, Guardrail e Reranking.
    2. [Multiagentes & Motor Determinístico](portal/guia-multiagentes.md) — os 3 agentes, contratos Pydantic e `planning.py`.
    3. [API FastAPI, Segurança, .ics & PWA](portal/guia-api-pwa.md) — sessões HttpOnly, RAG privado, iCalendar e UI 60-30-10.

</div>

---

## Visão geral da arquitetura (10 segundos)

```mermaid
flowchart LR
    User["Estudante (Celular / Desktop)"] --> PWA["PWA Next.js + shadcn/ui"]
    PWA -->|"Cookie HttpOnly / Proxy"| API["API FastAPI (src/api)"]

    subgraph Core["Núcleo Inteligente & Determinístico"]
        API --> Plan["Motor Determinístico (src/core/planning.py)"]
        API --> Orch["MultiAgentOrchestrator"]
        Orch --> Res["1. ResearchAgent (Qdrant + Guardrail)"]
        Res --> Ana["2. AnalysisPlanningAgent"]
        Ana --> Val["3. ValidationAgent (Código + LLM)"]
    end

    subgraph Data["Dados & Observabilidade"]
        API --> DB[("SQLite — Sessões & Agenda")]
        Res --> Qdrant[("Qdrant — Base Demo + Privada")]
        Orch --> MLflow[("MLflow — Latência, Tokens & Métricas")]
        API --> ICS["Exportação .ics (RFC 5545)"]
    end
```

!!! tip "Princípio central do Vezo"
    **IA interpreta linguagem; código garante regras.**  
    O LLM nunca calcula datas ou altera sua agenda por conta própria — ele sintetiza evidências citadas e conversa com você, enquanto o código Python protege seu sono, seus compromissos fixos e exige sua confirmação explícita.
