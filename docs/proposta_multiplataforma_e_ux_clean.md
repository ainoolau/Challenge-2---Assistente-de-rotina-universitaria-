# Proposta Pós-QA — Acesso Multiplataforma & Despoluição Visual do PWA (Vezo)

> **Data:** `02/12/2026` · **Entrega do MVP:** `11/12/2026` · **Apresentação final:** `14/12/2026`
> **Status:** **Decisão tomada e implementada em `M-11` (`03/12/2026`, PR `#113`)** — adotada a **Opção A** (QR Code SVG local + código curto 5 min, zero PII) e concluídos os 7 focos de despoluição visual (`UX-01..UX-05`) + Dark Mode + auditoria `web-design-guidelines`/`frontend-design`. Mantido como registro histórico da especificação.
> **Contexto:** Documento de estudo e especificação preliminar criado após feedback presencial dos mentores na banca/mesa e consolidação do pacote de fixes de UX/LGPD/uploads/persistência (`PR #112`, mergeado em `develop`).
> **Objetivo:** Servir de base pronta para revisão em casa e debate técnico na próxima sessão (junto aos achados do QA externo).

---

## 1. Acesso Multiplataforma (Mesma Rotina no Celular e Notebook)

### 1.1. Por que é viável dentro do prazo até `11/12/2026` (~1 a 2 dias)

Hoje **100% dos dados da rotina já vivem no servidor**:
- **SQLite (`VezoStore`, `/data/vezo.db` sobre Azure Files):** sessões, preferências, compromissos, metas, propostas e histórico do chat.
- **Qdrant Cloud (`vezo_user_private`):** documentos, imagens, áudios transcritos e espelho da agenda, todos isolados por `session_id`.

O único fator que prende uma rotina a um único navegador hoje é que a tabela `sessions` guarda um único `token_hash` emitido no primeiro cookie (`vezo_session`). Bastaria evoluir para **múltiplos tokens por sessão** (`session_tokens(token_hash PRIMARY KEY, session_id, device_label, created_at, last_used_at)`) — migrando automaticamente o `token_hash` atual sem perder nenhuma sessão existente.

### 1.2. Comparativo das Duas Arquiteturas

| Critério | Opção A — Conectar Dispositivo via QR Code + Código Curto *(Recomendada)* | Opção B — Conta Leve Opcional (Apelido/E-mail + Senha) |
| :--- | :--- | :--- |
| **Fluxo para o estudante** | Em **Ajustes → Conectar outro dispositivo**, clica em *"Gerar código / QR Code"* (válido por 5 min, uso único). No notebook ou outro celular, clica em **"Já tenho uma rotina"**, lê o QR Code ou digita o código curto (ex.: `VEZO-7K9P-4M2X`) e entra direto na mesma agenda. | O estudante pode começar sem conta (como hoje) ou criar uma credencial opcional (*"Salvar rotina com usuário e senha"*) para entrar de qualquer dispositivo. |
| **Privacidade / LGPD** | **Zero PII** (não coleta e-mail, nome nem senha; sem risco de vazamento de credenciais ou servidor SMTP). 100% alinhado ao termo atual. | Se usar **apelido + senha**, continua sem PII; se coletar **e-mail**, exige atualizar o termo LGPD e decidir fluxo de recuperação de senha. |
| **Revogação & Segurança** | `DELETE /sessions/me` revoga todos os tokens na tabela `session_tokens` → desconecta **todos** os dispositivos imediatamente. Códigos de pareamento têm TTL de 5 min, uso único e rate-limit por IP. | Requer hash forte (`hashlib.scrypt` nativo do Python 3.11 — zero dependência extra), rate-limit anti-brute-force no `/auth/login`, política mínima de senha e opção de sair só do dispositivo vs. apagar conta. |
| **Impacto na demonstração aos mentores** | **Altíssimo:** abrir a rotina no celular, escanear o QR Code com o notebook (ou digitar o código curto) e ver a agenda + arquivos aparecerem sincronizados em 2 segundos. | Familiar ao usuário tradicional, mas exige digitar usuário/senha e explicar por que não há "Esqueci minha senha" via e-mail no MVP. |
| **Esforço estimado** | **~1 dia** (backend + frontend + testes + E2E) | **~1,5 a 2 dias** (backend + frontend + testes + E2E) |

### 1.3. Esboço Técnico Rápido — Opção A (QR Code + Código Curto)

1. **Banco de dados (`src/api/storage.py` — migração idempotente):**
   - `session_tokens(token_hash TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE, device_label TEXT, created_at TEXT NOT NULL, last_used_at TEXT NOT NULL)`
   - `pairing_codes(code_hash TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE, expires_at TEXT NOT NULL, used_at TEXT, created_at TEXT NOT NULL)`
2. **Endpoints FastAPI (`src/api/main.py`):**
   - `POST /sessions/pairing-code` (autenticado): gera código legível de 12 caracteres alfanuméricos sem ambiguidade (`ABCDEFGHJKLMNPQRSTUVWXYZ23456789`, formatado `XXXX-XXXX-XXXX`), grava apenas `sha256(code)` com TTL de 5 minutos, retorna `{ code, expires_at, pair_url }`.
   - `POST /sessions/link` (público, com rate-limit simples em memória): recebe `{ code }`, valida hash + expiração + `used_at IS NULL`, marca como usado atomicamente, cria novo `raw_token` vinculado ao mesmo `session_id` em `session_tokens` e emite o cookie `HttpOnly` de 30 dias.
   - `GET /sessions/devices` *(opcional)*: lista quantidade de dispositivos conectados e botão *"Desconectar outros dispositivos"*.
   - `DELETE /sessions/me`: continua apagando `sessions` (`ON DELETE CASCADE` derruba `session_tokens` e `pairing_codes` de todos os dispositivos!).
3. **Frontend (`frontend/`):**
   - **Em `/ajustes` (card *Sessão e privacidade*):** botão **"Conectar outro dispositivo"** → abre `Dialog` exibindo o **QR Code** (gerado em SVG puro local, zero API externa) + **código `XXXX-XXXX-XXXX`** com botão *Copiar* + contador regressivo de 5 minutos.
   - **Na tela inicial (`/`) e em `/onboarding`:** link discreto **"Já tenho uma rotina em outro dispositivo"** → abre modal para digitar o código (ou rota `/conectar?code=...` aberta direto pelo QR Code do celular/notebook), validando e entrando direto na agenda!

### 1.4. Perguntas para Decidir na Próxima Sessão
- [ ] Preferência para o MVP: **Opção A (QR Code + Código curto, ~1 dia, zero PII)** ou **Opção B (Apelido/E-mail + Senha, ~1,5–2 dias)**?
- [ ] Na Opção A, queremos também uma **"Chave de recuperação permanente"** (caso o aluno perca o primeiro celular) ou só o pareamento temporário de 5 min entre dispositivos ativos?

---

## 2. Redução de Poluição Visual no PWA (Feedback dos Mentores)

### 2.1. Skills Públicas Recomendadas para Otimização de UX/UI (Ecossistema `skills.sh`)

Podemos instalar e usar diretamente no repositório para auditorias padronizadas e objetivas (com saída `arquivo:linha`):

1. **Vercel — `web-design-guidelines`** (`vercel-labs/agent-skills`):
   - **Instalação:** `npx skills add vercel-labs/agent-skills --skill web-design-guidelines`
   - **O que faz:** audita o frontend contra +100 regras de acessibilidade (WCAG), hierarquia visual, densidade de informação, estados de foco/formulário e redução de chrome desnecessário.
2. **Anthropic — `frontend-design`** (`anthropics/skills`):
   - **O que faz:** guia estrutural para eliminar estética genérica de IA ("caixas dentro de caixas", excesso de badges decorativos, textos explicativos redundantes) e reforçar respiro intencional e clareza tipográfica.

### 2.2. Auditoria Concreta — Top 7 Focos de Poluição Visual no PWA Atual

*(Auditoria realizada pelo agente `frontend` combinando `docs/DESIGN.md` — princípio de Calma Cognitiva — com as diretrizes da Vercel e da Anthropic.)*

| # | Foco de Poluição Visual | Onde no Código | Problema (Mobile & Desktop) | Solução Proposta (Limpa e Rápida) |
| :-: | :--- | :--- | :--- | :--- |
| **1** | **Topo da Rotina com 5 faixas empilhadas + "Janelas livres" ligado por padrão** | [dashboard-view.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/dashboard-view.tsx#L236), [L711-L984](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/dashboard-view.tsx#L711-L984), [L1173-L1185](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/dashboard-view.tsx#L1173-L1185) | No mobile são ~450px de controles antes do 1º compromisso; `showFreeWindows=true` cria dezenas de blocos tracejados `+ Agendar`, e o card de sono protegido se repete **7 vezes** na Semana. | Consolidar topo em **2 linhas** (mover `Atualizar`, `Exportar .ics` e toggle de janelas para menu `⋮`); remover os 2 badges genéricos de contagem; iniciar `showFreeWindows=false` na Semana (deixar `true` só em **Hoje**); exibir sono protegido **1 única vez** na Semana (cabeçalho/rodapé discreto). |
| **2** | **Proliferação de badges nos cards de agenda (20–30 simultâneos)** | [slot-card.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/slot-card.tsx#L95-L276), [dashboard-view.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/dashboard-view.tsx#L1093-L1119) | Todo item exibe ícone + horário + duração + até 2 badges (`Fixo` + `Conflito`) + 3ª linha repetindo categoria; cards de proposta repetem a frase *"Pendente de confirmação..."* em cada bloco. *(Também atualizar link da `L270` de `/onboarding` para `/ajustes`.)* | Exibir badges **apenas para exceções/atenção** (`Conflito`, `Proposta`, `Realizado`), removendo `Fixo` (barra lateral `4px` já comunica); ocultar 3ª linha quando redundante; remover frase repetitiva de cada bloco proposto; na Semana mostrar badge de carga só para `Intensa`/`Sobrecarga`. |
| **3** | **Topo do Chat com botões e contadores duplicados** | [chat-documents.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/chat/chat-documents.tsx#L494-L651), [chat-panel.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/chat/chat-panel.tsx#L682-L769) | Contador de arquivos aparece 2x (`Meus Arquivos (N)` e `Arquivos (N/10)`); botões `Enviar`/`Áudio` criam 2ª linha no topo; 2 linhas fixas de status abaixo (`Agenda sincronizada...` + `X metas conectadas`). | Mover ícones `Paperclip` (Enviar) e `Mic` (Áudio) para **dentro da barra do input** (padrão nativo de chat); topo em **1 linha única** (`Acervo Demo \| Meus Arquivos (N)` + `Gerenciar`); enxugar linhas fixas de status e mostrar contador de caracteres só acima de 80% do limite. |
| **4** | **Painel de Metas nasce com formulário aberto + estado vazio juntos** | [goals-panel.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/goals-panel.tsx#L69), [L130-L314](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/goals-panel.tsx#L130-L314) | `useState(goals.length === 0)` abre formulário de 5 campos junto com descrição longa, caixa tracejada de vazio e rótulo longo *"Adicionar imprevisto e rebalancear"*. | Iniciar `showForm = false` (abre sob demanda em `+ Nova demanda`); reduzir descrição para 1 linha; ocultar caixa vazia enquanto o formulário estiver aberto; encurtar botão para *"Registrar imprevisto"*. |
| **5** | **Alertas duplicados em Propostas, Conflitos e Abstenção** | [dashboard-view.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/dashboard-view.tsx#L549-L861), [proposal-review-panel.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/proposal-review-panel.tsx), [chat-panel.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/chat/chat-panel.tsx#L216-L315) | Banner `warning` acima do `ProposalReviewPanel` repete a mesma mensagem; na abstenção simples, o accordion amarelo de lacunas repete o motivo do card acima. | Não disparar banner extra quando `ProposalReviewPanel` abrir; colapsar *"evitar dias"* e *"blocos preservados"* em `<details>`; em `input_conflicts` mostrar resumo + `"Ver N detalhes"`; omitir accordion duplicado quando a única lacuna for o threshold pré-LLM. |
| **6** | **Tela de Ajustes com 3 cards e borda dentro de borda** | [settings-view.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/settings/settings-view.tsx#L223-L388), [step-wellbeing.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/onboarding/step-wellbeing.tsx#L73-L112) | Card 2 (`Rotina e sessão`) duplica navegação para `/`; `<fieldset>` com borda dentro do Card 1 gera ruído visual de caixas aninhadas. | Consolidar em **2 cards limpos** (*Sono e ritmo* + *Sessão e privacidade*); usar `Separator` fino `1px` em vez de `<fieldset>` com borda; encaixar aqui também o botão *Conectar outro dispositivo* se a frente multiplataforma for aprovada. |
| **7** | **Visão Mês com 3 micro-badges comprimidos (`3`, `+2`, `P`)** | [dashboard-view.tsx](file:///C:/Users/User/Desktop/projeto%20challenge%202/Challenge-2---Assistente-de-rotina-universitaria-/frontend/src/components/features/routine/dashboard-view.tsx#L1314-L1374) | Em `375px`, 3 badges por célula poluem o calendário e a sigla `P` depende de `title` (hover inacessível no toque). | Trocar por pontos semânticos discretos (`size-1.5 rounded-full`: compromisso, prazo, conflito) + legenda de 1 linha no rodapé do calendário. |

### 2.3. Roadmap Sugerido de Limpeza Visual (~1,5 a 2 dias, sem tocar no backend)

| Task | Escopo | Esforço |
| :--- | :--- | :---: |
| **UX-01** | Topo 2 linhas + menu `⋮`, `showFreeWindows=false` na Semana, sono único na Semana, dots + legenda no Mês (`dashboard-view.tsx`) | 3–4 h |
| **UX-02** | Limpeza de badges/textos repetitivos em `slot-card.tsx` (+ link `/ajustes`) e progressive disclosure em `goals-panel.tsx` | 2–3 h |
| **UX-03** | Composer de chat com anexo/áudio integrados (`chat-documents.tsx`), topo 1 linha e abstenção mais enxuta (`chat-panel.tsx`) | 3–4 h |
| **UX-04** | Revisão de propostas sem banner duplicado (`proposal-review-panel.tsx`) + Ajustes consolidado em 2 cards (`settings-view.tsx`) | 2–3 h |
| **UX-05** | QA mobile (`360×800`) + desktop (`1440×900`) com Playwright + `lint` / `tsc` / `next build` | 1,5–2 h |

---

## 3. Roteiro Sugerido para o QA Externo (Amigo de Outro Grupo)

Para aproveitar ao máximo o teste do QA antes da nossa próxima sessão, peça para ele testar no celular real (`https://vezo-iota.vercel.app/`, lembrando de atualizar a revisão do `vezo-api` no Azure antes!):

1. **Bloqueio LGPD:** tentar navegar sem aceitar o termo, tentar voltar para `/onboarding` depois de configurar, testar **Ajustes → Revogar consentimento e apagar meus dados**.
2. **Persistência:** configurar rotina, fechar completamente o navegador/PWA, esperar alguns minutos e abrir de novo (confirmar se os compromissos continuam lá — lembrar que a sobrevivência ao scale-to-zero depende do Azure Files montado em `/data`).
3. **Uploads adversariais no Chat:** tentar subir uma foto aleatória sem texto (ex.: foto do ambiente/pet), gravar um áudio em silêncio de 2s, tentar subir um PDF grande (> 4 MB ou > 25 páginas), e depois subir um print real de grade/edital e extrair para agenda + remover o arquivo.
4. **Conforto visual e horários no celular:** cadastrar aula `08:00–09:50` com o novo seletor de horário e anotar onde a tela pareceu "cheia demais" ou confusa.

### Anotações do QA *(preencher antes da próxima sessão)*
- **Bugs encontrados:**
  - *(adicionar aqui)*
- **Pontos de poluição visual / confusão percebidos pelo QA:**
  - *(adicionar aqui)*
- **Decisão pós-revisão:**
  - Multiplataforma: `[ ] Opção A (QR + Código)` · `[ ] Opção B (Conta leve)` · `[ ] Adiar pós-MVP`
  - Limpeza visual: `[ ] Instalar skills.sh + executar UX-01..UX-05` · `[ ] Executar apenas prioridades específicas`
