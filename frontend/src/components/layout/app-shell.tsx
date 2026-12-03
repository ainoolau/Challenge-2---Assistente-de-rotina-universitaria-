"use client";

import { Moon, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { VezoLogo } from "@/components/brand/vezo-logo";
import { useSession } from "@/components/providers/session-provider";
import { useTheme } from "@/components/providers/theme-provider";
import { ConnectionBanner } from "@/components/states/connection-banner";
import { cn } from "@/lib/utils";

import { NAV_ITEMS, isActive } from "./nav-items";

/**
 * Shell de navegação responsivo (DESIGN.md §4.1):
 * - Desktop (>= 1024px / `lg:`): cabeçalho com navegação horizontal.
 * - Mobile (< 1024px): barra inferior fixa com 3 abas e alvos >= 44px.
 * - Sem sessão / sem consentimento LGPD ativo: navegação principal oculta para
 *   garantir que o usuário aceite explicitamente a LGPD antes de usar o app.
 */
export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { state } = useSession();
  const { resolvedTheme, toggleTheme } = useTheme();
  const showNav =
    state.status === "authenticated" && state.session.preferences.consent_accepted;
  const themeToggleLabel =
    resolvedTheme === "dark" ? "Alternar para modo claro" : "Alternar para modo escuro";

  return (
    <div className="flex min-h-dvh flex-col overflow-x-clip">
      <a
        href="#conteudo"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-card focus:px-4 focus:py-3 focus:text-foreground focus:shadow-md focus:ring-2 focus:ring-ring"
      >
        Pular para o conteúdo
      </a>

      <header className="sticky top-0 z-30 border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80">
        <div className="mx-auto flex h-14 w-full max-w-screen-2xl items-center justify-between px-4 lg:h-16 lg:px-6">
          <Link
            href={showNav ? "/" : "/onboarding"}
            aria-label="Vezo — página inicial"
            className="rounded-md"
          >
            <VezoLogo />
          </Link>

          <div className="flex items-center gap-2">
            {showNav ? (
              <nav aria-label="Navegação principal" className="hidden lg:block">
                <ul className="flex items-center gap-1">
                  {NAV_ITEMS.map((item) => {
                    const active = isActive(pathname, item.href);
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          aria-current={active ? "page" : undefined}
                          className={cn(
                            "inline-flex h-11 items-center gap-2 rounded-lg px-4 text-sm font-medium transition-colors",
                            active
                              ? "bg-accent text-accent-foreground"
                              : "text-muted-foreground hover:bg-muted hover:text-foreground",
                          )}
                        >
                          <item.icon aria-hidden className="size-4" />
                          {item.label}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </nav>
            ) : null}

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={themeToggleLabel}
              title={themeToggleLabel}
              className="inline-flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              <Moon aria-hidden className="size-5 dark:hidden" />
              <Sun aria-hidden className="hidden size-5 dark:block" />
            </button>
          </div>
        </div>
      </header>

      <ConnectionBanner />

      <main
        id="conteudo"
        tabIndex={-1}
        className={cn(
          "mx-auto flex w-full min-w-0 max-w-screen-2xl flex-1 flex-col lg:pb-0",
          showNav ? "pb-[calc(5rem+env(safe-area-inset-bottom))]" : "pb-6",
        )}
      >
        {children}
      </main>

      {showNav ? <BottomNav pathname={pathname} /> : null}
    </div>
  );
}

function BottomNav({ pathname }: { pathname: string }) {
  return (
    <nav
      aria-label="Navegação principal"
      className="fixed inset-x-0 bottom-0 z-30 border-t bg-card pb-[env(safe-area-inset-bottom)] lg:hidden"
    >
      <ul className="grid grid-cols-3">
        {NAV_ITEMS.map((item) => {
          const active = isActive(pathname, item.href);
          return (
            <li key={item.href}>
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                title={item.description}
                className={cn(
                  "flex min-h-16 flex-col items-center justify-center gap-1 text-xs font-medium transition-colors",
                  active ? "text-primary" : "text-muted-foreground hover:text-foreground",
                )}
              >
                <span
                  className={cn(
                    "flex h-7 w-14 items-center justify-center rounded-full transition-colors",
                    active && "bg-accent",
                  )}
                >
                  <item.icon aria-hidden className="size-5" />
                </span>
                {item.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
