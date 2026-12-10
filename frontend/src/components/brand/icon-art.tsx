import { BRAND } from "@/lib/brand";

import {
  VEZO_CHECK_V_PATH,
  VEZO_MARK_DOT,
  VEZO_MARK_VIEWBOX,
} from "./vezo-mark";

/** Arte oficial do ícone: "V." check Limão Siciliano sobre squircle Roxo Vibrante (#4A154B). */
export function VezoIconArt({ size, maskable }: { size: number; maskable: boolean }) {
  // Ícones "maskable" preenchem o quadrado todo com área segura central (~72%);
  // os ícones padrão usam o squircle arredondado oficial (~26%).
  const radius = maskable ? 0 : Math.round(size * 0.26);
  const glyph = Math.round(size * (maskable ? 0.72 : 0.9));

  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: BRAND.colors.plum,
        borderRadius: radius,
      }}
    >
      <svg width={glyph} height={glyph} viewBox={VEZO_MARK_VIEWBOX} fill="none">
        <path d={VEZO_CHECK_V_PATH} fill={BRAND.colors.lime} />
        <circle
          cx={VEZO_MARK_DOT.cx}
          cy={VEZO_MARK_DOT.cy}
          r={VEZO_MARK_DOT.r}
          fill={BRAND.colors.lime}
        />
      </svg>
    </div>
  );
}
