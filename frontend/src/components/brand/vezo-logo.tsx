import { cn } from "@/lib/utils";

/** Marca Vezo (símbolo + nome). Cores vêm exclusivamente dos tokens semânticos. */
export function VezoLogo({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <span
        aria-hidden
        className="relative flex size-8 items-center justify-center rounded-md border border-brand-mark-border bg-brand-mark-bg text-brand-mark-fg"
      >
        <svg viewBox="0 0 24 24" className="size-5" fill="none">
          <path
            d="M4 5.5 L12 19 L20 5.5"
            stroke="currentColor"
            strokeWidth={3}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
        <span className="absolute right-1 bottom-1 size-1.5 rounded-full bg-brand-mark-dot" />
      </span>
      <span translate="no" className="text-lg font-semibold tracking-tight text-foreground">
        Vezo
      </span>
    </span>
  );
}
