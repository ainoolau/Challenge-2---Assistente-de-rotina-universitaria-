/**
 * Constantes da marca Vezo para contextos que NÃO leem CSS variables
 * (manifest.webmanifest, <meta name="theme-color"> e ícones gerados via ImageResponse).
 *
 * Os valores espelham os primitivos da paleta oficial 60-30-10 em `src/styles/tokens.css`:
 * - 60% Cinza Concreto (#F4F5F6)
 * - 30% Roxo Vibrante (#4A154B)
 * - 10% Limão Siciliano (#C4E834)
 * Componentes React devem continuar usando apenas classes/tokens semânticos.
 */
export const BRAND = {
  name: "Vezo",
  shortName: "Vezo",
  description:
    "Assistente de rotina universitária: organize aulas, trabalho, estudo e sono protegido no seu ritmo.",
  tagline: "Sua rotina, no seu ritmo.",
  colors: {
    /** --vezo-plum — 30% Roxo Vibrante (primária modo claro / tema PWA) */
    plum: "#4A154B",
    /** --vezo-lime — 10% Limão Siciliano (destaque energético / primária escuro) */
    lime: "#C4E834",
    /** --vezo-concrete — 60% Cinza Concreto (--background modo claro) */
    backgroundLight: "#F4F5F6",
    /** --vezo-ink-dark — --background modo escuro */
    backgroundDark: "#160D17",
  },
} as const;
