"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  clearOnboardingDraft,
  clearOnboardingUploadedFiles,
} from "@/components/features/onboarding/onboarding-model";
import { ApiError, api, isApiError } from "@/lib/api";
import type {
  SessionCreateRequest,
  SessionLogoutResponse,
  SessionPreferences,
  SessionResponse,
  SessionRevokeResponse,
} from "@/types/api";

/**
 * Estado global da sessão do PWA.
 *
 * A sessão vive no cookie HttpOnly `vezo_session` (inacessível ao JS); aqui apenas
 * consultamos `GET /sessions/me` para saber se ela existe e guardamos os dados públicos.
 */
export type SessionState =
  | { status: "loading" }
  | { status: "authenticated"; session: SessionResponse }
  | { status: "anonymous" }
  | { status: "error"; error: ApiError };

interface SessionContextValue {
  state: SessionState;
  /** Aviso quando uma sessão anterior neste navegador não foi mais encontrada no servidor. */
  sessionExpiredNotice: boolean;
  clearSessionExpiredNotice: () => void;
  /** Aviso após o usuário revogar explicitamente o consentimento LGPD. */
  sessionRevokedNotice: boolean;
  clearSessionRevokedNotice: () => void;
  /** Revalida a sessão no backend (ex.: após voltar a ficar online). */
  refresh: (options?: { silent?: boolean }) => Promise<void>;
  /** Cria a sessão (POST /sessions) — o backend devolve o cookie HttpOnly persistente. */
  createSession: (
    body?: SessionCreateRequest,
    options?: { deferStateUpdate?: boolean },
  ) => Promise<SessionResponse>;
  /** Consolida no contexto uma sessão criada com `deferStateUpdate: true`. */
  commitSession: (session: SessionResponse) => void;
  /** Atualiza as preferências em memória após PUT/PATCH /preferences (evita flicker). */
  setPreferences: (preferences: SessionPreferences) => void;
  /** Conecta este dispositivo a uma sessão existente usando código curto (POST /sessions/link). */
  linkSession: (code: string, deviceLabel?: string) => Promise<SessionResponse>;
  /** Desconecta apenas este dispositivo (POST /sessions/logout), preservando os demais. */
  logoutSession: () => Promise<SessionLogoutResponse>;
  /** Revoga o consentimento LGPD (DELETE /sessions/me), apaga dados e volta para anônimo. */
  revokeSession: () => Promise<SessionRevokeResponse>;
}

const SESSION_HINT_KEY = "vezo_session_initialized";

function readSessionHint(): boolean {
  try {
    return typeof window !== "undefined" && window.localStorage.getItem(SESSION_HINT_KEY) === "1";
  } catch {
    return false;
  }
}

function writeSessionHint(active: boolean) {
  try {
    if (typeof window === "undefined") return;
    if (active) {
      window.localStorage.setItem(SESSION_HINT_KEY, "1");
    } else {
      window.localStorage.removeItem(SESSION_HINT_KEY);
    }
  } catch {
    // Storage indisponível (ex.: modo privado restrito) — segue normalmente.
  }
}

const SessionContext = createContext<SessionContextValue | null>(null);

function toApiError(error: unknown): ApiError {
  return isApiError(error)
    ? error
    : new ApiError(0, "unknown", "Não foi possível verificar sua sessão.");
}

async function fetchSessionState(signal?: AbortSignal): Promise<{
  state: SessionState;
  expired: boolean;
}> {
  try {
    const session = await api.sessions.me(signal);
    if (!session.preferences.consent_accepted) {
      writeSessionHint(false);
      return { state: { status: "anonymous" }, expired: false };
    }
    writeSessionHint(true);
    return { state: { status: "authenticated", session }, expired: false };
  } catch (error) {
    if (
      isApiError(error) &&
      (error.kind === "unauthorized" || error.kind === "forbidden")
    ) {
      const hadSession = readSessionHint();
      writeSessionHint(false);
      return { state: { status: "anonymous" }, expired: hadSession };
    }
    throw error;
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<SessionState>({ status: "loading" });
  const [sessionExpiredNotice, setSessionExpiredNotice] = useState(false);
  const [sessionRevokedNotice, setSessionRevokedNotice] = useState(false);

  const clearSessionExpiredNotice = useCallback(() => {
    setSessionExpiredNotice(false);
  }, []);

  const clearSessionRevokedNotice = useCallback(() => {
    setSessionRevokedNotice(false);
  }, []);

  const refresh = useCallback(async (options?: { silent?: boolean }) => {
    if (!options?.silent) {
      setState({ status: "loading" });
    }
    try {
      const result = await fetchSessionState();
      setState(result.state);
      if (result.expired) {
        setSessionExpiredNotice(true);
      }
    } catch (error) {
      setState({ status: "error", error: toApiError(error) });
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetchSessionState(controller.signal)
      .then((result) => {
        setState(result.state);
        if (result.expired) {
          setSessionExpiredNotice(true);
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setState({ status: "error", error: toApiError(error) });
      });
    return () => controller.abort();
  }, []);

  const commitSession = useCallback((session: SessionResponse) => {
    // O token também vem no corpo, mas é descartado: o cookie HttpOnly é a fonte.
    writeSessionHint(true);
    setSessionExpiredNotice(false);
    setSessionRevokedNotice(false);
    setState({ status: "authenticated", session: { ...session, session_token: null } });
  }, []);

  const createSession = useCallback(
    async (
      body: SessionCreateRequest = {},
      options?: { deferStateUpdate?: boolean },
    ) => {
      const session = await api.sessions.create(body);
      const sanitized: SessionResponse = { ...session, session_token: null };
      if (!options?.deferStateUpdate) {
        commitSession(sanitized);
      }
      return sanitized;
    },
    [commitSession],
  );

  const setPreferences = useCallback((preferences: SessionPreferences) => {
    setState((current) =>
      current.status === "authenticated"
        ? {
            status: "authenticated",
            session: { ...current.session, preferences },
          }
        : current,
    );
  }, []);

  const linkSession = useCallback(
    async (code: string, deviceLabel?: string) => {
      const trimmedLabel = deviceLabel?.trim();
      const session = await api.sessions.link(
        trimmedLabel ? { code, device_label: trimmedLabel } : { code },
      );
      const sanitized: SessionResponse = { ...session, session_token: null };
      clearOnboardingDraft();
      clearOnboardingUploadedFiles();
      commitSession(sanitized);
      return sanitized;
    },
    [commitSession],
  );

  const logoutSession = useCallback(async () => {
    const result = await api.sessions.logout();
    writeSessionHint(false);
    clearOnboardingDraft();
    clearOnboardingUploadedFiles();
    setSessionExpiredNotice(false);
    setSessionRevokedNotice(false);
    setState({ status: "anonymous" });
    return result;
  }, []);

  const revokeSession = useCallback(async () => {
    const result = await api.sessions.revoke();
    writeSessionHint(false);
    clearOnboardingDraft();
    clearOnboardingUploadedFiles();
    setSessionExpiredNotice(false);
    setSessionRevokedNotice(true);
    setState({ status: "anonymous" });
    return result;
  }, []);

  const value = useMemo(
    () => ({
      state,
      sessionExpiredNotice,
      clearSessionExpiredNotice,
      sessionRevokedNotice,
      clearSessionRevokedNotice,
      refresh,
      createSession,
      commitSession,
      setPreferences,
      linkSession,
      logoutSession,
      revokeSession,
    }),
    [
      state,
      sessionExpiredNotice,
      clearSessionExpiredNotice,
      sessionRevokedNotice,
      clearSessionRevokedNotice,
      refresh,
      createSession,
      commitSession,
      setPreferences,
      linkSession,
      logoutSession,
      revokeSession,
    ],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const context = useContext(SessionContext);
  if (!context) {
    throw new Error("useSession deve ser usado dentro de <SessionProvider>.");
  }
  return context;
}
