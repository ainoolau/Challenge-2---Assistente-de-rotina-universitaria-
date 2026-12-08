/**
 * Geometria vetorial oficial da marca Vezo ("V." em formato de check + ponto).
 *
 * Sistema de coordenadas normalizado: `viewBox="0 0 100 100"`.
 * Compartilhado entre:
 * - Cabeçalho do PWA (`vezo-logo.tsx`)
 * - Ícones PWA/iOS gerados via `next/og` (`icon-art.tsx`)
 * - Splash Screen com animação de desenho do check (`splash-screen.tsx`)
 */

export const VEZO_MARK_VIEWBOX = "0 0 100 100";

/** Silhueta preenchida do "V" com haste direita em curva orgânica tipo check. */
export const VEZO_CHECK_V_PATH =
  "M 16.5 26.5 " +
  "H 28.5 " +
  "C 30.2 26.5 31.3 27.4 32 29 " +
  "L 43.8 57.5 " +
  "C 51.8 41.2 63.2 22.8 80.2 18.4 " +
  "C 83.6 17.5 86.2 18 87.6 19.2 " +
  "C 88.2 19.7 88.1 20.5 87.4 21.1 " +
  "C 78.6 28.2 65.8 45.2 50.6 78.2 " +
  "C 49.7 80.2 48.2 81.2 46.2 81.2 " +
  "H 41.2 " +
  "C 39.1 81.2 37.6 80.1 36.7 78.1 " +
  "L 14.3 29.8 " +
  "C 13.5 28 14.6 26.5 16.5 26.5 Z";

/**
 * Trajetória central usada na `<mask>` da Splash Screen para revelar a silhueta
 * exata do "V" como uma canetada contínua de check (esquerda → vértice → topo direito).
 */
export const VEZO_CHECK_STROKE_GUIDE_PATH =
  "M 21 22 L 43.5 76 Q 58 43 73 27 Q 81 19 90 18";

/** Ponto circular Limão Siciliano posicionado na base direita do "V". */
export const VEZO_MARK_DOT = {
  cx: 73.5,
  cy: 72.5,
  r: 10.2,
} as const;
