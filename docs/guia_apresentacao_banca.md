# Guia Completo da Apresentação Final & Preparação da Banca — Vezo (`14/12/2026`)

> **Entrega dos slides:** Sexta-feira `11/12/2026` (congelamento do MVP na `main`)
> **Apresentação para a banca:** Segunda-feira `14/12/2026`
> **Objetivo deste guia:** fornecer à equipe (1) diagnóstico do deck atual (`vezo_pitch.pdf`), (2) especificação pronta para regenerar/polir o deck com a skill [`zarazhangrui/frontend-slides`](https://github.com/zarazhangrui/frontend-slides), (3) roteiro do vídeo demo para a Mahiaara embutir, (4) roteiro falado da apresentação e (5) guia completo de perguntas e respostas da banca.

---

## 1. Diagnóstico do `vezo_pitch.pdf` Atual (O que CORRIGIR antes de sexta)

A inspeção visual das 10 páginas atuais de `vezo_pitch.pdf` revelou **2 grupos de problemas críticos** que precisam ser corrigidos antes da entrega:

### A) Problemas de Layout / Exportação Visual
1. **Slide 1 (Capa):** usa tipografia genérica `vezo.` sem a **Nova Logo Oficial** (squircle `#4A154B` + `V.` check em Limão Siciliano `#C4E834`).
2. **Slide 3 (`Uma agenda que considera a vida real`):** a simulação de agenda virou texto corrido sem visual de produto (e ainda lista `06:00–07:00` *depois* de `13:40–14:40`). Substituir por **print real limpo do Vezo** (ou mockup fiel com blocos coloridos: fixo roxo, proposta tracejada limão, sono hachurado).
3. **Slide 6 (`Do pedido à resposta`) e Slide 8 (`Como um arquivo apoia uma resposta`):** contêm apenas 4 tópicos curtos à esquerda com ~75% do slide vazio — precisam de **diagramas visuais limpos** (fluxo em caixas/setas).
4. **Slide 7 (`Tecnologia com propósito`):** a tabela **quebrou na exportação** (parte do conteúdo pulou para a coluna direita ao lado do título, sem cabeçalho nem alinhamento).

### B) Conteúdo Técnico Desatualizado (o MVP real está MUITO mais forte do que o deck diz!)
1. **Slide 9 (`O que ainda requer atenção`) diz:** *"Cookie de sessão dificulta acesso entre aparelhos."* → **INCORRETO HOJE!** O Vezo já entrega **Acesso Multiplataforma Zero-PII via QR Code + código curto de 5 min (`/conectar`)**, com logout individual e revogação global LGPD.
2. **Slide 10 (`Próximos passos`) diz:** *"Validar: testar documentos e chat com infraestrutura configurada"* e *"Integrar: evoluir acesso em múltiplos aparelhos."* → **JÁ ENTREGUE EM PRODUÇÃO!** Hoje o Vezo roda 100% ao vivo em **Vercel + Azure Container Apps + Qdrant Cloud + Azure Blob Snapshot Sync** (`10/10 PASS`).
3. **Ausência total dos resultados quantitativos de IA** (o ponto mais avaliado na banca da Residência em IA!):
   - Benchmark LLM Zero-Shot vs. Naive RAG vs. Guardrail RAG vs. **Chunking Estrutural + Cross-Encoder Reranker (`Hit@1 = 90,9%`, `MRR = 0,9318`, `Hit@5 = 100%`, `GS-12` 100% bloqueada com `0` chamadas LLM)**.
   - Upgrade **PyMuPDF `find_tables()` + RapidOCR `latin` híbrido local** (`+15%` acentos PT-BR, `0` dias da semana corrompidos, `+18,2 pp Hit@1` no `EVAL_DATASET`, 100% LGPD local sem VLM em nuvem).
   - **Sistema Multiagentes (3 agentes Pydantic v2 + Motor Determinístico Python)** + `requires_confirmation = True`.
   - **Sem slide dedicado para o Vídeo Demo** (que a Mahiaara vai inserir na apresentação).

---

## 2. Instruções & Estrutura Pronta para `frontend-slides` (`12 Slides`)

Copie o bloco abaixo como **brief/prompt** ao rodar a skill `frontend-slides` para gerar a versão final polida, responsiva e exportável para PDF sem quebrar tabelas nem diagramas:

### Diretrizes Visuais Obrigatórias (Paleta 60-30-10 Oficial do Vezo)
- **Alternância editorial limpa:** Slides de Produto (1–6) em **Modo Claro** (`#F4F5F6` fundo, `#FFFFFF` cards, `#1C141D` texto, `#4A154B` títulos/ênfase, `#C4E834` selo de destaque/proposta com texto `#4A154B`); Slides de Engenharia & IA (7–11) em **Modo Escuro** (`#160D17` fundo, `#241626` cards, `#F4F5F6` texto, `#C4E834` destaques e KPIs); Slide 12 (Encerramento) em **Roxo Vibrante `#4A154B`** com logo oficial e QR Code para testar o PWA ao vivo!
- **Identidade visual:** usar o SVG oficial da logo ([vezo-favicon.svg](assets/vezo-favicon.svg) — squircle `#4A154B` + `V.` check `#C4E834`) + tipografia `Inter` (títulos Bold `tracking-tight`) e `JetBrains Mono` (apenas em métricas, horários e badges técnicos).
- **Anti-padrões proibidos:** nada de gradientes roxo-para-azul genéricos, nada de bolhas decorativas flutuantes, nada de paredes de texto (máximo 3–4 bullets curtos ou 1 diagrama/gráfico por slide).

### Mapa Slide a Slide (12 Slides · Tempo total alvo: `10–12 min` + perguntas)

| Slide | Tema | Visual / Layout Recomendado | Conteúdo Essencial (sem excesso de texto) |
| :---: | :--- | :--- | :--- |
| **01** | **Capa** (`Vezo.`) | Fundo `#F4F5F6`, logo SVG grande (`V.` check) + `"Vezo"` + tagline + selo *"Challenge 2 · Residência em IA (UnB / Eldorado / Softex)"* + QR Code discreto opcional. | *"Sua rotina, no seu ritmo."* · Assistente inteligente de rotina e consulta documental para universitários em multijornada. |
| **02** | **O Problema** (`Rotina fragmentada`) | 3 cards horizontais limpos com ícones sóbrios (Multijornada / Fontes Dispersas / Sobrecarga). | Aulas + estágio/residência + deslocamento disputam o mesmo tempo; regras e prazos ficam espalhados em PDFs, prints de grade e áudios; organizar tudo manualmente gera desgaste e risco de perda de prazos. |
| **03** | **A Solução** (`IA interpreta, código garante`) | Split 2 colunas: esquerda 3 princípios curtos; direita **print real do Vezo** (Visão Semanal Desktop 7 colunas estilo Planner + Mobile). | 1. **Proteção de sono e compromissos fixos** (motor determinístico Python).<br>2. **RAG multimodal com fontes literais** (PDF, imagem, áudio e gravação ao vivo).<br>3. **Controle humano total** (`requires_confirmation=True`: nada muda sem seu clique). |
| **04** | **Jornada do Estudante** (`Do caos à rotina em 4 passos`) | Linha horizontal de 4 etapas conectadas (`01 → 02 → 03 → 04`). | **1. Configurar** (LGPD + sono graduado + compromissos com dias flexíveis) → **2. Consultar & Importar** (upload/áudio + extração revisável) → **3. Planejar** (metas + `Otimizar semana` ou `Registrar imprevisto`) → **4. Confirmar & Sincronizar** (`.ics` + QR Code multiplataforma). |
| **05** | **Demonstração (Vídeo Demo — Mahiaara)** | **Slide limpo com moldura 16:9 central** para embutir o vídeo demo (~2m45s) + 4 tags discretas no rodapé do que o vídeo prova. | Tags: `PWA Desktop & Mobile` · `OCR & Áudio no Chat` · `Otimização com Confirmação` · `QR Code Multiplataforma`. *(Deixar espaço pronto para embutir o vídeo gravado!)* |
| **06** | **Arquitetura Ponta a Ponta** | Diagrama horizontal limpo em 4 blocos (PWA Next.js → FastAPI + SQLite/Blob Sync → Multiagentes + Motor Determinístico → Qdrant Cloud + Groq). | Mostra a **fronteira clara**: Frontend PWA na **Vercel** (proxy same-origin), Backend na **Azure Container Apps** (`Brazil South`, `2 vCPU / 4 GiB`), **Qdrant Cloud** (coleção demo + privada isolada por `user_id`) e **Azure Blob Snapshot Sync**. |
| **07** | **Stack & Decisões de Engenharia** | **Tabela HTML/CSS bem formatada** (5 linhas × 3 colunas: Camada / Escolha / Decisão de Engenharia) — corrigindo a tabela quebrada do PDF antigo! | • **PWA:** Next.js + Tailwind + shadcn/ui (tokens 60-30-10, 7 colunas Desktop + Mobile-first).<br>• **API & Dados:** FastAPI + Pydantic v2 + SQLite + Azure Blob Sync (zero custo, `Single` replica, `db_persistent=true`).<br>• **Extração Local (LGPD):** PyMuPDF `find_tables()` + RapidOCR `latin` ONNX + Whisper `tiny`.<br>• **RAG 2 Etapas:** MiniLM 384d + Qdrant + Cross-Encoder Reranker (`α=0,50`).<br>• **LLM & MLOps:** Groq (`gpt-oss-20b`, `tool_choice="none"`) + MLflow + CI 24 checks. |
| **08** | **Pipeline Multimodal & RAG Privado** | Fluxograma horizontal em 4 estágios com métricas abaixo: `01 Extrair (Local)` → `02 Sanitizar PII + Chunking Estrutural` → `03 Busca 2 Etapas` → `04 Gate Pré-LLM`. | • **Zero imagem enviada a VLM externo** (OCR + mascaramento PII rodam localmente antes do LLM).<br>• **Chunking Estrutural + Contextual Retrieval** respeitando `128 tokens` reais do MiniLM.<br>• **Isolamento LGPD:** `vezo_user_private` filtrado por `user_id` + espelho da agenda (`minha_agenda_vezo.txt`). |
| **09** | **Evidências Quantitativas (Benchmark IA)** | **4 KPI cards grandes em Limão Siciliano** + mini gráfico comparativo (Zero-Shot → Baseline → Chunking Estrutural → Cross-Encoder Reranker; ou inserir figura de `reports/figuras/`). | • **`90,9%` Hit@1** (+18,2 pp sobre baseline no Golden Set `GS-01..GS-12`)<br>• **`0,9318` MRR** (`Hit@5 = 100%`)<br>• **`100%` bloqueio fora de domínio (`GS-12`)** com **`0` chamadas LLM**<br>• **`+15%` acentos PT-BR & `0` dias corrompidos** na migração Tesseract → RapidOCR `latin` (`+18,2 pp Hit@1` no `EVAL_DATASET`). |
| **10** | **Sistema Multiagentes + Motor Determinístico** | Fluxo visual dos 3 agentes + caixa destacada `"Motor Python Determinístico"` embaixo. | `ResearchAgent` (Top-3 + gate `0.24`/`0.50` + citação literal verificada) → `AnalysisPlanningAgent` (síntese + `planning.py`/`recurrence.py`) → `ValidationAgent` (1º auditoria determinística em código; 2º auditoria semântica LLM; máx. 1 correção). **LLM nunca calcula horário nem escreve na agenda.** |
| **11** | **Segurança, LGPD & Confiabilidade** | 2 colunas equilibradas: **Garantias em Produção** (verde/limão) vs. **Limites Transparentes** (âmbar/neutro). | **Garantias:** Zero PII obrigatório (pareamento QR Code 60 bits / 5 min), revogação total `DELETE /sessions/me`, `requires_confirmation=True`, CI/CD com 24 checks e `smoke_e2e.py 10/10 PASS`.<br>**Limites reais (honestidade técnica):** transcrição Whisper `tiny` em ambientes muito ruidosos; *cold start* de ~15–25s no *scale-to-zero* gratuito; imagens muito caóticas (lousa à mão) ficam para fallback opcional Pós-MVP. |
| **12** | **Evolução Pós-MVP & Teste Agora** | Fundo Roxo `#4A154B`, esquerda 3 passos reais Pós-MVP; direita **QR Code grande para `https://vezo-iota.vercel.app/`** + link do **Portal MkDocs**. | **Pós-MVP:** 1. Busca Híbrida (Dense + BM25/Sparse + RRF para códigos exatos de disciplinas). 2. Sincronização bidirecional Google Calendar (OAuth). 3. Fallback opcional de VLM sob demanda (com ciência LGPD explícita).<br>**CTA:** *"Teste o Vezo agora no seu celular"* + URLs oficiais (PWA + Docs). |

---

## 3. Roteiro de Gravação do Vídeo Demo (para enviar à Mahiaara · `~2m45s`)

> **Dica de gravação:** grave em **1080p (1920×1080)**, janela limpa sem barra de favoritos, em `https://vezo-iota.vercel.app/` já aquecida (`/api/health` aberto antes). Faça sem pressa — cortes limpos valem mais que correria.

| Cena | Tempo | O que fazer na tela | Mensagem-chave (narração ou fala da equipe sobre o vídeo) |
| :---: | :---: | :--- | :--- |
| **1. Abertura & Onboarding** | `0:00–0:30` | Abrir em aba anônima → mostrar **Splash Screen animada** (check do `V`) → aceitar **LGPD** → mostrar **proteção de sono** (ex.: `06:30` / `23:00`) → cadastrar **Residência** com **dias flexíveis** (Seg–Qua `08:00–18:00`, Sex `08:00–12:00`). | *"Sem pedir e-mail nem CPF: o estudante aceita a LGPD, protege seu sono e cadastra rotinas reais com horários diferentes por dia."* |
| **2. Visão Semanal Planner & Dark Mode** | `0:30–0:55` | No Dashboard Desktop, clicar em **`Recolher chat`** → mostrar as **7 colunas lado a lado (`DOM–SAB`)** → alternar **Claro/Escuro** → clicar em **`Assistente`** para reabrir. | *"No computador, o aluno enxerga a semana inteira estilo Planner; no celular, o PWA se adapta para uso com uma mão."* |
| **3. Upload Multimodal & Extração Revisável** | `0:55–1:35` | No Chat (**Meus arquivos**), subir um **print de grade** ou **PDF de plano de ensino** → clicar em **Extrair compromissos** → mostrar a proposta revisável → **Confirmar** → ver aulas entrando na agenda. | *"Nosso OCR local (RapidOCR) e extrator tabular de PDF leem a grade sem enviar imagens a nuvens externas — e nada entra na agenda sem confirmação."* |
| **4. Chat com Citação + Abstenção Anti-Alucinação** | `1:35–2:05` | Fazer 1 pergunta real sobre o documento/agenda (*"Qual minha próxima aula?"* ou *"Quando é a prova?"*) mostrando **citação literal** + 1 pergunta fora de domínio (*"Qual foi a nota de corte de Medicina na UnB em 2024?"*) mostrando **abstenção segura**. | *"Quando há evidência, o Vezo cita a fonte exata respeitando a data atual. Quando não há, ele se abstém com zero chamadas ao LLM."* |
| **5. Planejar (Otimizar Semana) & Imprevisto** | `2:05–2:30` | Clicar em **`Planejar`** no topo → adicionar 1 meta (*"Estudar para P2"*, 2h, P5) → **`Otimizar semana`** → Drawer fecha e proposta tracejada aparece no topo → **`Confirmar e aplicar`**. | *"O motor determinístico encaixa blocos de estudo nos horários livres sem nunca invadir sono, aulas ou trabalho."* |
| **6. Multiplataforma QR Code & `.ics`** | `2:30–2:45` | Mostrar rapidinho **`⋮ → Exportar .ics`** e **Ajustes → Conectar outro aparelho (QR Code)** (e opcionalmente o celular sincronizado). | *"Tudo sincroniza entre PC e celular via QR Code sem PII e pode ser exportado em `.ics` para qualquer calendário."* |

---

## 4. Roteiro Falado da Apresentação (Para a Equipe no Dia `14/12/2026`)

> **Tempo total recomendado:** **10 a 12 minutos** (deixando folga para perguntas da banca).
> **Sugestão de divisão para 3 ou 4 apresentadores** (ajustável conforme quem for falar):
> - **Pessoa A (Produto & UX — Slides 1–4):** ~3 min
> - **Pessoa B (Demo / Vídeo — Slide 5):** ~3 min *(apresenta o vídeo narrando os destaques ao vivo ou roda o vídeo narrado e comenta 20s no final)*
> - **Pessoa C (Arquitetura, RAG & OCR — Slides 6–9):** ~3 min
> - **Pessoa D (Multiagentes, Segurança/LGPD & Encerramento — Slides 10–12):** ~2–3 min

### Falas-guia por Slide (curtas e naturais — NÃO ler o slide!)

- **Slide 1 (Capa · 20s):** *"Bom dia/boa tarde! Nós somos a equipe do Vezo — um assistente inteligente de rotina universitária feito para estudantes em multijornada: quem divide a semana entre faculdade, trabalho ou residência, deslocamentos e provas."*
- **Slide 2 (Problema · 45s):** *"O problema não é falta de aplicativos de calendário — é que a vida universitária está espalhada em PDFs de planos de ensino, prints de grade no WhatsApp e áudios de lembrete. E reorganizar tudo toda vez que surge uma prova ou imprevisto consome energia mental."*
- **Slide 3 (Solução · 50s):** *"O Vezo nasce com um princípio claro de engenharia: **a IA interpreta linguagem e documentos; o código determinístico garante regras de horário e descanso**. O estudante cadastra sua rotina, conversa com seus documentos e sempre decide antes de qualquer alteração entrar na agenda."*
- **Slide 4 (Jornada · 45s):** *"A jornada tem 4 passos simples: configurar sono protegido e compromissos (inclusive com horários flexíveis por dia), importar ou consultar documentos no chat, otimizar metas ou reagir a imprevistos no botão Planejar, e sincronizar entre PC e celular via QR Code ou exportar em `.ics`."*
- **Slide 5 (Vídeo Demo · 2m45s):** *"Em vez de só descrever, vamos mostrar o Vezo funcionando de ponta a ponta em produção — no ar hoje em Vercel + Azure."* *(Roda o vídeo gravado; ao terminar, reforça: "Tudo isso já está publicado e acessível pelo QR Code no final.")*
- **Slide 6 (Arquitetura · 50s):** *"Por baixo da interface, temos uma arquitetura limpa em 4 camadas rodando 100% em free tiers/Azure for Students: PWA Next.js na Vercel com proxy same-origin, API FastAPI na Azure Container Apps com 4 GiB de RAM, Qdrant Cloud separando a base demo da base privada de cada sessão, e persistência SQLite sincronizada em snapshots no Azure Blob."*
- **Slide 7 (Stack · 45s):** *"Cada escolha técnica teve um motivo concreto: escolhemos SQLite + Blob Sync porque o container escala a zero com custo praticamente nulo; trocamos Tesseract por RapidOCR local para ganhar precisão sem enviar imagens a nuvens; e usamos Pydantic v2 + motor Python para impedir qualquer erro matemático de calendário."*
- **Slide 8 (Pipeline Multimodal & RAG · 50s):** *"Quando o aluno sobe um PDF, imagem ou grava um áudio, toda a extração e o mascaramento de dados pessoais (LGPD) acontecem localmente no nosso servidor antes de qualquer contato com o LLM. Em seguida aplicamos chunking estrutural respeitando o limite real de 128 tokens do MiniLM e busca em duas etapas com isolamento estrito por sessão."*
- **Slide 9 (Evidências & Métricas · 1m00s):** *"Não ficamos no achismo — construímos um Golden Set de 12 perguntas multimodais (11 factuais + 1 fora de domínio) e medimos cada evolução. Com chunking estrutural + Cross-Encoder Reranker, o Hit@1 saltou de 72,7% para **90,9%**, o MRR chegou a **0,9318** e a pergunta fora de domínio foi **100% bloqueada com zero chamadas ao LLM**. Na migração para RapidOCR local, ganhamos +15% de acentos corretos, zeramos dias corrompidos e elevamos em +18,2 pontos percentuais o Hit@1 na suíte de avaliação."*
- **Slide 10 (Multiagentes + Motor Determinístico · 55s):** *"No chat, um orquestrador coordena 3 agentes com contratos Pydantic rígidos: o ResearchAgent recupera evidências e verifica citações literais; o AnalysisPlanningAgent sintetiza a resposta e aciona o motor Python de agenda; e o ValidationAgent faz auditoria em 2 níveis — primeiro checagem determinística em código e depois validação semântica. O LLM nunca calcula horários nem grava sozinho na agenda."*
- **Slide 11 (Segurança, LGPD & Limites · 45s):** *"Sobre confiabilidade e privacidade: o Vezo funciona com zero PII obrigatório — pareia PC e celular com QR Code temporário de 5 minutos e permite apagar todos os dados em um clique. E sendo transparentes sobre limites: áudios muito ruidosos ainda desafiam o Whisper tiny e o scale-to-zero gera um aquecimento inicial de ~20 segundos após inatividade."*
- **Slide 12 (Pós-MVP & Encerramento · 30s):** *"Como evolução pós-MVP já mapeamos busca híbrida Dense + BM25 para códigos exatos de disciplinas, sincronização bidirecional com Google Calendar e fallback opcional de VLM sob ciência do usuário. O Vezo está no ar — podem apontar a câmera para o QR Code e testar agora mesmo. Muito obrigado, ficamos abertos às perguntas!"*

### Checklist Operacional de 10 Minutos Antes da Banca (`14/12/2026`)
1. Abrir `https://vezo-iota.vercel.app/api/health` **2 minutos antes** de subir ao palco (aquece o container da Azure).
2. Confirmar que o vídeo demo está **embutido localmente** no arquivo da apresentação (não depender de YouTube/Wi-Fi).
3. Ter um celular já logado no Vezo (e o link do Portal MkDocs `https://ainoolau.github.io/Challenge-2---Assistente-de-rotina-universitaria-/` aberto em uma aba extra caso a banca peça detalhes de benchmark).
4. Se a banca pedir para testar ao vivo, usar o QR Code do Slide 12.

---

## 5. Guia de Perguntas & Respostas da Banca (FAQ Preparatório da Equipe)

> **Dica para quem responder:** responda em **20–40 segundos**, começando direto pela decisão e apoiando com 1 evidência concreta do projeto.

### A) IA, RAG, Benchmarks & Multiagentes

1. **Por que vocês NÃO fizeram Fine-Tuning nos embeddings?**
   > *"Nós testamos! Fizemos um experimento preliminar com Triplet Loss e medimos queda de retrieval em comparação ao modelo multilíngue pré-treinado, porque o gargalo real estava no fatiamento fixo de 500 caracteres (que quebrava tabelas e estourava o limite real de 128 tokens do MiniLM). Quando atacamos a causa raiz com **Chunking Estrutural + Contextual Retrieval + Cross-Encoder Reranker**, chegamos a `Hit@1 = 90,9%` e `MRR = 0,9318` sem risco de overfitting numa base pequena."*

2. **Como vocês evitam que o LLM alucine ou responda coisas fora da base?**
   > *"Em três camadas: (1) um **gate pré-LLM** baseado no score combinado de similaridade + Cross-Encoder (`0,24` com reranker / `0,50` no bi-encoder) — abaixo disso o sistema se abstém com **zero chamadas ao LLM** (`GS-12` 100% bloqueada); (2) verificação programática de **citações literais** no trecho recuperado; e (3) um **ValidationAgent** que audita primeiro invariantes em código Python e só depois faz checagem semântica, permitindo no máximo 1 rodada de correção antes de abster com segurança."*

3. **Por que combinar Cross-Encoder com cosseno (`α = 0,50`) em vez de usar só o Cross-Encoder?**
   > *"No nosso benchmark, o Cross-Encoder puro (`α = 1,0`) melhorou texto limpo, mas derrubou scores em transcrições ruidosas do Whisper `tiny` e inverteu a margem de segurança da pergunta fora de domínio (`GS-12`). A fusão convexa `0,50 * sigmoid(logit) + 0,50 * cosine` manteve `Hit@1 = 90,9%`, recuperou o desempenho em áudio e restabeleceu margem positiva limpa entre perguntas factuais e fora de domínio."*

4. **Por que usar 3 agentes em Python puro em vez de frameworks como LangGraph/CrewAI?**
   > *"Nosso fluxo tem fronteiras determinísticas rígidas (gate pré-LLM, motor de agenda, auditoria em código e teto estrito de 1 correção / 6 chamadas LLM para respeitar cota da Groq). Implementar o orquestrador diretamente em Python com **contratos Pydantic v2 (`extra='forbid'`)** eliminou abstrações opacas, facilitou testes determinísticos no CI sem rede e deixou cada etapa 100% rastreável em trace/MLflow."*

5. **Por que o LLM não calcula a agenda diretamente?**
   > *"LLMs erram aritmética de datas, dias da semana, fusos horários e transição de meia-noite/horário de verão — vimos isso na prática! Por isso separamos a fronteira: o LLM interpreta intenção e extrai regras compactas (ex.: 'segunda e quarta das 8h às 10h'), mas 100% da expansão de datas (`recurrence.py`), proteção de sono (`22h–06h`), buffers de deslocamento e detecção de conflitos roda em código Python determinístico (`planning.py`), com `requires_confirmation=True` sempre."*

6. **Como vocês lidam com prompt injection vindo de um PDF ou imagem maliciosa enviada pelo usuário?**
   > *"Os prompts dos 3 agentes tratam trechos de documentos e perguntas explicitamente como dados não confiáveis, todas as chamadas à Groq vão com `tool_choice='none'` (o LLM não pode invocar ferramentas nem alterar banco de dados), toda saída é validada por schema JSON estrito em Pydantic v2 e nenhuma mudança de agenda acontece sem confirmação explícita do usuário."*

7. **Qual a diferença entre o `gpt-oss-20b` na Groq e outros modelos? E o limite de cota (HTTP 429)?**
   > *"Escolhemos `openai/gpt-oss-20b` na Groq por latência baixa, saída JSON estruturada e custo zero no MVP, padronizando `max_completion_tokens=2048` (descobrimos que 512/1024 truncavam respostas com `reasoning_effort='low'`). Para evitar HTTP 429, aplicamos pacing configurável, separamos upload da extração de agenda, adicionamos gate determinístico anti-ementa e reduzimos ~70% dos tokens ao migrar a expansão de recorrência para Python."*

### B) Extração Multimodal, OCR & Privacidade (LGPD)

8. **Por que vocês migraram do Tesseract para RapidOCR e não usaram um VLM em nuvem (GPT-4o/Gemini Vision) para ler grades?**
   > *"Dois motivos fortes: **privacidade (LGPD)** e **custo/cota**. Com RapidOCR `latin` + reconstrução geométrica `(x, y)` rodando localmente no nosso container da Azure, a imagem bruta do aluno (que pode conter nome ou matrícula) nunca sai para terceiros — o texto é extraído e sanitizado localmente pelo `sanitizer.py` antes de qualquer envio ao LLM. Além disso, VLMs consomem muitos tokens de visão (agravando HTTP 429). No nosso spike A/B, o RapidOCR local deu `+15%` de acentos PT-BR, `0` dias da semana corrompidos e `+18,2 pp` de `Hit@1` usando apenas ~60 MB de RAM em repouso."*

9. **Como vocês garantem LGPD sem ter tela de login com e-mail e senha?**
   > *"Justamente por **minimização de dados (zero PII)**: não coletamos nome, e-mail, CPF nem matrícula. A sessão usa um token opaco em cookie `HttpOnly` + consentimento LGPD obrigatório antes de liberar o app. Cada usuário tem seu namespace isolado por `user_id` na coleção `vezo_user_private` do Qdrant, o pareamento entre PC e celular usa código efêmero de 60 bits com validade de 5 minutos, e o botão em Ajustes (`DELETE /sessions/me`) apaga tudo de uma vez (SQLite, vetores Qdrant e todos os aparelhos)."*

10. **O que impede o sistema de tentar extrair agenda de um PDF que é só uma ementa ou apostila?**
    > *"Implementamos um **gate determinístico pré-LLM (`has_concrete_schedule_signals`)** que exige sinais reais de calendário (pares dia/data + horários `HH:MM`), bloqueando ementas genéricas (que só têm carga horária tipo `60h` ou semestre `2026/2`) antes de gastar qualquer token no LLM."*

### C) Arquitetura, Banco de Dados, Infra & MLOps

11. **Por que usar SQLite em vez de PostgreSQL ou MySQL em produção?**
    > *"No escopo do MVP em Azure for Students (`Express Environment`), rodar uma única réplica (`maxReplicas: 1`, `minReplicas: 0`) com **SQLite + Azure Blob Snapshot Sync** (usando `sqlite3.Connection.backup` via HTTPS) nos deu persistência real (`db_persistent: true`) custando centavos de crédito, sem manutenção de banco gerenciado e sem dor de cabeça com cold start de conexões. Se o produto escalar horizontalmente no pós-MVP com múltiplas réplicas simultâneas, o caminho natural documentado na nossa arquitetura é migrar para PostgreSQL gerenciado."*

12. **O que acontece quando o container hiberna (`minReplicas: 0`)? Os dados do usuário somem?**
    > *"Não! No startup, o `VezoStore` baixa automaticamente o último snapshot íntegro do Azure Blob Storage para `/data/vezo.db`; cada escrita faz push de backup consistente e o shutdown gracioso faz flush final. O único efeito do *scale-to-zero* é um aquecimento de ~15–25s na primeira chamada após inatividade, já que os modelos de embedding, reranker, Whisper e RapidOCR já vêm pré-carregados dentro da imagem Docker."*

13. **Como vocês validam qualidade continuamente (CI/CD e MLOps)?**
    > *"Temos um pipeline modular no GitHub Actions com **24 checks obrigatórios** cobrindo lint/format (`ruff`), tipagem (`mypy`), testes unitários e de contrato, guardrails LGPD (bloqueia pesos de modelo, `.env` e mídia fora de `data/samples/`), build do frontend Next.js, build do portal MkDocs e smoke CLI multiagentes. Além disso, o módulo `src/mlops/tracker.py` registra métricas sanitizadas no MLflow e o `scripts/smoke_e2e.py` valida 10 fluxos ponta a ponta direto na URL de produção."*

### D) Produto, UX & Futuro

14. **Qual é o diferencial do Vezo frente ao Google Calendar ou Notion Calendar?**
    > *"Calendários tradicionais são passivos: você precisa ler seus PDFs, calcular deslocamento, lembrar do seu sono e arrastar bloquinhos na mão. O Vezo combina **consulta documental multimodal** (extrai e cita regras/prazos de PDFs, prints e áudios) com um **otimizador determinístico** que encaixa blocos de estudo respeitando sua vida real e rebalanceia imprevistos — e ainda exporta em `.ics` para conviver com o calendário que o aluno já usa."*

15. **Se vocês tivessem mais 2 meses de desenvolvimento, o que fariam primeiro?**
    > *"Três frentes já mapeadas no backlog Pós-MVP: (1) **Busca Híbrida (Dense + BM25/Sparse + RRF)** antes do Cross-Encoder para acertar 100% códigos exatos de disciplinas (`ENE0289`) e siglas de salas; (2) **sincronização bidirecional com Google Calendar** (OAuth com confirmação explícita); e (3) **fallback opcional de VLM sob demanda** apenas quando o OCR local falhar em fotos muito caóticas (ex.: foto de lousa), sempre com ciência explícita do usuário."*
