# DESIGN — Diretrizes de UX, Interface e Sistema Visual do Vezo

> **Interface Oficial:** PWA responsivo em **Next.js / React + Tailwind CSS + shadcn/ui** (`frontend/`)
> **Status da Identidade Visual:** **Consolidada (`TASK-F1-03` / `#46`)** — paleta oficial da marca Vezo codificada em [`frontend/src/styles/tokens.css`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/frontend/src/styles/tokens.css) e [`frontend/src/app/globals.css`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/frontend/src/app/globals.css), com preview interativo em [`docs/design_tokens_preview.html`](design_tokens_preview.html) e guia visual anexado à Issue/PR `#46`.
> **Assinaturas da Marca:** *"Sua rotina, no seu ritmo."* · *"Simplifique seu dia a dia."*

---

## 1. Princípios de Design e Experiência (UX)

O usuário do Vezo é um estudante universitário em multijornada, frequentemente cansado e sob pressão de prazos. A interface deve **reduzir carga cognitiva**, não adicionar ruído visual.

1. **Clareza Funcional e Calma Cognitiva:** priorizar leitura escaneável de horários, prioridades da semana e conflitos logo no primeiro olhar.
2. **Transparência de IA (Trust by Design):**
   - Toda afirmação factual mostra sua fonte rastreável (`[C1: edital_residencia_02.pdf]`) com inspeção do trecho literal recuperado.
   - Lacunas e abstenções seguras aparecem com clareza e sem aparência de "erro quebrado".
   - **Separação visual inequívoca** entre *compromissos confirmados*, *sono protegido* e *proposta de estudo sugerida pela IA* (`requires_confirmation=True`).
3. **Mobile-First + Produtividade Desktop (PWA):** instalável no celular para consulta rápida no deslocamento e espaçoso no desktop (dashboard + chat lado a lado).

### Anti-Padrões Obrigatórios ("Sem Cara de Vibe Coding")

Para garantir acabamento profissional e autoral na entrega aos mentores:

- **PROIBIDO** usar gradientes genéricos roxo-para-azul em cabeçalhos, botões, fundos ou cards.
- **PROIBIDO** encher a tela de ícones excessivamente arredondados em bolhas coloridas decorativas, sombras *glow/neon* ou emojis como substitutos de hierarquia visual.
- **PREFERIR** superfícies limpas, bordas finas (`1px`), espaçamento consistente, tipografia forte com contraste bem calibrado e ícones lineares discretos (`lucide-react`, padrão do `shadcn/ui`).

---

## 2. Stack de Frontend e PWA

| Camada | Escolha | Motivo |
| :--- | :--- | :--- |
| **Framework** | Next.js (App Router) + React + TypeScript | Estrutura moderna, tipagem alinhada aos schemas da API FastAPI e fácil suporte a PWA. |
| **Estilização** | Tailwind CSS + CSS Variables (Design Tokens) | Produtividade e manutenção centralizada da paleta sem refatorar componentes. |
| **Biblioteca de Componentes** | `shadcn/ui` (sobre Radix UI) + `lucide-react` | Componentes acessíveis, limpos, personalizáveis e sem visual genérico engessado. |
| **PWA** | `manifest.webmanifest` + ícones + layout responsivo | Permite "Adicionar à tela inicial" no celular com navegação fluida. |

---

## 3. Sistema de Design Tokens e Identidade Oficial do Vezo

Todos os componentes em `frontend/` devem consumir **exclusivamente tokens semânticos** via CSS variables definidos em [`frontend/src/styles/tokens.css`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/frontend/src/styles/tokens.css) (importado por [`frontend/src/app/globals.css`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/frontend/src/app/globals.css)). **Nunca** espalhar códigos hexadecimais hardcoded nos componentes.

### 3.1. Paleta Oficial da Marca (Regra 60-30-10 Votada pela Equipe)

Paleta oficial consolidada pela equipe (Urbano · Focado · Energético) e codificada em [`frontend/src/styles/tokens.css`](https://github.com/ainoolau/Challenge-2---Assistente-de-rotina-universitaria-/blob/develop/frontend/src/styles/tokens.css):

| Proporção / Nome Oficial | Variável Primitiva | Hexadecimal | RGB | Papel na Identidade |
| :--- | :--- | :--- | :--- | :--- |
| **60% — Cinza Concreto** | `--vezo-concrete` | `#F4F5F6` | `244, 245, 246` | Fundo principal e base calma no modo claro (com cards `#FFFFFF`) |
| **30% — Roxo Vibrante** | `--vezo-plum` | `#4A154B` | `74, 21, 75` | Identidade primária no claro, ações principais, logo, navegação ativa, blocos de aulas (`class`) e fundo da Splash Screen |
| **10% — Limão Siciliano** | `--vezo-lime` | `#C4E834` | `196, 232, 52` | Destaques cirúrgicos com texto escuro (`#4A154B`/`#1C141D`): selo `Proposta`, CTA `Otimizar semana`, badge `Hoje`, acento do logo e primária no modo escuro |
| **Oliva Profundo (UI Claro)** | `--vezo-lime-deep` | `#5E7E00` | `94, 126, 0` | Borda tracejada de propostas da IA sobre fundo claro (`4.40:1` AA UI) |
| **Tinta Neutra Escura** | `--vezo-ink` | `#1C141D` | `28, 20, 29` | `--foreground` no modo claro (`16.48:1` AAA) |
| **Fundo Escuro Base** | `--vezo-ink-dark` | `#160D17` | `22, 13, 23` | `--background` no modo escuro (`.dark`) |
| **Superfície Escura** | `--vezo-surface-dark` | `#241626` | `36, 22, 38` | `--card` e `--popover` no modo escuro |
| **Superfície Elevada** | `--vezo-surface-elevated` | `#2F1D32` | `47, 29, 50` | `--secondary` no modo escuro |

> **Regra de uso:** os primitivos `--vezo-*` existem apenas como base em `tokens.css`. Os componentes devem referenciar exclusivamente tokens semânticos (`--primary`, `--highlight`, `--slot-*`, etc.). Nunca usar texto branco sobre `#C4E834` nem texto `#C4E834` sobre fundos claros.

### 3.2. Tokens Semânticos Base (`shadcn/ui` — Claro e Escuro)

| Token | Modo Claro (`:root`) | Modo Escuro (`.dark`) | Papel na Interface |
| :--- | :--- | :--- | :--- |
| `--background` | `#F4F5F6` | `#160D17` | Fundo principal da aplicação |
| `--foreground` | `#1C141D` | `#F4F5F6` | Texto primário (`16.48:1` / `17.43:1` AAA) |
| `--card` / `--card-foreground` | `#FFFFFF` / `#1C141D` | `#241626` / `#F4F5F6` | Cartões de agenda, painéis e containers |
| `--popover` / `--popover-foreground` | `#FFFFFF` / `#1C141D` | `#241626` / `#F4F5F6` | Popovers de citação, menus e drawers |
| `--primary` / `--primary-foreground` | `#4A154B` / `#FFFFFF` | `#C4E834` / `#160D17` | Ações principais ("Confirmar e aplicar", envio no chat) (`14.00:1` / `13.53:1` AAA) |
| `--highlight` / `--highlight-foreground` | `#C4E834` / `#4A154B` | `#C4E834` / `#160D17` | 10% Destaque Limão Siciliano (selo `Proposta`, `Otimizar semana`, `Hoje`) (`9.96:1` AAA) |
| `--secondary` / `--secondary-foreground` | `#EAECEF` / `#1C141D` | `#2F1D32` / `#EFEAF0` | Botões secundários e chips de filtro (Hoje/Semana/Mês) |
| `--muted` / `--muted-foreground` | `#ECEEF0` / `#524A54` | `#2B1A2E` / `#B8A8BC` | Fundos sutis, metadados, horários e timestamps |
| `--accent` / `--accent-foreground` | `#F4EAF5` / `#4A154B` | `#3A1B3D` / `#C4E834` | Hover, item selecionado e destaques discretos |
| `--border` | `#D5D8DD` | `#3E2A42` | Bordas finas `1px` e divisórias |
| `--input` | `#7B747E` | `#7A6380` | Borda de inputs/selects (contraste UI `>= 3:1`) |
| `--ring` | `#4A154B` | `#C4E834` | Anel de foco acessível (`focus-visible`) |
| `--destructive` / `--destructive-foreground` | `#B91C1C` / `#FFFFFF` | `#F87171` / `#3B0808` | Conflitos (`input_conflicts`), erro `409` e ações destrutivas |
| `--destructive-subtle` / `*-foreground` | `#FEF2F2` / `#991B1B` | `#351518` / `#FCA5A5` | Banners e alertas suaves de conflito/erro |
| `--warning` / `--warning-foreground` | `#9A6700` / `#FFFFFF` | `#FBBF24` / `#1C141D` | Lacunas, prazos apertados e imprevistos pendentes |
| `--warning-subtle` / `*-foreground` | `#FEFBE6` / `#6B4700` | `#2E240D` / `#FDE68A` | Banners e alertas suaves de lacunas/abstenção |
| `--warning-accent` / `*-foreground` | `#C4E834` / `#1C141D` | `#C4E834` / `#160D17` | Badge sólido em Limão Siciliano com texto escuro (`12.80:1` AAA) |
| `--success` / `--success-foreground` | `#1E6B38` / `#FFFFFF` | `#4ADE80` / `#0B2419` | Plano auditado/confirmado e status saudável |
| `--success-subtle` / `*-foreground` | `#EAF6EC` / `#1E4620` | `#142B1A` / `#A7E8B5` | Banners de confirmação aplicada |

### 3.3. Tokens Semânticos de Domínio (Agenda Vezo)

Classes utilitárias prontas em `tokens.css`: `.vezo-slot-class`, `.vezo-slot-work`, `.vezo-slot-commute`, `.vezo-slot-sleep`, `.vezo-slot-conflict`, `.vezo-slot-study-proposed`, `.vezo-slot-study-confirmed` e `.vezo-splash-*`.

| Token | Tipo (`ScheduleSlot.kind` / Estado) | Claro (`bg` / `fg` / `border`) | Escuro (`bg` / `fg` / `border`) | Tratamento Visual Obrigatório |
| :--- | :--- | :--- | :--- | :--- |
| `--slot-class` | Aulas (`class`) | `#F6EEF7` / `#3D113E` / `#4A154B` | `#321635` / `#F3DDF5` / `#C084FC` | Bloco sólido com barra lateral esquerda (`4px`) em Roxo Vibrante |
| `--slot-work` | Trabalho / Residência (`work`) | `#EDEEF0` / `#262228` / `#5B5560` | `#2B222E` / `#EAE4EC` / `#8B7B91` | Bloco sólido concreto estruturado com barra lateral (`4px`) |
| `--slot-commute` | Deslocamento (`commute`) | `#F4F5F6` / `#3E3840` / `#7B747E` | `#211824` / `#CBC0D1` / `#7B6C82` | Faixa compacta e discreta (`1px` sólido) |
| `--slot-sleep` | Sono protegido (`sleep`, `22h–06h`) | `#ECEAF0` (+ listra `#E1DDE9`) / `#3B3540` / `#766D82` | `#1E1622` (+ listra `#281E2E`) / `#C3B6CC` / `#6D5D7A` | **Faixa suave hachurada diagonal** + ícone de cadeado (`Lock`) — não editável pela IA |
| `--slot-conflict` | Conflito pré-existente (`input_conflicts`) | `#FEF2F2` / `#991B1B` / `#B91C1C` | `#351518` / `#FCA5A5` / `#F87171` | Borda de alerta (`1.5px` + barra `4px`) + badge **"Conflito"** |
| `--slot-study-proposed` | Estudo proposto (`ProposedBlock`) | `#F4FBD8` / `#364B00` / `#5E7E00` | `#262E0E` / `#E2F88B` / `#C4E834` | **Borda tracejada (`2px dashed`)** + badge **"Proposta"** em Limão Siciliano (nunca sólido antes da confirmação) |
| `--slot-study-confirmed` | Estudo confirmado (`study` após aceite) | `#EAF6EC` / `#1E4620` / `#1E6B38` | `#142B1A` / `#A7E8B5` / `#4ADE80` | Bloco sólido verde calmo após clique em Confirmar |

### 3.4. Matriz de Validação WCAG AA/AAA (Fórmula WCAG 2.1)

Todos os pares críticos de texto (`>= 4.5:1`) e controles/bordas (`>= 3.0:1`) foram validados matematicamente nos dois temas:

| Par Avaliado | Requisito | Contraste Claro | Contraste Escuro | Status |
| :--- | :--- | :--- | :--- | :--- |
| `--foreground` sobre `--background` | `>= 4.5:1` | `16.48:1` | `17.43:1` | PASS (AAA) |
| `--card-foreground` sobre `--card` | `>= 4.5:1` | `17.99:1` | `14.80:1` | PASS (AAA) |
| `--muted-foreground` sobre `--background` | `>= 4.5:1` | `7.80:1` | `7.90:1` | PASS (AAA) |
| `--primary-foreground` sobre `--primary` | `>= 4.5:1` | `14.00:1` | `13.53:1` | PASS (AAA) |
| `--highlight-foreground` sobre `--highlight` (`#C4E834`) | `>= 4.5:1` | `9.96:1` | `13.53:1` | PASS (AAA) |
| `--slot-class` (`fg` / `bg`) | `>= 4.5:1` | `13.72:1` | `11.50:1` | PASS (AAA) |
| `--slot-work` (`fg` / `bg`) | `>= 4.5:1` | `13.48:1` | `11.10:1` | PASS (AAA) |
| `--slot-sleep` (`fg` / `bg`) | `>= 4.5:1` | `9.94:1` | `9.10:1` | PASS (AAA) |
| `--slot-conflict` (`fg` / `bg`) | `>= 4.5:1` | `7.60:1` | `8.95:1` | PASS (AAA) |
| `--slot-study-proposed` (`fg` / `bg` · `border` / `bg`) | `>= 4.5:1` / `3:1` | `9.08:1` · `4.40:1` | `12.60:1` · `10.10:1` | PASS (AAA / AA UI) |
| `--slot-study-confirmed` (`fg` / `bg`) | `>= 4.5:1` | `9.68:1` | `10.40:1` | PASS (AAA) |

### 3.5. Tipografia, Escala de Espaçamento, Raios e Responsividade

- **Famílias Tipográficas:**
  - **Sans (`--font-sans`):** `Inter` (ou `Plus Jakarta Sans` via `next/font/google`) com fallback do sistema — alta legibilidade para horários, tabelas e blocos densos.
  - **Mono (`--font-mono`):** `JetBrains Mono` / `ui-monospace` — uso exclusivo em horários tabulares (`font-variant-numeric: tabular-nums`), badges de citação (`[C1]`) e códigos de erro/versão.
- **Escala Tipográfica:**
  - `xs` (`12px` / `0.75rem`): metadados, timestamps, score de citação e badges.
  - `sm` (`14px` / `0.875rem`): labels de formulário, itens de agenda e descrições secundárias.
  - `base` (`16px` / `1rem`): corpo principal, inputs (evita auto-zoom no iOS Safari) e mensagens do chat.
  - `lg` (`18px` / `1.125rem`): título de cards e modais.
  - `xl` (`20px` / `1.25rem`): cabeçalho de seção.
  - `2xl` (`24px`) no mobile / `3xl` (`30px`) no desktop: título da tela.
- **Espaçamento e Bordas:** grade base de `4px` (`--space-1` a `--space-12`), bordas finas `--border-width: 1px`, raios sóbrios (`6px` badges, `8px` inputs/botões/slots, `10px` cards, `12px` modais).
- **Responsividade & Toque:**
  - Mobile-first a partir de `360px` (`--breakpoint-mobile-min`), quebra para layout de duas colunas em `>= 1024px` (`--breakpoint-desktop`).
  - Todo botão, tab da barra inferior, checkbox/label clicável e botão de fechar modal deve ter alvo de toque mínimo de **`44px × 44px`** (`--touch-target-min: 44px`).

---

## 4. Arquitetura de Telas e Fluxos do MVP

### 4.1. Layout Geral (Desktop vs. Mobile PWA)

- **Desktop (`>= 1024px`):** layout em duas colunas com barra lateral recolhível de sessões:
  - **Esquerda (60%–65%):** Dashboard de Rotina (Hoje / Semana / Mês + Prioridades + Alertas de Conflitos + Visualizador de Agenda).
  - **Direita (35%–40%):** Painel fixo do **Chat Assistente Vezo**.
- **Mobile PWA (`< 1024px`):** barra de navegação inferior fixa com 3 abas principais (**Hoje/Agenda**, **Assistente**, **Prioridades/Sessões**) e targets de toque `>= 44px`.

### 4.2. Especificação dos Componentes Mínimos (`shadcn/ui` + `lucide-react`)

Guia pronto para implementação direta nas tasks `#47`, `#45`, `#48` e `#49`:

#### 1. Formulário / Input com Estados de Erro (`409` / `422`)
- **Base `shadcn/ui`:** `Input`, `Label`, `Select`, `Checkbox`, `Alert`.
- **Regras visuais:**
  - Altura mínima `44px` (`--touch-target-min`), fonte `16px` (`--text-base`), borda `1px solid var(--input)` sobre `--card`, foco com `2px solid var(--ring)`.
  - **Estado `422` (Validação de campo — ex.: `end <= start` ou `sleep_start == sleep_end`):** borda `var(--destructive)`, mensagem inline abaixo do campo em `var(--destructive-subtle-foreground)` com `aria-invalid="true"` e `aria-describedby`.
  - **Estado `409` (Conflito / Invasão de Sono Protegido ou versão defasada):** banner `Alert` usando `var(--destructive-subtle)` + borda `var(--destructive)` + ícone `ShieldAlert`, explicando em português qual regra foi protegida (ex.: *"Este horário invade sua janela de sono protegido (22:00–06:00). Ajuste o horário ou suas preferências."*).

#### 2. Card de Evento / Bloco de Agenda
- **Base `shadcn/ui`:** `Card` + classes `.vezo-slot-*` de `tokens.css` + ícones `lucide-react` (`GraduationCap`, `Briefcase`, `Bus`, `Moon`/`Lock`, `AlertTriangle`, `Sparkles`/`CalendarPlus`, `CheckCircle2`).
- **Anatomia obrigatória:**
  - Linha 1: horário em fonte tabular (`08:00 – 09:50`) + badge de estado (ex.: *Fixo*, *Protegido*, *Conflito*, *Proposta*).
  - Linha 2: título do compromisso (`label`, máx. 2 linhas com truncamento limpo) + metadado opcional (buffer ou meta vinculada).
  - **Distinção inequívoca:** compromissos fixos têm borda sólida + barra lateral `4px`; sono tem fundo hachurado + ícone `Lock`; propostas da IA têm **borda `2px dashed`** e só viram bloco sólido (`.vezo-slot-study-confirmed`) após confirmação explícita.

#### 3. Badges de Carga e Status
- **Base `shadcn/ui`:** `Badge` (borda `1px`, raio `--radius-sm` ou `--radius-full`, sem sombras neon).
- **Variantes oficiais:**
  - **Fixo:** `--secondary` / `--secondary-foreground` + ícone `Pin`.
  - **Sono Protegido:** `--slot-sleep-bg` / `--slot-sleep-fg` + ícone `Lock`.
  - **Conflito:** `--destructive-subtle` / `--destructive-subtle-foreground` + borda `--destructive` + ícone `AlertTriangle`.
  - **Proposta (Pendente):** `--slot-study-proposed-bg` / `--slot-study-proposed-fg` + borda tracejada `--slot-study-proposed-border`.
  - **Confirmado / Auditado:** `--success-subtle` / `--success-subtle-foreground` + ícone `Check`.
  - **Abstenção Segura / Lacuna:** `--warning-subtle` / `--warning-subtle-foreground` (ou `--warning-accent` / `--warning-accent-foreground` para destaque compacto) + ícone `ShieldCheck` ou `Info`.
  - **Carga Diária:** indicador limpo `Leve` (`--success-subtle`), `Moderada` (`--accent`), `Intensa` (`--warning-subtle`), `Sobrecarga` (`--destructive-subtle`).

#### 4. Modal / Drawer de Confirmação de Proposta (`requires_confirmation=True`)
- **Base `shadcn/ui`:** `Dialog` (desktop) / `Drawer` ou `Sheet` (mobile), `Button`, `Separator`, `Alert`.
- **Anatomia obrigatória:**
  - Cabeçalho claro: título (*"Revisar proposta de agenda"*) + aviso de que **nenhuma alteração foi aplicada ainda** (`base_version` exibida discretamente).
  - Lista de `diff` (blocos **Adicionados**, **Movidos** `de → para` e **Preservados**) renderizados com `.vezo-slot-study-proposed`.
  - Banner `warning` explícito caso existam minutos `unallocated` (declarando que sono e compromissos fixos foram preservados).
  - Rodapé com ações claras (`>= 44px`): botão secundário **"Descartar"** (`POST .../reject`) e botão primário **"Confirmar e aplicar"** (`--primary`, `POST .../confirm`).

#### 5. Card de Citação Documental (Chat Assistente)
- **Base `shadcn/ui`:** `Card`, `Badge`, `Collapsible` / `Popover` + ícone `FileText` / `Mic` / `Image`.
- **Anatomia obrigatória:**
  - Chip clicável inline no texto da resposta: `[C1: edital_residencia_02.pdf]` em `--accent` / `--accent-foreground` com borda `1px`.
  - Ao clicar, exibe o **Card de Citação** contendo: nome do documento (`title`/`source`), localizador (`page_or_time`, ex.: `p. 5` ou `00:12-00:45`), badge de modalidade (`PDF`, `OCR`, `Áudio`) e score (`0.68`) + **trecho literal recuperado** em bloco com barra lateral `var(--primary)` e fundo `var(--muted)`.

### 4.3. Componentes de Tela (Visões do MVP)

1. **Seletor de Visão (Hoje / Semana / Mês):**
   - **Hoje:** timeline detalhada por hora com foco imediato no próximo compromisso, sono protegido e janelas livres.
   - **Semana:** grade semanal destacando carga por dia, prioridades da semana e conflitos sobrepostos.
   - **Mês:** calendário macro destacando prazos críticos (provas, entregas, trancamento, metas de estudo).
2. **Painel de Cenário do Estudante (Prioridades & Conflitos):**
   - Lista ordenada de metas de estudo (`StudyGoal`) com prazo, prioridade (`1–5`) e minutos restantes.
   - Banner acionável quando houver `input_conflicts` (ex.: CLT vs. Aula de Econometria), deixando claro que o Vezo **não move compromissos fixos sozinho** e oferecendo envio direto ao chat.
3. **Chat Assistente Integrado:**
   - Mensagens com badges de citação clicáveis, bloco colapsável de lacunas/limitações (`gaps`/`limitations`), estado visual dedicado para **Abstenção Segura** e card de proposta de agenda com confirmação explícita.
4. **Seletor de Sessões Persistentes:** permite alternar entre sessões anteriores sem perder histórico nem agenda.

---

## 5. Acessibilidade e Qualidade Visual

- Contraste mínimo **WCAG AA** (`4.5:1` para texto normal, `3:1` para texto grande e controles) validado em ambos os modos (seção 3.4).
- Navegação completa por teclado e `focus-visible` (`2px solid var(--ring)`) preservado em todos os componentes Radix/`shadcn/ui`.
- Estados explícitos de carregamento (*skeleton* na agenda e indicador discreto de etapas no chat: *Pesquisando documentos → Planejando → Validando*), estado vazio orientativo e tratamento gracioso de falhas da API (`503` / offline).
- **Preview visual interativo:** abra [`docs/design_tokens_preview.html`](design_tokens_preview.html) no navegador para inspecionar todos os tokens (com alternância Claro/Escuro) e os 5 componentes mínimos renderizados.
