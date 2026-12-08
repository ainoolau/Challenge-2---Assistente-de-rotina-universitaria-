import { cn } from "@/lib/utils";

import {
  VEZO_CHECK_V_PATH,
  VEZO_MARK_DOT,
  VEZO_MARK_VIEWBOX,
} from "./vezo-mark";

/**
 * Marca oficial Vezo (squircle Roxo + "V." check Limão Siciliano + wordmark adaptável).
 * Cores vêm exclusivamente dos tokens semânticos (`tokens.css`) para Light e Dark Mode.
 */
export function VezoLogo({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <span
        aria-hidden
        className="flex size-8 items-center justify-center rounded-[26%] border border-brand-mark-border bg-brand-mark-bg text-brand-mark-fg shadow-xs"
      >
        <svg viewBox={VEZO_MARK_VIEWBOX} className="size-7" fill="none">
          <path d={VEZO_CHECK_V_PATH} fill="currentColor" />
          <circle
            cx={VEZO_MARK_DOT.cx}
            cy={VEZO_MARK_DOT.cy}
            r={VEZO_MARK_DOT.r}
            className="fill-brand-mark-dot"
          />
        </svg>
      </span>
      <span
        translate="no"
        className="text-xl font-bold tracking-tight text-brand-wordmark"
      >
        Vezo
      </span>
    </span>
  );
}
