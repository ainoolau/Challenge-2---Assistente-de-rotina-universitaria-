"use client";

import {
  AlertTriangle,
  Check,
  ChevronDown,
  Laptop,
  Loader2,
  LogOut,
  Monitor,
  Moon,
  QrCode,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Sun,
  Trash2,
  Unlink,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, type KeyboardEvent } from "react";

import {
  describeFieldErrors,
  hasErrors,
  initialWellbeing,
  toPreferencesUpdate,
  validateWellbeing,
  type FieldErrors,
  type WellbeingDraft,
  type WellbeingErrorField,
} from "@/components/features/onboarding/onboarding-model";
import { PrivacySummaryTopics } from "@/components/features/onboarding/step-consent";
import { StepWellbeing } from "@/components/features/onboarding/step-wellbeing";
import { toLocalTimeHHMM } from "@/components/features/routine/schedule-utils";
import { useSession } from "@/components/providers/session-provider";
import { useTheme, type ThemeMode } from "@/components/providers/theme-provider";
import { ErrorState } from "@/components/states/error-state";
import { PageSkeleton } from "@/components/states/loading-state";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ApiError, api, isApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  ScheduleItemResponse,
  SessionDevicesResponse,
  SessionPreferences,
} from "@/types/api";

import { DevicePairingDialog } from "./device-pairing-dialog";

const THEME_OPTIONS: ReadonlyArray<{
  value: ThemeMode;
  label: string;
  icon: typeof Sun;
}> = [
  { value: "light", label: "Claro", icon: Sun },
  { value: "dark", label: "Escuro", icon: Moon },
  { value: "system", label: "Automático", icon: Monitor },
];

function toMinutes(hhmm: string): number {
  const [h, m] = hhmm.split(":").map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
}

function itemOverlapsSleep(
  item: ScheduleItemResponse,
  sleepStartHHMM: string,
  sleepEndHHMM: string,
  timeZone: string,
): boolean {
  const startMin = toMinutes(toLocalTimeHHMM(item.start, timeZone));
  const endMin = toMinutes(toLocalTimeHHMM(item.end, timeZone));
  const sStart = toMinutes(sleepStartHHMM);
  const sEnd = toMinutes(sleepEndHHMM);
  if (sStart === sEnd) return false;
  if (sStart < sEnd) {
    return startMin < sEnd && endMin > sStart;
  }
  // Sono atravessando meia-noite (ex.: 22:00–06:00)
  return startMin < sEnd || endMin > sStart;
}

function formatDateTime(iso: string | null): string | null {
  if (!iso) return null;
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return null;
  try {
    return new Intl.DateTimeFormat("pt-BR", {
      dateStyle: "short",
      timeStyle: "short",
    }).format(parsed);
  } catch {
    return null;
  }
}

function isMobileLabel(label: string): boolean {
  return /(celular|iphone|android|mobile|tablet|ipad)/i.test(label);
}

export function SettingsView() {
  const { state, refresh } = useSession();
  const router = useRouter();

  useEffect(() => {
    if (
      state.status === "anonymous" ||
      (state.status === "authenticated" && !state.session.preferences.consent_accepted)
    ) {
      router.replace("/onboarding");
    }
  }, [state, router]);

  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col gap-6 px-4 pt-6 pb-8 lg:py-10">
      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold text-balance lg:text-3xl">Ajustes</h1>
        <p className="text-sm text-muted-foreground">
          Personalize sono, ritmo de estudo, aparência e gerencie sua privacidade.
        </p>
      </header>

      {state.status === "loading" || state.status === "anonymous" ? <PageSkeleton /> : null}
      {state.status === "error" ? (
        <ErrorState error={state.error} onRetry={() => void refresh()} />
      ) : null}
      {state.status === "authenticated" && state.session.preferences.consent_accepted ? (
        <AuthenticatedSettings preferences={state.session.preferences} />
      ) : null}
    </div>
  );
}

function AuthenticatedSettings({ preferences }: { preferences: SessionPreferences }) {
  const { setPreferences, logoutSession, revokeSession, refresh } = useSession();
  const { theme, setTheme } = useTheme();
  const router = useRouter();

  const [wellbeing, setWellbeing] = useState<WellbeingDraft>(() => initialWellbeing(preferences));
  const [overloadConfirmed, setOverloadConfirmed] = useState(false);
  const [wellbeingErrors, setWellbeingErrors] = useState<FieldErrors<WellbeingErrorField>>({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<ApiError | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [sleepCollisions, setSleepCollisions] = useState<string[]>([]);

  // Dispositivos conectados e pareamento multiplataforma
  const [devicesData, setDevicesData] = useState<SessionDevicesResponse | null>(null);
  const [devicesLoading, setDevicesLoading] = useState(true);
  const [devicesError, setDevicesError] = useState<string | null>(null);
  const [devicesNotice, setDevicesNotice] = useState<string | null>(null);
  const [pairingOpen, setPairingOpen] = useState(false);
  const [revokingOthers, setRevokingOthers] = useState(false);

  // Modal de logout apenas deste dispositivo
  const [logoutOpen, setLogoutOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  // Modal de revogação LGPD + exclusão completa dos dados
  const [revokeOpen, setRevokeOpen] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [revokeError, setRevokeError] = useState<string | null>(null);

  const reloadDevices = useCallback(async () => {
    setDevicesLoading(true);
    setDevicesError(null);
    try {
      const res = await api.sessions.listDevices();
      setDevicesData(res);
    } catch (error) {
      if (isApiError(error) && (error.kind === "unauthorized" || error.kind === "forbidden")) {
        void refresh();
        return;
      }
      setDevicesError(
        isApiError(error)
          ? error.message
          : "Não foi possível carregar os dispositivos conectados.",
      );
    } finally {
      setDevicesLoading(false);
    }
  }, [refresh]);

  useEffect(() => {
    const controller = new AbortController();
    api.sessions
      .listDevices(controller.signal)
      .then((res) => {
        setDevicesData(res);
        setDevicesError(null);
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (isApiError(error) && (error.kind === "unauthorized" || error.kind === "forbidden")) {
          void refresh();
          return;
        }
        setDevicesError(
          isApiError(error)
            ? error.message
            : "Não foi possível carregar os dispositivos conectados.",
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setDevicesLoading(false);
        }
      });
    return () => controller.abort();
  }, [refresh]);

  const initialDraft = useMemo(() => initialWellbeing(preferences), [preferences]);
  const isDirty =
    wellbeing.timezone !== initialDraft.timezone ||
    wellbeing.sleepStart !== initialDraft.sleepStart ||
    wellbeing.sleepEnd !== initialDraft.sleepEnd ||
    wellbeing.maxBlockMinutes !== initialDraft.maxBlockMinutes ||
    wellbeing.bufferMinutes !== initialDraft.bufferMinutes;

  async function handleSavePreferences() {
    const errors = validateWellbeing(wellbeing, { overloadConfirmed });
    setWellbeingErrors(errors);
    if (hasErrors(errors)) return;

    setSaving(true);
    setSaveError(null);
    setSaveSuccess(null);
    setSleepCollisions([]);

    try {
      const updated = await api.preferences.replace(
        toPreferencesUpdate(wellbeing, preferences),
      );
      setPreferences(updated);
      setSaveSuccess("Preferências atualizadas com sucesso.");
      window.dispatchEvent(new Event("vezo:schedule-updated"));

      // Verifica se algum compromisso já cadastrado agora invade a nova janela de sono.
      try {
        const list = await api.schedule.list();
        const colliding = list.items
          .filter((item) =>
            itemOverlapsSleep(
              item,
              updated.sleep_start.slice(0, 5),
              updated.sleep_end.slice(0, 5),
              updated.timezone,
            ),
          )
          .map((item) => item.label);
        setSleepCollisions(Array.from(new Set(colliding)));
      } catch {
        // Checagem auxiliar: não bloqueia o salvamento das preferências.
      }
    } catch (error) {
      if (isApiError(error) && (error.kind === "unauthorized" || error.kind === "forbidden")) {
        void refresh();
        return;
      }
      setSaveError(
        isApiError(error)
          ? error
          : new ApiError(0, "unknown", "Não foi possível salvar suas preferências."),
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleRevokeOtherDevices() {
    setRevokingOthers(true);
    setDevicesError(null);
    setDevicesNotice(null);
    try {
      const result = await api.sessions.revokeOtherDevices();
      const message =
        result.revoked_count === 1
          ? "1 outro dispositivo foi desconectado."
          : `${result.revoked_count} outros dispositivos foram desconectados.`;
      setDevicesNotice(message);
      await reloadDevices();
    } catch (error) {
      if (isApiError(error) && (error.kind === "unauthorized" || error.kind === "forbidden")) {
        void refresh();
        return;
      }
      setDevicesError(
        isApiError(error)
          ? error.message
          : "Não foi possível desconectar os outros dispositivos agora.",
      );
    } finally {
      setRevokingOthers(false);
    }
  }

  async function handleLogoutCurrentDevice() {
    setLoggingOut(true);
    setLogoutError(null);
    try {
      await logoutSession();
      setLogoutOpen(false);
      router.replace("/onboarding");
    } catch (error) {
      setLogoutError(
        isApiError(error)
          ? error.message
          : "Não foi possível sair deste dispositivo agora. Tente novamente.",
      );
      setLoggingOut(false);
    }
  }

  async function handleRevokeConsent() {
    setRevoking(true);
    setRevokeError(null);
    try {
      await revokeSession();
      setRevokeOpen(false);
      router.replace("/onboarding");
    } catch (error) {
      setRevokeError(
        isApiError(error)
          ? error.message
          : "Não foi possível revogar o consentimento agora. Tente novamente.",
      );
      setRevoking(false);
    }
  }

  const consentDate = formatDateTime(preferences.consent_timestamp);
  const devicesTotal = devicesData?.total ?? 0;

  return (
    <div className="flex flex-col gap-6">
      {/* Card 1 — Sono, ritmo e aparência */}
      <Card>
        <CardHeader>
          <CardTitle>Sono, ritmo e aparência</CardTitle>
          <CardDescription>
            Ajuste seu fuso horário, sono protegido, duração dos blocos de estudo e o tema do
            aplicativo.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-5">
          <StepWellbeing
            draft={wellbeing}
            onChange={(patch) => {
              const merged = { ...wellbeing, ...patch };
              const sleepChanged =
                patch.sleepStart !== undefined || patch.sleepEnd !== undefined;
              const nextConfirmed = sleepChanged ? false : overloadConfirmed;
              if (sleepChanged) setOverloadConfirmed(false);
              setWellbeing(merged);
              setSaveSuccess(null);
              if (hasErrors(wellbeingErrors)) {
                setWellbeingErrors(
                  validateWellbeing(merged, { overloadConfirmed: nextConfirmed }),
                );
              }
            }}
            errors={wellbeingErrors}
            overloadConfirmed={overloadConfirmed}
            onOverloadConfirmedChange={(checked) => {
              setOverloadConfirmed(checked);
              if (hasErrors(wellbeingErrors)) {
                setWellbeingErrors(
                  validateWellbeing(wellbeing, { overloadConfirmed: checked }),
                );
              }
            }}
          />

          {saveSuccess ? (
            <Alert variant="success">
              <Check aria-hidden />
              <AlertTitle>{saveSuccess}</AlertTitle>
            </Alert>
          ) : null}

          {sleepCollisions.length > 0 ? (
            <Alert variant="warning">
              <AlertTriangle aria-hidden />
              <AlertTitle>Compromissos já salvos coincidem com o novo horário de sono</AlertTitle>
              <AlertDescription className="space-y-2">
                <p>
                  Os itens abaixo já estavam na sua agenda e agora invadem a faixa de sono
                  protegido (
                  <span className="font-mono tabular-nums">
                    {wellbeing.sleepStart}–{wellbeing.sleepEnd}
                  </span>
                  ):
                </p>
                <ul className="list-disc pl-5">
                  {sleepCollisions.slice(0, 5).map((label) => (
                    <li key={label}>{label}</li>
                  ))}
                </ul>
                <Button asChild size="sm" variant="outline">
                  <Link href="/">Revisar na Rotina</Link>
                </Button>
              </AlertDescription>
            </Alert>
          ) : null}

          {saveError ? (
            <Alert variant="destructive">
              <ShieldAlert aria-hidden />
              <AlertTitle>Não foi possível salvar</AlertTitle>
              <AlertDescription>
                {saveError.kind === "validation" && saveError.fieldErrors.length > 0 ? (
                  <ul className="list-disc pl-4">
                    {describeFieldErrors(saveError.fieldErrors).map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                ) : (
                  saveError.message
                )}
              </AlertDescription>
            </Alert>
          ) : null}

          <div className="flex flex-col-reverse gap-2 border-t pt-4 sm:flex-row sm:items-center sm:justify-end">
            <Button
              type="button"
              size="lg"
              disabled={!isDirty || saving}
              onClick={() => void handleSavePreferences()}
            >
              {saving ? (
                <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
              ) : (
                <Check aria-hidden />
              )}
              {saving ? "Salvando…" : "Salvar preferências"}
            </Button>
          </div>

          <section aria-labelledby="appearance-heading" className="flex flex-col gap-3 border-t pt-5">
            <div className="flex flex-col gap-0.5">
              <h2 id="appearance-heading" className="text-sm font-medium text-foreground">
                Aparência
              </h2>
              <p className="text-xs text-muted-foreground">
                Escolha o tema aplicado imediatamente neste navegador.
              </p>
            </div>

            <div
              role="radiogroup"
              aria-labelledby="appearance-heading"
              className="grid grid-cols-3 gap-1 rounded-lg border bg-background p-1"
            >
              {THEME_OPTIONS.map((option, idx) => {
                const active = theme === option.value;
                return (
                  <button
                    key={option.value}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={() => setTheme(option.value)}
                    onKeyDown={(event: KeyboardEvent<HTMLButtonElement>) => {
                      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) {
                        return;
                      }
                      event.preventDefault();
                      const delta =
                        event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : -1;
                      const nextIndex =
                        (idx + delta + THEME_OPTIONS.length) % THEME_OPTIONS.length;
                      const nextOpt = THEME_OPTIONS[nextIndex];
                      if (nextOpt) {
                        setTheme(nextOpt.value);
                        const buttons =
                          event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>(
                            '[role="radio"]',
                          );
                        buttons?.[nextIndex]?.focus();
                      }
                    }}
                    className={cn(
                      "flex min-h-11 cursor-pointer flex-col items-center justify-center gap-1 rounded-md px-2 py-2 text-xs font-medium transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:flex-row sm:gap-2 sm:px-3 sm:text-sm",
                      active
                        ? "bg-accent text-accent-foreground shadow-xs"
                        : "text-muted-foreground hover:bg-muted/70 hover:text-foreground",
                    )}
                  >
                    <option.icon aria-hidden className="size-4 shrink-0" />
                    <span>{option.label}</span>
                  </button>
                );
              })}
            </div>
          </section>
        </CardContent>
      </Card>

      {/* Card 2 — Sessão e privacidade (sem checkbox desmarcável) */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle className="flex items-center gap-2">
              <ShieldCheck aria-hidden className="size-5 text-primary" />
              Sessão e privacidade
            </CardTitle>
            <Badge variant="success">Consentimento ativo</Badge>
          </div>
          <CardDescription>
            {consentDate
              ? `Consentimento registrado em ${consentDate}.`
              : "Consentimento ativo para esta sessão."}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <p className="text-sm text-muted-foreground">
            Sua rotina fica salva automaticamente neste navegador por até 30 dias, sem conta nem
            senha. Você pode conectá-la em outros dispositivos usando um código temporário.
          </p>

          {/* Dispositivos conectados e acesso multiplataforma */}
          <section
            aria-labelledby="devices-heading"
            className="flex flex-col gap-3 rounded-xl border bg-muted/20 p-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-col gap-0.5">
                <h2 id="devices-heading" className="text-sm font-medium text-foreground">
                  Dispositivos conectados
                </h2>
                <p className="text-xs text-muted-foreground">
                  {devicesLoading && !devicesData
                    ? "Verificando dispositivos…"
                    : devicesTotal === 1
                      ? "1 dispositivo conectado a esta rotina"
                      : `${devicesTotal} dispositivos conectados a esta rotina`}
                </p>
              </div>
              {devicesData ? (
                <Badge variant="secondary" className="tabular-nums">
                  {devicesTotal} {devicesTotal === 1 ? "aparelho" : "aparelhos"}
                </Badge>
              ) : null}
            </div>

            {devicesData && devicesData.devices.length > 0 ? (
              <ul className="divide-y rounded-lg border bg-card">
                {devicesData.devices.map((device) => {
                  const Icon = isMobileLabel(device.device_label) ? Smartphone : Laptop;
                  const lastUsed = formatDateTime(device.last_used_at);
                  return (
                    <li
                      key={device.device_id}
                      className="flex items-center justify-between gap-3 px-3 py-2.5"
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        <Icon
                          aria-hidden
                          className="size-4 shrink-0 text-muted-foreground"
                        />
                        <div className="min-w-0">
                          <p
                            title={device.device_label}
                            className="truncate text-sm font-medium text-foreground"
                          >
                            {device.device_label}
                          </p>
                          {lastUsed ? (
                            <p className="text-xs text-muted-foreground tabular-nums">
                              Último acesso em {lastUsed}
                            </p>
                          ) : null}
                        </div>
                      </div>
                      {device.is_current ? (
                        <Badge variant="outline" className="shrink-0">
                          Este aparelho
                        </Badge>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            ) : null}

            {devicesNotice ? (
              <Alert variant="success">
                <Check aria-hidden />
                <AlertDescription>{devicesNotice}</AlertDescription>
              </Alert>
            ) : null}

            {devicesError ? (
              <Alert variant="destructive">
                <ShieldAlert aria-hidden />
                <AlertDescription>{devicesError}</AlertDescription>
              </Alert>
            ) : null}

            <div className="flex flex-col gap-2 pt-1 sm:flex-row sm:flex-wrap">
              <Button
                type="button"
                variant="secondary"
                className="min-h-11"
                onClick={() => {
                  setDevicesNotice(null);
                  setPairingOpen(true);
                }}
              >
                <QrCode aria-hidden className="shrink-0" />
                Conectar outro dispositivo
              </Button>

              {devicesTotal > 1 ? (
                <Button
                  type="button"
                  variant="outline"
                  className="h-auto min-h-11 w-full whitespace-normal py-2 text-center sm:w-auto"
                  disabled={revokingOthers}
                  onClick={() => void handleRevokeOtherDevices()}
                >
                  {revokingOthers ? (
                    <Loader2
                      aria-hidden
                      className="shrink-0 animate-spin motion-reduce:animate-none"
                    />
                  ) : (
                    <Unlink aria-hidden className="shrink-0" />
                  )}
                  {revokingOthers ? "Desconectando…" : "Desconectar outros dispositivos"}
                </Button>
              ) : null}

              <Button
                type="button"
                variant="outline"
                className="min-h-11"
                onClick={() => {
                  setLogoutError(null);
                  setLogoutOpen(true);
                }}
              >
                <LogOut aria-hidden className="shrink-0" />
                Sair só deste dispositivo
              </Button>
            </div>
          </section>

          <p className="text-sm text-muted-foreground">
            O uso do Vezo depende do seu consentimento explícito. Você pode consultar o resumo do
            tratamento de dados ou revogar seu consentimento apagando imediatamente toda a sessão.
          </p>

          <details className="group rounded-lg border bg-muted/30 px-3 py-1">
            <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 text-sm font-medium [&::-webkit-details-marker]:hidden">
              <span>Ver resumo do uso de dados</span>
              <ChevronDown
                aria-hidden
                className="size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none group-open:rotate-180"
              />
            </summary>
            <div className="pt-2 pb-3">
              <PrivacySummaryTopics />
            </div>
          </details>

          <div className="flex flex-col gap-2 border-t pt-4">
            <Button
              type="button"
              variant="outline"
              className="h-auto min-h-11 w-full whitespace-normal border-destructive/40 py-2.5 text-center text-destructive-subtle-foreground hover:bg-destructive-subtle sm:w-fit"
              onClick={() => {
                setRevokeError(null);
                setRevokeOpen(true);
              }}
            >
              <Trash2 aria-hidden className="shrink-0" />
              Revogar consentimento e apagar meus dados
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Modal de pareamento por QR Code + código curto */}
      <DevicePairingDialog
        open={pairingOpen}
        onOpenChange={(open) => {
          setPairingOpen(open);
          if (!open) {
            void reloadDevices();
          }
        }}
        onSessionInvalidated={() => void refresh()}
      />

      {/* Modal de confirmação de saída apenas deste dispositivo */}
      <Dialog open={logoutOpen} onOpenChange={(open) => !loggingOut && setLogoutOpen(open)}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto overscroll-contain sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Sair só deste dispositivo?</DialogTitle>
            <DialogDescription>
              Apenas este navegador será desconectado. Sua rotina, compromissos e arquivos
              continuam salvos nos outros dispositivos conectados.
            </DialogDescription>
          </DialogHeader>

          {devicesTotal <= 1 ? (
            <Alert variant="warning">
              <AlertTriangle aria-hidden />
              <AlertDescription>
                Este é o único aparelho conectado agora. Se quiser continuar usando esta mesma
                rotina depois, conecte outro dispositivo antes de sair.
              </AlertDescription>
            </Alert>
          ) : null}

          {logoutError ? (
            <Alert variant="destructive">
              <ShieldAlert aria-hidden />
              <AlertDescription>{logoutError}</AlertDescription>
            </Alert>
          ) : null}

          <DialogFooter className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="outline"
              className="min-h-11"
              disabled={loggingOut}
              onClick={() => setLogoutOpen(false)}
            >
              Cancelar
            </Button>
            <Button
              type="button"
              className="min-h-11"
              disabled={loggingOut}
              onClick={() => void handleLogoutCurrentDevice()}
            >
              {loggingOut ? (
                <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
              ) : (
                <LogOut aria-hidden />
              )}
              {loggingOut ? "Saindo…" : "Sair deste dispositivo"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Modal de confirmação de revogação LGPD */}
      <Dialog open={revokeOpen} onOpenChange={(open) => !revoking && setRevokeOpen(open)}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto overscroll-contain sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Revogar consentimento e apagar dados?</DialogTitle>
            <DialogDescription>
              Não é possível usar o Vezo sem consentimento ativo. Ao confirmar, sua sessão será
              encerrada e os itens abaixo serão apagados permanentemente:
            </DialogDescription>
          </DialogHeader>

          <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
            <li>Preferências de sono, fuso horário e ritmo de estudo</li>
            <li>Todos os compromissos e blocos da agenda</li>
            <li>Metas de estudo cadastradas</li>
            <li>Histórico de conversas do Assistente</li>
            <li>Todos os documentos, imagens e áudios enviados em Meus Arquivos</li>
          </ul>

          {revokeError ? (
            <Alert variant="destructive">
              <ShieldAlert aria-hidden />
              <AlertDescription>{revokeError}</AlertDescription>
            </Alert>
          ) : null}

          <DialogFooter className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="outline"
              className="min-h-11"
              disabled={revoking}
              onClick={() => setRevokeOpen(false)}
            >
              Cancelar
            </Button>
            <Button
              type="button"
              variant="destructive"
              className="min-h-11"
              disabled={revoking}
              onClick={() => void handleRevokeConsent()}
            >
              {revoking ? (
                <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
              ) : (
                <Trash2 aria-hidden />
              )}
              {revoking ? "Apagando dados…" : "Apagar meus dados e sair"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
