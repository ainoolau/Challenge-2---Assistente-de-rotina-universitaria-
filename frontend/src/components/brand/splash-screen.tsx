"use client";

import { useCallback, useEffect, useState } from "react";

import { BRAND } from "@/lib/brand";
import { cn } from "@/lib/utils";

const SPLASH_SESSION_KEY = "vezo:splash-seen";
const SPLASH_VISIBLE_MS = 1450;
const SPLASH_FADE_MS = 420;

function markSplashSeen(): void {
  try {
    window.sessionStorage.setItem(SPLASH_SESSION_KEY, "1");
  } catch {
    // Ambientes sem sessionStorage seguem normalmente.
  }
}

/**
 * Splash Screen animada do PWA ("Vezo — Sua rotina, no seu ritmo.").
 *
 * - Exibe 1 vez por sessão do navegador (`sessionStorage`), sem atrapalhar navegação entre abas.
 * - Roda em paralelo ao carregamento inicial da sessão (`GET /sessions/me`).
 * - Permite toque/clique ou tecla Escape para pular instantaneamente.
 * - Respeita `prefers-reduced-motion` e usa apenas tokens oficiais em `tokens.css`.
 */
export function SplashScreen() {
  const [phase, setPhase] = useState<"hidden" | "visible" | "fading">("hidden");

  const dismiss = useCallback(() => {
    markSplashSeen();
    setPhase((current) => (current === "visible" ? "fading" : current));
  }, []);

  useEffect(() => {
    try {
      if (window.sessionStorage.getItem(SPLASH_SESSION_KEY) === "1") {
        return;
      }
    } catch {
      // Ambientes sem sessionStorage exibem normalmente 1 vez por mount.
    }

    const prefersReduced =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const showTimer = window.setTimeout(() => {
      setPhase("visible");
    }, 0);

    const fadeTimer = window.setTimeout(
      () => {
        markSplashSeen();
        setPhase("fading");
      },
      prefersReduced ? 350 : SPLASH_VISIBLE_MS,
    );

    const hideTimer = window.setTimeout(
      () => {
        markSplashSeen();
        setPhase("hidden");
      },
      (prefersReduced ? 350 : SPLASH_VISIBLE_MS) + SPLASH_FADE_MS,
    );

    return () => {
      window.clearTimeout(showTimer);
      window.clearTimeout(fadeTimer);
      window.clearTimeout(hideTimer);
    };
  }, []);

  useEffect(() => {
    if (phase !== "fading") return;
    const done = window.setTimeout(() => setPhase("hidden"), SPLASH_FADE_MS);
    return () => window.clearTimeout(done);
  }, [phase]);

  useEffect(() => {
    if (phase !== "visible") return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" || event.key === "Enter" || event.key === " ") {
        dismiss();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [phase, dismiss]);

  if (phase === "hidden") return null;

  return (
    <div
      role="status"
      aria-live="polite"
      aria-label={`${BRAND.name} — ${BRAND.tagline}`}
      onClick={dismiss}
      className={cn(
        "vezo-splash-overlay fixed inset-0 z-50 flex cursor-pointer select-none flex-col items-center justify-center gap-4 px-6 text-center transition-opacity duration-400",
        phase === "fading" ? "pointer-events-none opacity-0" : "opacity-100",
      )}
    >
      <div
        aria-hidden
        className="vezo-splash-logo relative flex size-[4.5rem] items-center justify-center rounded-2xl shadow-md"
      >
        <svg viewBox="0 0 24 24" className="size-10" fill="none">
          <path
            d="M4 5.5 L12 19 L20 5.5"
            stroke="currentColor"
            strokeWidth={3.2}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
        <span className="vezo-splash-dot absolute right-2.5 bottom-2.5 size-3 rounded-full" />
      </div>

      <div className="flex flex-col items-center gap-1.5">
        <span className="vezo-splash-title text-3xl font-bold tracking-tight">
          {BRAND.name}
        </span>
        <p className="vezo-splash-slogan text-base font-medium">
          {BRAND.tagline}
        </p>
      </div>

      <div
        aria-hidden
        className="vezo-splash-bar mt-2 h-1 w-36 overflow-hidden rounded-full"
      >
        <div className="vezo-splash-bar-fill h-full w-full rounded-full" />
      </div>
    </div>
  );
}
