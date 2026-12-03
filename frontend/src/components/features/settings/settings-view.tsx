"use client";

import {
  AlertTriangle,
  Check,
  ChevronDown,
  Loader2,
  Monitor,
  Moon,
  Plus,
  ShieldAlert,
  ShieldCheck,
  Sun,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import {
  describeFieldErrors,
  expandOccurrences,
  hasErrors,
  initialWellbeing,
  toPreferencesUpdate,
  validateWellbeing,
  type CommitmentDraft,
  type FieldErrors,
  type WellbeingDraft,
  type WellbeingErrorField,
} from "@/components/features/onboarding/onboarding-model";
import {
  StepCommitments,
  type CommitmentFailure,
} from "@/components/features/onboarding/step-commitments";
import { PrivacySummaryTopics } from "@/components/features/onboarding/step-consent";
import { StepWellbeing } from "@/components/features/onboarding/step-wellbeing";
import { toDateKey, toLocalTimeHHMM } from "@/components/features/routine/schedule-utils";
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
import type { ScheduleItemResponse, SessionPreferences } from "@/types/api";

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

function formatConsentDate(iso: string | null): string | null {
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
        <h1 className="text-2xl font-semibold lg:text-3xl">Ajustes</h1>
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
  const { setPreferences, revokeSession, refresh } = useSession();
  const { theme, setTheme } = useTheme();
  const router = useRouter();

  const [wellbeing, setWellbeing] = useState<WellbeingDraft>(() => initialWellbeing(preferences));
  const [overloadConfirmed, setOverloadConfirmed] = useState(false);
  const [wellbeingErrors, setWellbeingErrors] = useState<FieldErrors<WellbeingErrorField>>({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<ApiError | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [sleepCollisions, setSleepCollisions] = useState<string[]>([]);

  // Modal secundário para adicionar compromissos recorrentes sem passar por LGPD
  const [recurringOpen, setRecurringOpen] = useState(false);

  // Modal de revogação LGPD + exclusão completa dos dados
  const [revokeOpen, setRevokeOpen] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [revokeError, setRevokeError] = useState<string | null>(null);

  const initialDraft = useMemo(() => initialWellbeing(preferences), [preferences]);
  const isDirty =
    wellbeing.timezone !== initialDraft.timezone ||
    wellbeing.sleepStart !== initialDraft.sleepStart ||
    wellbeing.sleepEnd !== initialDraft.sleepEnd ||
    wellbeing.maxBlockMinutes !== initialDraft.maxBlockMinutes ||
    wellbeing.bufferMinutes !== initialDraft.bufferMinutes;
  const isWellbeingValid = !hasErrors(validateWellbeing(wellbeing, { overloadConfirmed }));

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

  const consentDate = formatConsentDate(preferences.consent_timestamp);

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
                  protegido ({wellbeing.sleepStart}–{wellbeing.sleepEnd}):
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

          <div className="flex flex-col-reverse gap-2 border-t pt-4 sm:flex-row sm:items-center sm:justify-between">
            <Button
              type="button"
              variant="ghost"
              className="h-auto min-h-11 justify-start whitespace-normal px-2 py-2 text-left text-muted-foreground hover:text-foreground"
              onClick={() => setRecurringOpen(true)}
            >
              <Plus aria-hidden className="size-4 shrink-0" />
              Adicionar compromissos recorrentes
            </Button>
            <Button
              type="button"
              size="lg"
              disabled={!isDirty || saving || !isWellbeingValid}
              onClick={() => void handleSavePreferences()}
            >
              {saving ? <Loader2 aria-hidden className="animate-spin" /> : <Check aria-hidden />}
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
              {THEME_OPTIONS.map((option) => {
                const active = theme === option.value;
                return (
                  <button
                    key={option.value}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={() => setTheme(option.value)}
                    className={cn(
                      "flex min-h-11 cursor-pointer flex-col items-center justify-center gap-1 rounded-md px-2 py-2 text-xs font-medium transition-colors sm:flex-row sm:gap-2 sm:px-3 sm:text-sm",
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
            senha. Se abrir em outro dispositivo ou aba anônima, será iniciada uma nova sessão.
          </p>
          <p className="text-sm text-muted-foreground">
            O uso do Vezo depende do seu consentimento explícito. Você pode consultar o resumo do
            tratamento de dados ou revogar seu consentimento apagando imediatamente toda a sessão.
          </p>

          <details className="group rounded-lg border bg-muted/30 px-3 py-1">
            <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 text-sm font-medium [&::-webkit-details-marker]:hidden">
              <span>Ver resumo do uso de dados</span>
              <ChevronDown
                aria-hidden
                className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180"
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

      {/* Modal de confirmação de revogação LGPD */}
      <Dialog open={revokeOpen} onOpenChange={(open) => !revoking && setRevokeOpen(open)}>
        <DialogContent className="sm:max-w-md">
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
              {revoking ? <Loader2 aria-hidden className="animate-spin" /> : <Trash2 aria-hidden />}
              {revoking ? "Apagando dados…" : "Apagar meus dados e sair"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Modal secundário para cadastrar compromissos recorrentes */}
      <RecurringCommitmentsDialog
        open={recurringOpen}
        onOpenChange={setRecurringOpen}
        preferences={preferences}
      />
    </div>
  );
}

function RecurringCommitmentsDialog({
  open,
  onOpenChange,
  preferences,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  preferences: SessionPreferences;
}) {
  const [today] = useState(() => new Date());
  const todayKey = toDateKey(today, preferences.timezone);
  const [commitments, setCommitments] = useState<CommitmentDraft[]>([]);
  const [editing, setEditing] = useState<CommitmentDraft | null>(null);
  const [savedKeys, setSavedKeys] = useState<ReadonlySet<string>>(() => new Set());
  const [failures, setFailures] = useState<Record<string, CommitmentFailure>>({});
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function resetAndClose() {
    setCommitments([]);
    setEditing(null);
    setSavedKeys(new Set());
    setFailures({});
    setError(null);
    onOpenChange(false);
  }

  async function handleSaveCommitments() {
    if (editing) {
      setError("Finalize ou cancele o compromisso aberto antes de salvar.");
      return;
    }
    const pending = expandOccurrences(commitments, preferences.timezone, today).filter(
      (occ) => !savedKeys.has(occ.key),
    );
    if (pending.length === 0) {
      resetAndClose();
      return;
    }

    setSubmitting(true);
    setError(null);
    const saved = new Set(savedKeys);
    const found: Record<string, CommitmentFailure> = {};

    for (const occurrence of pending) {
      try {
        await api.schedule.create(occurrence.payload);
        saved.add(occurrence.key);
      } catch (cause) {
        const apiError = isApiError(cause)
          ? cause
          : new ApiError(0, "unknown", "Não foi possível salvar este compromisso.");
        const isSleep =
          apiError.kind === "conflict" && apiError.message.toLowerCase().includes("sono");
        const previous = found[occurrence.commitmentId];
        found[occurrence.commitmentId] = {
          labels: [...(previous?.labels ?? []), occurrence.slotLabel],
          message: apiError.message,
          kind: isSleep ? "sleep" : apiError.kind === "validation" ? "validation" : "other",
        };
      }
    }

    setSavedKeys(saved);
    setFailures(found);
    setSubmitting(false);

    if (saved.size > savedKeys.size) {
      window.dispatchEvent(new Event("vezo:schedule-updated"));
    }

    if (Object.keys(found).length === 0) {
      resetAndClose();
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !submitting && (next ? onOpenChange(true) : resetAndClose())}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Adicionar compromissos recorrentes</DialogTitle>
          <DialogDescription>
            Cadastre disciplinas semanais ou eventos extras. Os itens já salvos na sua agenda
            permanecem intactos.
          </DialogDescription>
        </DialogHeader>

        <StepCommitments
          commitments={commitments}
          defaultDateKey={todayKey}
          onChange={setCommitments}
          savedKeys={savedKeys}
          failures={failures}
          editing={editing}
          onEditingChange={setEditing}
        />

        {error ? (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}

        <DialogFooter className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="outline"
            className="min-h-11"
            disabled={submitting}
            onClick={resetAndClose}
          >
            Fechar
          </Button>
          <Button
            type="button"
            className="min-h-11"
            disabled={submitting || commitments.length === 0 || editing !== null}
            onClick={() => void handleSaveCommitments()}
          >
            {submitting ? <Loader2 aria-hidden className="animate-spin" /> : <Check aria-hidden />}
            {submitting ? "Salvando…" : "Salvar na agenda"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
