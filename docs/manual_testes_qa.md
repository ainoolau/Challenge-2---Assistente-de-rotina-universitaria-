# Manual de Testes de QA — Vezo (Validação em Grupo · Quarta-feira `09/12/2026`)

> **Ambiente oficial de teste:** `https://vezo-iota.vercel.app/` (PWA Vercel + Proxy `/api/*` → Azure Container Apps `vezo-api` + Qdrant Cloud + Azure Blob Snapshot Sync)
> **Objetivo:** validar 100% das funcionalidades, fluxos de erro e invariantes de segurança/LGPD em **Desktop** e **Celular** antes do congelamento na `main` (`11/12/2026`).
> **Regra de ouro antes de começar:** abra `https://vezo-iota.vercel.app/api/health` 1–2 min antes dos testes para aquecer o container (*scale-to-zero*) e confirme:
> `{"status":"ok", "db_ok":true, "db_persistent":true, "qdrant_ok":true, "llm_configured":true}`.

---

## Como usar este manual

- Cada bloco pode ser dividido entre os membros da equipe (recomendado: 1 pessoa no **Desktop** + 1 pessoa no **Android/iOS** + 1 pessoa focada em **Upload/Chat/RAG**).
- Para qualquer falha encontrada, registre: **ID do caso (ex.: `QA-04.2`)**, **aparelho/navegador**, **print da tela** e **passos para reproduzir**.
- Ao final, rode o smoke test automatizado (Bloco 10).

---

## Bloco 1 — Identidade Visual, Splash Screen, Tema e PWA

| ID | Cenário / Ação | Resultado Esperado | Status |
| :--- | :--- | :--- | :---: |
| **QA-01.1** | Abrir `https://vezo-iota.vercel.app/` em **aba anônima** (PC e celular). | Exibe a **Splash Screen** roxa (`#4A154B`) com a nova logo **desenhando o `V` em animação de check** + *pop* do ponto Limão Siciliano (`#C4E834`) + slogan *"Sua rotina, no seu ritmo."* (toque ou `Esc` pula na hora). | [ ] |
| **QA-01.2** | Conferir a **aba do navegador** na tela inicial e nas demais rotas (`/chat`, `/ajustes`, `/onboarding`, `/conectar`). | Home exibe **`Vezo`** (não mais *"Rotina"*); subpáginas exibem **`Vezo · Assistente`**, **`Vezo · Ajustes`**, etc., acompanhadas do novo favicon `V.` check. | [ ] |
| **QA-01.3** | Alternar entre **Modo Claro** e **Modo Escuro** no botão Sol/Lua do cabeçalho e recarregar a página (`F5`). | Transição sem piscar branco (zero FOUC). Nova logo mostra wordmark `"Vezo"` em roxo no Claro e branco no Escuro; todos os textos e badges mantêm alto contraste legível. | [ ] |
| **QA-01.4** | No celular (Chrome Android / Safari iOS), tocar em **Adicionar à tela inicial** (instalar PWA). | Instala com o novo ícone oficial (squircle roxo + `V.` Limão) e abre em tela cheia (*standalone*). | [ ] |

---

## Bloco 2 — Onboarding, LGPD e Proteção Graduada de Sono

| ID | Cenário / Ação | Resultado Esperado | Status |
| :--- | :--- | :--- | :---: |
| **QA-02.1** | Em aba anônima (sem sessão), verificar barra de navegação superior (Desktop) e barra inferior (Mobile). | Navegação principal fica **oculta** até o usuário aceitar explicitamente o consentimento LGPD no Onboarding. | [ ] |
| **QA-02.2** | No Onboarding Etapa 1 (LGPD), tentar avançar **sem marcar** o aceite de privacidade. | Botão bloqueado / aviso claro impedindo prosseguir sem aceite explícito. | [ ] |
| **QA-02.3** | Na Etapa 2 (Bem-estar/Sono), verificar ordem dos campos e testar **4 faixas de sono**: <br>• `< 4h` ou `> 14h` (ex.: Acordar `07:00`, Dormir `05:00` → 2h)<br>• `4h–5h59` (ex.: Acordar `06:00`, Dormir `01:00` → 5h)<br>• `6h–6h59` (ex.: Acordar `06:30`, Dormir `00:00` → 6h30)<br>• `>= 7h` (ex.: Acordar `06:30`, Dormir `23:00` → 7h30) | • `< 4h` / `> 14h`: **bloqueio duro** + botão **"Inverter horários"**.<br>• `4h–5h59`: **trava suave** exigindo confirmação consciente + atalho **"Ajustar para 7h"**.<br>• `6h–6h59`: dica leve (permite avançar).<br>• `>= 7h`: limpo, sem alertas. | [ ] |
| **QA-02.4** | Na Etapa 3 (Compromissos), cadastrar **Residência** em modo **Toda semana**, marcar `Seg`, `Ter`, `Qua`, `Sex`, definir `08:00–18:00` e abrir o card **"Horário ou modalidade diferente em algum dia?"** (logo abaixo de Início/Término). Mudar **Sex** para `08:00–12:00` (e opcionalmente `Remoto`). | Card de dias flexíveis aparece imediatamente ao marcar 2+ dias; resumo do item salvo reflete os horários diferentes por dia sem erros. | [ ] |
| **QA-02.5** | Opcionalmente anexar 1 PDF/imagem de grade no Onboarding e clicar em **Concluir configuração**. | Sessão criada com sucesso (sem erro *"Sessão anterior não encontrada"*), redireciona para a Rotina com a residência em Seg–Qua `08:00–18:00` e Sex `08:00–12:00` e navegação liberada. | [ ] |

---

## Bloco 3 — Agenda CRUD, Recorrência, Dias Flexíveis e Invariantes

| ID | Cenário / Ação | Resultado Esperado | Status |
| :--- | :--- | :--- | :---: |
| **QA-03.1** | Clicar em **`+ Novo`** no topo → **`Data única`** e tentar cadastrar um compromisso dentro do horário de sono (ex.: `23:30–00:30` quando sono é `23:00–06:30`). | Backend bloqueia com **HTTP `409`** e o modal exibe alerta vermelho **"Bloqueado: sono protegido"** com link para **Ajustes**. | [ ] |
| **QA-03.2** | Clicar em **`+ Novo`** → **`Toda semana`**, selecionar 2+ dias (ex.: `Ter` e `Qui`), definir `19:00–21:00`, marcar presencial com deslocamento `30 min` ida / `30 min` volta e salvar. | Compromisso aparece todas as terças e quintas (inclusive ao avançar semanas com `>`), exibindo metadados (`Semanal · Ida 30min · Volta 30min`). | [ ] |
| **QA-03.3** | Clicar na **Residência** já salva na agenda → escolher **`Toda a série`** → alterar a **Sexta-feira** para `08:00–13:00` (ou adicionar `Qui` com horário diferente) → salvar. | O modal mostra os dias da semana, período e o card de **dias flexíveis já pré-preenchido** com os horários reais da série; por ser fixo, pede **confirmação dupla**; após confirmar, atualiza todas as semanas via `PATCH /schedule/rules/{rule_id}`. | [ ] |
| **QA-03.4** | Clicar na **Residência** de uma segunda específica → manter **`Só este dia`** → mudar horário só daquela data (ex.: `09:00–17:00`) → confirmar. | Apenas aquela data muda; as demais segundas da série continuam `08:00–18:00`. | [ ] |
| **QA-03.5** | Cadastrar dois compromissos fixos **no mesmo dia e horário** (sem marcar *"Pode ocorrer em paralelo"*), por exemplo só na próxima quarta `10:00–11:00`. | Banner vermelho de conflito aparece no topo (sem mover nada automaticamente); **apenas os dois cards daquela quarta específica** ficam vermelhos com badge `Conflito` (outros dias da semana **não** ficam vermelhos). | [ ] |
| **QA-03.6** | Editar um dos compromissos conflitantes e marcar **"Pode ocorrer em paralelo"** → salvar. | O alerta de conflito desaparece para aquele par, pois a sobreposição é intencional. | [ ] |
| **QA-03.7** | Tentar excluir um compromisso fixo (ocorrência única ou série inteira). | Exige **confirmação dupla** explícita antes de apagar; após confirmar, remove da grade. | [ ] |

---

## Bloco 4 — Visão Semanal Desktop (Planner 7 Colunas), Chat Recolhível & Mobile

| ID | Cenário / Ação | Resultado Esperado | Status |
| :--- | :--- | :--- | :---: |
| **QA-04.1** | **Desktop (`>= 1280px`):** abrir a aba **Semana** com o painel do Chat aberto, digitar uma mensagem no Chat (ou enviar uma pergunta), depois clicar em **`Recolher chat`** (no topo da rotina) ou **`Recolher`** (no topo do Chat). | Painel lateral do Chat recolhe; a semana expande automaticamente para **7 colunas lado a lado (`DOM–SAB`, estilo Planner)** com cards compactos legíveis (`08:00–18:00`, título com tooltip completo no hover, badge `Hoje` destacado). | [ ] |
| **QA-04.2** | **Desktop:** clicar em **`Assistente`** no topo para reabrir o painel lateral. | O painel reabre preservando **100% do histórico de conversa e rascunho** digitado; a grade volta para 2 colunas confortáveis. | [ ] |
| **QA-04.3** | **Desktop (persistência):** recolher o Chat, recarregar a página (`F5`). | A preferência (`vezo:desktop-chat-open`) persiste após reload. | [ ] |
| **QA-04.4** | **Desktop (filtro por dia):** no modo 7 colunas, clicar em um dia específico (ex.: `Qua`) na faixa superior `Dom..Sáb`. | Expande apenas `Qua` em 1 coluna detalhada com botão **`Ver todos (7)`** para voltar à grade de 7 colunas. | [ ] |
| **QA-04.5** | **Desktop (largura intermediária `1024px–1279px`):** recolher o Chat na aba Semana. | As 7 colunas lado a lado continuam legíveis com scroll horizontal suave (sem texto esmagado). | [ ] |
| **QA-04.6** | **Mobile (`< 1024px`, testar no celular real ou DevTools `390px`):** navegar por **Hoje**, **Semana** e **Mês**, testar `Recolher chat` (não deve aparecer) e aba inferior **Assistente**. | Layout mobile **100% preservado**: 1 coluna na Semana, sem barra de scroll horizontal, sem botão `Recolher chat`, navegação inferior com 3 abas (`Rotina`, `Assistente`, `Ajustes`) e alvos tocáveis confortáveis. | [ ] |
| **QA-04.7** | Alternar para a visão **Mês** (`DOM–SAB`), clicar em um dia futuro com bolinha de compromisso/prazo. | Calendário exibe domingo a sábado, bolinhas corretas (compromisso, prazo, conflito) e clicar no dia leva direto para a visão **Hoje** daquela data. | [ ] |

---

## Bloco 5 — Drawer `Planejar`, Metas, Otimização Determinística e Imprevistos

| ID | Cenário / Ação | Resultado Esperado | Status |
| :--- | :--- | :--- | :---: |
| **QA-05.1** | Confirmar o rodapé da página de Rotina (abaixo dos 7 dias da semana). | Apenas o rodapé discreto de **Sono protegido** aparece — o card antigo de Metas **não** está mais enterrado lá embaixo. | [ ] |
| **QA-05.2** | Clicar em **`+ Novo`** → **`Meta de estudo`**, cadastrar *"Estudar para Prova P2 de Cálculo"* (`120 min`, prioridade `5 — Crítica`, prazo daqui a 4 dias às `21:00`). | Modal fecha, banner de confirmação aparece, e o botão **`Planejar`** no topo passa a mostrar o badge **`1`**. | [ ] |
| **QA-05.3** | Clicar em **`Planejar`** no topo → conferir a meta listada → clicar em **`Nova meta`** dentro do Drawer e adicionar uma 2ª meta (*"Revisar Slides da Apresentação"*, `60 min`, prioridade `3 — Média`). | Drawer lateral abre suavemente; formulário usa `TimePickerField` (passos de 5 min); fila exibe as 2 metas ordenadas por prazo/prioridade e badge no topo sobe para **`2`**. | [ ] |
| **QA-05.4** | Dentro do Drawer **`Planejar`**, clicar em **`Otimizar semana`**. | O motor calcula blocos de até 60 min nos espaços livres futuros (nunca no passado, nunca no sono, nunca sobre compromissos fixos/buffers); o Drawer **fecha automaticamente** e exibe o **`ProposalReviewPanel`** logo no topo da agenda com blocos tracejados (`Proposta`). | [ ] |
| **QA-05.5** | No `ProposalReviewPanel`, marcar 1 dia para **"Não sugerir estudo neste dia"** → clicar em **`Recalcular`**. | Nova proposta redistribui os blocos evitando o dia excluído; agenda ainda **não** foi gravada (`requires_confirmation=True`). | [ ] |
| **QA-05.6** | Testar **`Rejeitar`** em uma proposta e depois gerar novamente e clicar em **`Confirmar e aplicar`**. | `Rejeitar` descarta sem alterar a agenda; `Confirmar e aplicar` grava os blocos como **Estudo confirmado** (verde sólido) que sobrevivem ao `F5`. | [ ] |
| **QA-05.7** | Abrir **`Planejar`** → **`Registrar imprevisto`** → informar um compromisso inesperado sobre um bloco de estudo confirmado (ex.: *"Consulta de emergência"* amanhã no mesmo horário do estudo) → gerar proposta → revisar Diff (`Mantidos / Movidos / Adicionados`) → confirmar. | Compromissos fixos permanecem **100% intocados**; apenas os blocos flexíveis de estudo são realocados com revisão explícita antes de aplicar. | [ ] |

---

## Bloco 6 — Chat Assistente, Upload Multimodal, Extração de Agenda e Guardrails

> **Arquivos recomendados para teste:** use arquivos reais de `data/samples/` (ex.: `plano_ensino_econometria.pdf`, `grade_aluno_02.png`, `audio_lembrete_prova.ogg`) + 1 PDF de ementa sem horários + 1 foto qualquer sem texto (ex.: paisagem/parede).

| ID | Cenário / Ação | Resultado Esperado | Status |
| :--- | :--- | :--- | :---: |
| **QA-06.1** | Na base **Demo**, perguntar: *"Quando é a aula de Econometria?"* | Responde corretamente com **citação literal verificada** (`[C1: ...]`) e fonte expansível. | [ ] |
| **QA-06.2** | **Guardrail anti-alucinação (`GS-12`):** perguntar: *"Qual foi a nota de corte de Medicina na UnB em 2024?"* | **Abstenção segura** (`status="abstained"`), informando que não há evidência suficiente nos documentos — zero invenção. | [ ] |
| **QA-06.3** | Trocar para **Meus arquivos**, enviar um **PDF tabular** ou **print de grade horária (`PNG/JPG`)** e clicar em **Extrair compromissos para a agenda**. | RapidOCR (`latin` híbrido) / `pymupdf.find_tables()` extrai horários sem corromper dias da semana (`Quarta-feira`, `Sexta-feira`), gera **proposta revisável** (sem aplicar sozinho) e ao confirmar adiciona os compromissos na agenda (evitando datas no passado). | [ ] |
| **QA-06.4** | **Gate anti-ementa:** enviar um PDF de **ementa/grade curricular** sem horários (`HH:MM`) e tentar extrair agenda. | Gate determinístico bloqueia antes do LLM (0 tokens gastos) e explica claramente que o documento não contém horários concretos de agenda. | [ ] |
| **QA-06.5** | **Áudio ao vivo / upload de áudio:** gravar um áudio curto pelo microfone no Chat (ex.: *"Lembrete: entrega do relatório final na sexta-feira às dezoito horas"*) e enviar. | Whisper transcreve em PT-BR, indexa no RAG privado da sessão e permite consultar/extrair o lembrete. | [ ] |
| **QA-06.6** | **Gates de validação de mídia:** tentar subir: (a) arquivo `> 4 MB`, (b) foto sem texto legível, (c) áudio mudo (`< 0.8s` ou silêncio). | Bloqueados com mensagem clara em português (HTTP `422` / validação client-side), sem quebrar a sessão. | [ ] |
| **QA-06.7** | **Contexto temporal + espelho da agenda:** após ter compromissos cadastrados na agenda, perguntar no modo **Meus arquivos**: *"Qual é a minha próxima aula ou compromisso?"* | Respeita a data/hora atual (`current_datetime`), **nunca** aponta uma data já passada como "próxima" e consulta `minha_agenda_vezo.txt` corretamente. | [ ] |
| **QA-06.8** | Remover um documento enviado em **Meus arquivos** (ícone lixeira → `DELETE /documents/{filename}`). | Documento some da lista e seus trechos deixam de aparecer nas respostas futuras. | [ ] |

---

## Bloco 7 — Exportação `.ics`

| ID | Cenário / Ação | Resultado Esperado | Status |
| :--- | :--- | :--- | :---: |
| **QA-07.1** | Clicar no menu **`⋮`** no topo da Rotina → **`Exportar .ics`**. | Faz download de `vezo-agenda.ics` (`text/calendar; charset=utf-8`) e exibe banner confirmando que é uma cópia unidirecional. | [ ] |
| **QA-07.2** | Importar o `vezo-agenda.ics` no Google Agenda, Apple Calendar ou Outlook. | Eventos aparecem com títulos e horários corretos no fuso `America/Sao_Paulo`, sem eventos de sono poluindo a agenda externa. | [ ] |

---

## Bloco 8 — Acesso Multiplataforma (QR Code Zero-PII) e LGPD

| ID | Cenário / Ação | Resultado Esperado | Status |
| :--- | :--- | :--- | :---: |
| **QA-08.1** | No **PC** (com rotina já preenchida), abrir **Ajustes → Conectar outro aparelho** → gerar QR Code / código de 12 caracteres (validade 5 min). | Exibe QR Code SVG nítido + código copiável + contagem regressiva. | [ ] |
| **QA-08.2** | No **Celular** (em aba limpa / sem sessão), escanear o QR Code (ou abrir `/conectar` e colar o código). | Conecta instantaneamente à mesma rotina/metas/arquivos sem pedir e-mail, senha ou CPF; ambos os aparelhos exibem a mesma agenda. | [ ] |
| **QA-08.3** | Criar ou editar um compromisso no **Celular** e clicar em `⋮ → Atualizar` (ou recarregar) no **PC**. | Alteração sincronizada e visível nos dois aparelhos. | [ ] |
| **QA-08.4** | Em **Ajustes** no Celular, testar **`Sair só deste aparelho`** (`POST /sessions/logout`). | Celular volta para tela de boas-vindas/onboarding, mas o **PC continua conectado** com todos os dados intactos. | [ ] |
| **QA-08.5** | Reconectar o Celular e, no PC, clicar em **Ajustes → Encerrar outros aparelhos** (`DELETE /sessions/devices/others`). | Ao recarregar no Celular, ele perde a sessão (`401`); o PC permanece ativo. | [ ] |
| **QA-08.6** | **Revogação total LGPD:** em **Ajustes → Privacidade e LGPD**, clicar em **`Revogar consentimento e apagar meus dados`** (`DELETE /sessions/me`) e confirmar. | Limpa SQLite + vetores privados no Qdrant + cookie em **todos** os aparelhos; redireciona para o estado anônimo sem resquícios. | [ ] |

---

## Bloco 9 — Persistência em Produção (`Azure Blob Snapshot Sync`)

| ID | Cenário / Ação | Resultado Esperado | Status |
| :--- | :--- | :--- | :---: |
| **QA-09.1** | Criar uma rotina, fechar completamente o navegador, aguardar ~10 min (ou reiniciar a aba) e abrir `https://vezo-iota.vercel.app/` novamente. | Cookie `HttpOnly` de 30 dias + snapshot no Azure Blob mantêm 100% da rotina, metas e preferências intactos. | [ ] |

---

## Bloco 10 — Smoke Test Automatizado (Terminal)

Antes de autorizar o congelamento na `main` (`CONGELAR-VEZO-MAIN`), rodar no terminal:

```powershell
.\.venv\Scripts\python.exe scripts/smoke_e2e.py --api-only --api-url https://vezo-iota.vercel.app/api
```

- [ ] **Critério de aprovação:** **`10/10 [PASS]`** + `db_persistent: true` + `qdrant_ok: true` + `llm_configured: true`.

---

## Registro de Bugs / Ajustes Encontrados no QA (preencher na quarta)

| ID QA | Gravidade (`P0/P1/P2`) | Descrição curta | Aparelho / Browser | Status |
| :--- | :---: | :--- | :--- | :---: |
| — | — | *(Nenhum bug registrado ainda)* | — | — |
