# Guia de Estudos — Multiagentes, Recorrência & Motor de Agenda

> **Objetivo desta página:** explicar por que o Vezo separa a inteligência em **3 agentes especializados**, por que **todo cálculo de calendário, sono e recorrência vive em código Python puro** e como a importação de grades evita erros de data do LLM.

---

## 1. Por que 3 agentes (e não um prompt único)?

Quando um único prompt tenta fazer tudo ao mesmo tempo (*buscar documentos + extrair fatos + calcular horários + conferir se não inventou nada*), três problemas aparecem:

1. **O modelo perde foco:** capricha na redação e esquece uma restrição de sono ou inventa uma citação.
2. **Falha opaca:** se a resposta saiu errada, não dá para saber se o erro foi na busca, na síntese ou no cálculo de horário.
3. **Sem auditoria independente:** quem gera o texto raramente é um revisor confiável do próprio texto.

No Vezo, **`MultiAgentOrchestrator`** ([`src/agents/orchestrator.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/agents/orchestrator.py)) coordena uma **esteira determinística em Python** — nunca um loop autônomo descontrolado. Cada etapa troca contratos **Pydantic v2 estritos** (`extra="forbid"`, `allow_inf_nan=False` em [`src/agents/schemas.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/agents/schemas.py)).

```mermaid
flowchart TD
    Req["AgentRequest<br/>(pergunta + reference_time + agenda + metas + fuso IANA)"] --> Res

    subgraph A1["1. ResearchAgent (Pesquisador)"]
        Res["Busca no Qdrant (Top-3 / Cross-Encoder)<br/>Decompõe perguntas compostas + preserva espelho"] --> Gate{"top_score >= limiar?"}
        Gate -->|Não| Abst1["Abstenção Segura<br/>(0 chamadas LLM)"]
        Gate -->|Sim| Facts["Extrai fatos + VERIFICA em código<br/>se cada quote existe literalmente no chunk"]
    end

    Facts --> Ana

    subgraph A2["2. AnalysisPlanningAgent (Analista + Planejador)"]
        Ana["Sintetiza afirmações vinculadas a [C1: arquivo]<br/>usando current_datetime real"] --> Plan["src/core/planning.py<br/>(100% Python, zero LLM)"]
    end

    Plan --> Val

    subgraph A3["3. ValidationAgent (Auditor em 2 Níveis)"]
        Val["Nível 1 (Código — 0 tokens):<br/>Checa citações + render_claims + audit_plan()"] -->|Falhou| Retry
        Val -->|OK| Sem["Nível 2 (LLM):<br/>Checa fidelidade semântica e lacunas"]
        Sem -->|Reprovado| Retry{"Tentativa < 1?"}
        Retry -->|Sim: devolve feedback específico| Ana
        Retry -->|Não: limite atingido| Abst2["Abstenção Segura<br/>(nunca entrega resposta duvidosa)"]
        Sem -->|Aprovado| Out["AgentRunResult<br/>completed + requires_confirmation=True"]
    end
```

---

## 2. O papel de cada agente

### :material-magnify: 1. `ResearchAgent` — O Pesquisador Rigoroso
:material-file-code-outline: [`src/agents/research_agent.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/agents/research_agent.py)

- **Decomposição composta:** quando o estudante faz duas perguntas ligadas por *"e"* (*"Quando é a aula de Econometria e qual é a regra da prova substitutiva?"*), busca cada oração separadamente para não perder metade dos fatos.
- **Porteiro pré-LLM:** abaixo do limiar (`0,50` no bi-encoder ou `0,24` com reranker), **aborta com `0` chamadas ao LLM**.
- **Ancoragem temporal (`reference_time`):** recebe `current_datetime` formatado no fuso da sessão para interpretar corretamente *"hoje"*, *"amanhã"* e *"próxima aula"*, nunca tratando datas passadas como próximo evento.
- **Verificação literal em código:** toda `quote` extraída pelo LLM é validada contra o texto real do chunk; citações fabricadas são descartadas imediatamente.
- **Refinamento controlado:** no máximo **1 refinamento** (até 2 queries extras), com teto final de 3 chunks (simples) ou 5 chunks (composta/refinamento).

### :material-calendar-edit: 2. `AnalysisPlanningAgent` — O Analista & Planejador
:material-file-code-outline: [`src/agents/analysis_planning_agent.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/agents/analysis_planning_agent.py)

- Opera **exclusivamente sobre os fatos verificados** pelo `ResearchAgent`.
- Monta um `ProposalDraft` onde cada afirmação (`Claim`) aponta para um `source_id` real (`[C1: calendario_academico.pdf]`) e declara lacunas em `limitations`.
- Quando há metas de estudo para alocar, delega 100% da matemática de horários para `src/core/planning.py`.

### :material-shield-check: 3. `ValidationAgent` — O Auditor em 2 Níveis
:material-file-code-outline: [`src/agents/validation_agent.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/agents/validation_agent.py)

1. **Nível 1 — Auditoria Determinística (Código Python, `0` tokens):** verifica se toda afirmação referencia um `source_id` válido, se o texto renderizado bate com os `Claims` e se `audit_plan()` retorna zero violações. **O LLM nunca pode anular uma reprovação determinística.**
2. **Nível 2 — Auditoria Semântica (LLM):** checa fidelidade às citações e consistência temporal. Se reprovar na tentativa `0`, aciona **no máximo 1 rodada de correção** (teto absoluto de **6 chamadas LLM** por execução). Se persistir erro, abstém com segurança.

---

## 3. Motor Determinístico de Agenda & Recorrência Semanal Real

:material-file-code-outline: [`src/core/planning.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/core/planning.py) e [`src/api/recurrence.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/api/recurrence.py)

LLMs são excelentes em linguagem natural, mas falham em aritmética de datas, dias da semana e restrições rígidas. Por isso, **toda regra de agenda do Vezo é matemática determinística em Python**:

| Invariante Garantida | Como o código protege |
| :--- | :--- |
| **Recorrência semanal real + dias flexíveis** | `src/api/recurrence.py` expande regras (`schedule_rules` com `day_entries` independentes por dia da semana — horário, modalidade e deslocamento próprios) + exceções (`skip`/`override`) em `ZoneInfo` DST-safe, alimentando `GET /schedule` (até 62 dias no Mês), `optimize`, `reallocate`, `chat/query` e `.ics`. |
| **Proteção de sono & saúde** | Bloqueia janelas de sono no fuso IANA (incluindo virada de meia-noite e DST) tanto em compromissos avulsos quanto em regras semanais (`HTTP 409`). Em preferências (`Acordar → Dormir`), valida faixa rígida (`4h–14h`) no backend e exibe 4 faixas graduadas de saúde na UI. |
| **Compromissos fixos intocáveis** | Eventos `fixed=True` nunca são movidos pela IA. Se dois fixos colidem na entrada, o motor reporta em `input_conflicts` (com escopo exato de data/hora) sem sobrescrever nada. |
| **Buffers & blocos sustentáveis** | Respeita `buffer_before_minutes`, `buffer_after_minutes` e `buffer_minutes`; divide metas em blocos de `30–60 min` ordenados por `(deadline, -priority, goal_id)`, com suporte a `spread_across_days` e `excluded_dates`. |
| **Transparência & Rebalanceamento** | O que não cabe antes do prazo vai para `unallocated` (jamais invade o sono). `rebalance()` gera um `ScheduleDiff` claro (mantidos, movidos e removidos) diante de imprevistos. |
| **Auditoria dupla (`audit_plan` / `audit_rebalance`)** | Regras são auditadas ao gerar a proposta **e novamente** ao confirmar no SQLite com verificação otimista de `schedule_version`. |

---

## 4. Importação Determinística de Grades & Gate Anti-Ementa (`RF-02`)

:material-file-code-outline: [`src/api/document_import.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/api/document_import.py)

Antes da refatoração `RF-02`, pedir para o LLM listar todas as datas de uma aula recorrente até o fim do semestre gerava erros de calendário e alto consumo de tokens. Hoje o fluxo segue estritamente a fronteira **IA interpreta, Python calcula**:

```mermaid
flowchart LR
    Doc["Documento (PDF / RapidOCR / Áudio)"] --> Gate{"has_concrete_schedule_signals()?<br/>(dia/data + HH:MM)"}
    Gate -->|Não: ex. ementa com '60h'| Empty["Retorna empty (0 tokens)<br/>Sem falsos compromissos"]
    Gate -->|Sim| LLM["LLM extrai regras compactas<br/>(recurring_rules + eventos avulsos)"]
    LLM --> Exp["recurrence.py expande datas reais<br/>+ valida sono + bloqueia passado"]
    Exp --> Dedupe["Deduplica prova vs. aula no mesmo slot<br/>(avaliação prevalece)"]
    Dedupe --> Prop["Proposta pending<br/>requires_confirmation = True"]
```

- **~70% menos tokens de saída:** o modelo retorna apenas a regra compacta (`label`, `weekdays`, `start_time`, `end_time`, `until_date`, `modality`).
- **Zero erro de dia da semana:** `recurrence.py` calcula todas as ocorrências reais no calendário.
- **Anti-ementa pré-LLM:** grades curriculares que só mencionam carga horária (`60h`) ou semestre (`2026/2`) sem horário concreto são descartadas antes de chamar o LLM.
- **Horários falados em áudio (`QA-06.5`):** interpreta expressões naturais transcritas pelo Whisper (como *"às 15 horas"*, *"de 14 às 16"*) para sugestões limpas de agenda.

---

## 5. Segurança contra Prompt Injection & Disciplina de LLM

:material-file-code-outline: [`src/agents/llm.py`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/main/src/agents/llm.py)

1. **Dados não confiáveis:** documentos, perguntas e pareceres entram isolados como dados nos prompts — texto malicioso dentro de um PDF não consegue invocar ações.
2. **`tool_choice="none"` sempre:** o LLM jamais possui permissão de executar ferramentas ou gravar no banco.
3. **Orçamento seguro (`M-02`):** `max_completion_tokens=2048` com `openai/gpt-oss-20b` na Groq e rejeição imediata de respostas truncadas (`finish_reason != "stop"`).
4. **Pacing & `HTTP 429` transparente (`M-03` / `PR #126`):** `VEZO_LLM_MIN_CALL_INTERVAL` controla a cadência sem retries ocultos, separa `rate_limit_wait_ms` da latência real e devolve `HTTP 429` explícito (em vez de `503` genérico) com mensagem clara em português no PWA quando a cota momentânea da Groq é atingida.
5. **Sanitização de segredos:** chaves de API (`GROQ_API_KEY`) e corpos brutos de erros HTTP nunca são gravados em traces, logs ou respostas.
