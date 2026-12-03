"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { BRAND } from "@/lib/brand";

export type ThemeMode = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "vezo-theme";

const DARK_MEDIA_QUERY = "(prefers-color-scheme: dark)";

interface ThemeContextValue {
  /** Preferência selecionada pelo usuário ("light" | "dark" | "system"). */
  theme: ThemeMode;
  /** Tema efetivamente aplicado na interface ("light" | "dark"). */
  resolvedTheme: ResolvedTheme;
  /** Atualiza e persiste a preferência de tema. */
  setTheme: (mode: ThemeMode) => void;
  /** Alterna rapidamente entre modo claro e escuro a partir do tema atual. */
  toggleTheme: () => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

const themeListeners = new Set<() => void>();
let inMemoryTheme: ThemeMode | null = null;

function isThemeMode(value: unknown): value is ThemeMode {
  return value === "light" || value === "dark" || value === "system";
}

function readStoredTheme(): ThemeMode {
  if (typeof window === "undefined") return "system";
  try {
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (isThemeMode(raw)) {
      return raw;
    }
  } catch {
    // Storage indisponível (ex.: navegação privada restrita) — usa fallback em memória.
  }
  return inMemoryTheme ?? "system";
}

function writeStoredTheme(mode: ThemeMode) {
  inMemoryTheme = mode;
  try {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(THEME_STORAGE_KEY, mode);
    }
  } catch {
    // Segue normalmente usando o valor em memória.
  }
}

function emitThemeChange() {
  for (const listener of themeListeners) {
    listener();
  }
}

function subscribeTheme(onStoreChange: () => void): () => void {
  themeListeners.add(onStoreChange);

  function handleStorage(event: StorageEvent) {
    if (event.key !== THEME_STORAGE_KEY && event.key !== null) return;
    inMemoryTheme = isThemeMode(event.newValue) ? event.newValue : null;
    onStoreChange();
  }

  window.addEventListener("storage", handleStorage);
  return () => {
    themeListeners.delete(onStoreChange);
    window.removeEventListener("storage", handleStorage);
  };
}

function getThemeSnapshot(): ThemeMode {
  return readStoredTheme();
}

function getServerThemeSnapshot(): ThemeMode {
  return "system";
}

function subscribeNoop(): () => void {
  return () => {};
}

function subscribeSystemDark(onStoreChange: () => void): () => void {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return () => {};
  }
  const media = window.matchMedia(DARK_MEDIA_QUERY);
  const handleChange = () => onStoreChange();

  if (typeof media.addEventListener === "function") {
    media.addEventListener("change", handleChange);
    return () => media.removeEventListener("change", handleChange);
  }
  media.addListener(handleChange);
  return () => media.removeListener(handleChange);
}

function getSystemDarkSnapshot(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia(DARK_MEDIA_QUERY).matches;
}

function getServerSystemDarkSnapshot(): boolean {
  return false;
}

function resolveTheme(mode: ThemeMode, systemDark: boolean): ResolvedTheme {
  if (mode === "dark") return "dark";
  if (mode === "light") return "light";
  return systemDark ? "dark" : "light";
}

function updateThemeColorMeta(resolved: ResolvedTheme) {
  if (typeof document === "undefined") return;
  const color =
    resolved === "dark" ? BRAND.colors.backgroundDark : BRAND.colors.backgroundLight;
  const metas = document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]');

  if (metas.length > 0) {
    metas.forEach((meta) => {
      meta.setAttribute("content", color);
    });
    return;
  }

  const meta = document.createElement("meta");
  meta.name = "theme-color";
  meta.content = color;
  document.head.appendChild(meta);
}

function applyThemeToDocument(resolved: ResolvedTheme) {
  if (typeof document === "undefined") return;
  const isDark = resolved === "dark";
  const root = document.documentElement;
  root.classList.toggle("dark", isDark);
  root.style.colorScheme = resolved;
  updateThemeColorMeta(resolved);
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const theme = useSyncExternalStore(
    subscribeTheme,
    getThemeSnapshot,
    getServerThemeSnapshot,
  );
  const systemDark = useSyncExternalStore(
    theme === "system" ? subscribeSystemDark : subscribeNoop,
    getSystemDarkSnapshot,
    getServerSystemDarkSnapshot,
  );

  const resolvedTheme = resolveTheme(theme, systemDark);

  useEffect(() => {
    const active = resolveTheme(getThemeSnapshot(), getSystemDarkSnapshot());
    applyThemeToDocument(active);
  }, [theme, systemDark, resolvedTheme]);

  const setTheme = useCallback((mode: ThemeMode) => {
    writeStoredTheme(mode);
    applyThemeToDocument(resolveTheme(mode, getSystemDarkSnapshot()));
    emitThemeChange();
  }, []);

  const toggleTheme = useCallback(() => {
    const current = resolveTheme(getThemeSnapshot(), getSystemDarkSnapshot());
    setTheme(current === "dark" ? "light" : "dark");
  }, [setTheme]);

  const value = useMemo<ThemeContextValue>(
    () => ({ theme, resolvedTheme, setTheme, toggleTheme }),
    [theme, resolvedTheme, setTheme, toggleTheme],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const context = useContext(ThemeContext);
  if (!context) {
    throw new Error("useTheme deve ser usado dentro de <ThemeProvider>.");
  }
  return context;
}
