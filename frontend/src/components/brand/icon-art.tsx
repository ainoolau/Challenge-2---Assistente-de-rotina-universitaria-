import { BRAND } from "@/lib/brand";

/** Arte do ícone: "V" branco com ponto Limão Siciliano sobre Roxo Vibrante (#4A154B). */
export function VezoIconArt({ size, maskable }: { size: number; maskable: boolean }) {
  // Ícones "maskable" ocupam o quadrado todo; os comuns têm cantos arredondados.
  const radius = maskable ? 0 : Math.round(size * 0.22);
  const glyph = Math.round(size * (maskable ? 0.46 : 0.58));
  const dot = Math.max(8, Math.round(size * 0.14));
  const dotOffset = Math.round(size * (maskable ? 0.2 : 0.14));

  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        position: "relative",
        background: BRAND.colors.plum,
        borderRadius: radius,
      }}
    >
      <svg width={glyph} height={glyph} viewBox="0 0 24 24" fill="none">
        <path
          d="M4 5.5 L12 19 L20 5.5"
          stroke="#FFFFFF"
          strokeWidth={3.2}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      <div
        style={{
          position: "absolute",
          right: dotOffset,
          bottom: dotOffset,
          width: dot,
          height: dot,
          borderRadius: 9999,
          background: BRAND.colors.lime,
        }}
      />
    </div>
  );
}
