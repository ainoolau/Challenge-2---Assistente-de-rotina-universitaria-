"use client";

import {
  ArrowLeft,
  ArrowRight,
  Check,
  Info,
  Loader2,
  QrCode,
  ShieldAlert,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { useSession } from "@/components/providers/session-provider";
import { ErrorState } from "@/components/states/error-state";
import { PageSkeleton } from "@/components/states/loading-state";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError, api, isApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { SessionPreferences, SessionResponse } from "@/types/api";

import { toDateKey } from "../routine/schedule-utils";
import {
  STEPS,
  buildScheduleRuleFromDraft,
  buildSingleItemFromDraft,
  clearOnboardingDraft,
  describeFieldErrors,
  formatCommitmentSchedule,
  hasErrors,
  initialWellbeing,
  loadOnboardingDraft,
  saveOnboardingDraft,
  saveOnboardingUploadWarnings,
  saveOnboardingUploadedFiles,
  toPreferencesUpdate,
  toSessionCreate,
  validateWellbeing,
  type CommitmentDraft,
  type FieldErrors,
  type StepId,
  type WellbeingDraft,
  type WellbeingErrorField,
} from "./onboarding-model";
import { StepCommitments, type CommitmentFailure } from "./step-commitments";
import { StepConsent } from "./step-consent";
import { StepReview } from "./step-review";
import { StepWellbeing } from "./step-wellbeing";

function toApiError(error: unknown, fallback: string): ApiError {
  return isApiError(error) ? error : new ApiError(0, "unknown", fallback);
}

/**
 * Onboarding (TASK-F1-02): consentimento LGPD → bem-estar → compromissos fixos →
 * revisão. Cria a sessão (POST /sessions) sem desmontar o wizard durante o submit,
 * persiste compromissos (POST /schedule), envia anexos opcionais (POST /documents/upload)
 * e só então consolida a sessão e navega para o dashboard (`/`).
 */
export function OnboardingView() {
  const {
    state,
    refresh,
    commitSession,
    sessionRevokedNotice,
    clearSessionRevokedNotice,
  } = useSession();
  const router = useRouter();
  const finishingOnboardingRef = useRef(false);

  // Usuário já autenticado com consentimento ativo não refaz o wizard de onboarding,
  // exceto durante a transição final controlada pelo próprio submit.
  useEffect(() => {
    if (
      !finishingOnboardingRef.current &&
      state.status === "authenticated" &&
      state.session.preferences.consent_accepted
    ) {
      router.replace("/ajustes");
    }
  }, [state, router]);

  function handleOnboardingComplete(session: SessionResponse | null) {
    finishingOnboardingRef.current = true;
    clearOnboardingDraft();
    if (session) {
      commitSession(session);
    }
    router.replace("/");
  }

  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col gap-6 px-4 pt-7 pb-8 lg:py-10">
      {state.status === "loading" ||
      (state.status === "authenticated" && state.session.preferences.consent_accepted) ? (
        <PageSkeleton />
      ) : null}
      {state.status === "error" ? (
        <ErrorState error={state.error} onRetry={() => void refresh()} />
      ) : null}
      {state.status === "anonymous" ? (
        <>
          {sessionRevokedNotice ? (
            <Alert>
              <Info aria-hidden />
              <AlertTitle>Consentimento revogado e dados apagados</AlertTitle>
              <AlertDescription className="flex flex-col gap-2">
                <span>
                  Todos os dados da sua sessão anterior foram removidos. Para usar o Vezo novamente,
                  revise e aceite o termo de privacidade abaixo.
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="w-fit"
                  onClick={clearSessionRevokedNotice}
                >
                  Entendi
                </Button>
              </AlertDescription>
            </Alert>
          ) : null}
          <OnboardingWizard initialPrefs={null} onComplete={handleOnboardingComplete} />
        </>
      ) : null}
    </div>
  );
}

function OnboardingWizard({
  initialPrefs,
  onComplete,
}: {
  initialPrefs: SessionPreferences | null;
  onComplete: (session: SessionResponse | null) => void;
}) {
  const {
    state,
    createSession,
    setPreferences,
    sessionExpiredNotice,
    clearSessionExpiredNotice,
    sessionRevokedNotice,
  } = useSession();
  const [hadSessionAtStart] = useState(initialPrefs !== null);
  const [today] = useState(() => new Date());
  const [restoredDraft] = useState(() => (initialPrefs === null ? loadOnboardingDraft() : null));

  const sessionPrefs = state.status === "authenticated" ? state.session.preferences : null;

  const [stepIndex, setStepIndex] = useState(() => restoredDraft?.stepIndex ?? 0);
  const [consent, setConsent] = useState(
    () => restoredDraft?.consent ?? initialPrefs?.consent_accepted ?? false,
  );
  const [consentError, setConsentError] = useState<string>();
  const [wellbeing, setWellbeing] = useState<WellbeingDraft>(
    () => restoredDraft?.wellbeing ?? initialWellbeing(initialPrefs),
  );
  const [overloadConfirmed, setOverloadConfirmed] = useState(
    () => restoredDraft?.overloadConfirmed ?? false,
  );
  const [wellbeingErrors, setWellbeingErrors] = useState<FieldErrors<WellbeingErrorField>>({});
  const [commitments, setCommitments] = useState<CommitmentDraft[]>(
    () => restoredDraft?.commitments ?? [],
  );
  const [attachments, setAttachments] = useState<File[]>([]);
  const [editing, setEditing] = useState<CommitmentDraft | null>(null);
  const [stepError, setStepError] = useState<string>();

  // Sessão criada com deferStateUpdate durante o submit (evita desmontar o wizard em retentativas).
  const [deferredSession, setDeferredSession] = useState<SessionResponse | null>(null);
  const [savedKeys, setSavedKeys] = useState<ReadonlySet<string>>(() => new Set());
  const uploadedFilenamesRef = useRef<Set<string>>(new Set());
  const completedRef = useRef(false);
  const [failures, setFailures] = useState<Record<string, CommitmentFailure>>({});
  const [submitError, setSubmitError] = useState<ApiError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [progress, setProgress] = useState<string>();

  const step = STEPS[stepIndex] ?? STEPS[0];
  const headingRef = useRef<HTMLHeadingElement>(null);
  const firstRender = useRef(true);

  // Persiste rascunho em sessionStorage (sem tokens/PII) para não perder progresso no F5.
  useEffect(() => {
    if (completedRef.current) return;
    saveOnboardingDraft({
      stepIndex,
      consent,
      wellbeing,
      overloadConfirmed,
      commitments,
    });
  }, [stepIndex, consent, wellbeing, overloadConfirmed, commitments]);

  // Move o foco para o título da etapa a cada troca (leitores de tela e teclado).
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false;
      return;
    }
    headingRef.current?.focus();
  }, [stepIndex]);

  // Se o rascunho já restaurou além da Etapa 1 ou com consentimento aceito, limpa o aviso antigo.
  useEffect(() => {
    if (sessionExpiredNotice && (stepIndex > 0 || consent)) {
      clearSessionExpiredNotice();
    }
  }, [sessionExpiredNotice, stepIndex, consent, clearSessionExpiredNotice]);

  const todayKey = toDateKey(today, wellbeing.timezone);
  const failureCount = Object.keys(failures).length;

  function goTo(id: StepId) {
    const index = STEPS.findIndex((s) => s.id === id);
    if (index >= 0) {
      if (index > 0 && sessionExpiredNotice) {
        clearSessionExpiredNotice();
      }
      setStepError(undefined);
      setStepIndex(index);
    }
  }

  function validateStep(id: StepId): boolean {
    if (id === "consent") {
      const error = consent ? undefined : "Para continuar, marque a caixa de consentimento.";
      setConsentError(error);
      return !error;
    }
    if (id === "wellbeing") {
      const errors = validateWellbeing(wellbeing, { overloadConfirmed });
      setWellbeingErrors(errors);
      return !hasErrors(errors);
    }
    if (id === "commitments" && editing) {
      setStepError("Adicione à lista ou cancele o compromisso em edição antes de continuar.");
      return false;
    }
    return true;
  }

  function next() {
    setStepError(undefined);
    if (!validateStep(step.id)) {
      headingRef.current?.focus();
      return;
    }
    if (stepIndex === 0 && sessionExpiredNotice) {
      clearSessionExpiredNotice();
    }
    setStepIndex((i) => Math.min(i + 1, STEPS.length - 1));
  }

  function back() {
    setStepError(undefined);
    setStepIndex((i) => Math.max(i - 1, 0));
  }

  async function handleSubmit() {
    // Revalida tudo: o usuário pode ter voltado e editado etapas anteriores.
    for (const s of STEPS) {
      if (!validateStep(s.id)) {
        goTo(s.id);
        return;
      }
    }

    setSubmitting(true);
    setSubmitError(null);
    setFailures({});

    // 1) Sessão + preferências (sem disparar troca de estado/redirecionamento prematuro).
    let activeSession: SessionResponse | null = deferredSession;
    try {
      const existingPrefs = sessionPrefs ?? activeSession?.preferences ?? null;
      setProgress(existingPrefs ? "Atualizando preferências…" : "Criando sua sessão…");
      if (existingPrefs) {
        const updated = await api.preferences.replace(
          toPreferencesUpdate(wellbeing, existingPrefs),
        );
        if (sessionPrefs) {
          setPreferences(updated);
        } else if (activeSession) {
          activeSession = { ...activeSession, preferences: updated };
          setDeferredSession(activeSession);
        }
      } else {
        activeSession = await createSession(toSessionCreate(wellbeing), {
          deferStateUpdate: true,
        });
        setDeferredSession(activeSession);
      }
    } catch (error) {
      setSubmitError(toApiError(error, "Não foi possível salvar suas preferências."));
      setSubmitting(false);
      setProgress(undefined);
      return;
    }

    // 2) Compromissos fixos — regras recorrentes (POST /schedule/rules) e pontuais (POST /schedule).
    const pending = commitments.filter((commitment) => !savedKeys.has(commitment.id));
    const saved = new Set(savedKeys);
    const found: Record<string, CommitmentFailure> = {};
    let fatal: ApiError | null = null;

    for (const [index, commitment] of pending.entries()) {
      setProgress(`Salvando compromissos (${index + 1} de ${pending.length})…`);
      try {
        if (commitment.recurrenceMode === "weekly") {
          const rulePayload = buildScheduleRuleFromDraft(commitment, todayKey);
          await api.schedule.createRule(rulePayload);
        } else {
          const itemPayload = buildSingleItemFromDraft(commitment, wellbeing.timezone);
          await api.schedule.create(itemPayload);
        }
        saved.add(commitment.id);
      } catch (error) {
        const apiError = toApiError(error, "Não foi possível salvar este compromisso.");
        if (["network", "unauthorized", "unavailable", "unknown"].includes(apiError.kind)) {
          fatal = apiError;
          break;
        }
        const isSleep =
          apiError.kind === "conflict" && apiError.message.toLowerCase().includes("sono");
        const message = isSleep
          ? `invade seu sono protegido (${wellbeing.sleepStart}–${wellbeing.sleepEnd}). Ajuste o horário ou o sono.`
          : apiError.kind === "validation"
            ? describeFieldErrors(apiError.fieldErrors).join(" ") || apiError.message
            : apiError.message;
        found[commitment.id] = {
          labels: [formatCommitmentSchedule(commitment)],
          message,
          kind: isSleep ? "sleep" : apiError.kind === "validation" ? "validation" : "other",
        };
      }
    }

    setSavedKeys(saved);
    setFailures(found);

    if (fatal || Object.keys(found).length > 0) {
      setSubmitError(fatal);
      setSubmitting(false);
      setProgress(undefined);
      return;
    }

    // 3) Arquivos opcionais em fila — falha em algum upload não bloqueia a entrada no dashboard.
    const pendingFiles = attachments.filter((file) => !uploadedFilenamesRef.current.has(file.name));
    const uploadedNames: string[] = Array.from(uploadedFilenamesRef.current);
    const failedUploads: string[] = [];

    for (const [index, file] of pendingFiles.entries()) {
      setProgress(`Enviando arquivos (${index + 1} de ${pendingFiles.length})…`);
      try {
        const result = await api.documents.upload(file);
        const savedName = result.filename || file.name;
        uploadedFilenamesRef.current.add(file.name);
        if (!uploadedNames.includes(savedName)) {
          uploadedNames.push(savedName);
        }
      } catch {
        failedUploads.push(file.name);
      }
    }

    if (uploadedNames.length > 0) {
      saveOnboardingUploadedFiles(uploadedNames);
    }
    if (failedUploads.length > 0) {
      saveOnboardingUploadWarnings(failedUploads);
    }

    // 4) Consolida a sessão, limpa o rascunho e navega para o dashboard.
    completedRef.current = true;
    setProgress(undefined);
    onComplete(activeSession);
  }

  const isLast = step.id === "review";
  const sleepFailure = Object.values(failures).some((f) => f.kind === "sleep");

  return (
    <>
      {stepIndex === 0 && !sessionRevokedNotice && sessionExpiredNotice ? (
        <Alert variant="warning">
          <Info aria-hidden />
          <AlertTitle>Sessão anterior não encontrada</AlertTitle>
          <AlertDescription className="flex flex-col gap-2">
            <span>
              Sua sessão anterior neste navegador expirou ou foi reiniciada. Configure sua rotina
              abaixo para iniciar uma nova sessão salva por até 30 dias.
            </span>
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="w-fit"
              onClick={clearSessionExpiredNotice}
            >
              Entendi
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold text-balance lg:text-3xl">
          {hadSessionAtStart ? "Ajustar rotina" : "Configurar rotina"}
        </h1>
        <p className="text-sm text-muted-foreground">
          {hadSessionAtStart
            ? "Revise suas preferências e adicione novos compromissos fixos."
            : "Sua rotina, no seu ritmo. Leva cerca de 2 minutos."}
        </p>
        {!hadSessionAtStart && stepIndex === 0 ? (
          <div className="pt-2">
            <Link
              href="/conectar"
              className="inline-flex min-h-11 items-center gap-2 rounded-lg border bg-card px-3.5 py-2 text-sm text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground"
            >
              <QrCode aria-hidden className="size-4 shrink-0 text-primary" />
              <span>
                Já tem uma rotina em outro dispositivo?{" "}
                <span className="font-medium text-foreground underline underline-offset-4">
                  Conectar agora
                </span>
              </span>
            </Link>
          </div>
        ) : null}
      </header>

      <nav aria-label="Etapas do onboarding">
        <ol className="grid grid-cols-4 gap-2">
          {STEPS.map((s, index) => {
            const done = index < stepIndex;
            const current = index === stepIndex;
            return (
              <li key={s.id} className="flex flex-col gap-1.5">
                <span
                  aria-hidden
                  className={cn(
                    "h-1 rounded-full",
                    done || current ? "bg-primary" : "bg-border",
                  )}
                />
                <button
                  type="button"
                  onClick={() => goTo(s.id)}
                  disabled={index > stepIndex || submitting}
                  aria-current={current ? "step" : undefined}
                  className={cn(
                    "flex min-h-11 min-w-0 items-start gap-1 rounded-md text-left text-xs font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-default",
                    current ? "text-foreground" : "text-muted-foreground",
                    done && "hover:text-foreground",
                  )}
                >
                  {done ? (
                    <Check aria-hidden className="mt-px hidden size-3.5 shrink-0 sm:block" />
                  ) : null}
                  <span title={s.short} className="min-w-0 truncate">
                    <span className="sr-only">
                      Etapa {index + 1}
                      {done ? " (concluída)" : ""}:{" "}
                    </span>
                    {s.short}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      </nav>

      <section aria-labelledby="onboarding-step-title" className="flex flex-col gap-5">
        <div className="flex flex-col gap-1">
          <p className="text-xs font-medium text-muted-foreground tabular-nums">
            Etapa {stepIndex + 1} de {STEPS.length}
          </p>
          <h2
            id="onboarding-step-title"
            ref={headingRef}
            tabIndex={-1}
            className="rounded-sm text-xl font-semibold text-balance focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
          >
            {step.title}
          </h2>
        </div>

        {step.id === "consent" ? (
          <StepConsent
            consent={consent}
            onConsentChange={(value) => {
              setConsent(value);
              if (value) {
                setConsentError(undefined);
                if (sessionExpiredNotice) clearSessionExpiredNotice();
              }
            }}
            error={consentError}
          />
        ) : null}

        {step.id === "wellbeing" ? (
          <StepWellbeing
            draft={wellbeing}
            onChange={(patch) => {
              const merged = { ...wellbeing, ...patch };
              const sleepChanged =
                patch.sleepStart !== undefined || patch.sleepEnd !== undefined;
              const nextConfirmed = sleepChanged ? false : overloadConfirmed;
              if (sleepChanged) setOverloadConfirmed(false);
              setWellbeing(merged);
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
        ) : null}

        {step.id === "commitments" ? (
          <>
            {hadSessionAtStart ? (
              <p className="text-sm text-muted-foreground">
                Compromissos já salvos continuam na sua agenda. Aqui você adiciona novos.
              </p>
            ) : null}
            <StepCommitments
              commitments={commitments}
              defaultDateKey={todayKey}
              onChange={(nextList) => {
                setCommitments(nextList);
                setStepError(undefined);
              }}
              savedKeys={savedKeys}
              failures={failures}
              editing={editing}
              onEditingChange={(draft) => {
                setEditing(draft);
                setStepError(undefined);
              }}
              attachments={attachments}
              onAttachmentsChange={setAttachments}
            />
          </>
        ) : null}

        {step.id === "review" ? (
          <>
            {failureCount > 0 ? (
              <Alert variant="destructive">
                <ShieldAlert aria-hidden />
                <AlertTitle>
                  {failureCount === 1
                    ? "1 compromisso não foi salvo"
                    : `${failureCount} compromissos não foram salvos`}
                </AlertTitle>
                <AlertDescription className="flex flex-col gap-2">
                  <ul className="list-disc pl-4">
                    {commitments
                      .filter((c) => failures[c.id])
                      .map((c) => (
                        <li key={c.id}>
                          <strong>{c.label}</strong> ({(failures[c.id]?.labels ?? []).join(", ")}):{" "}
                          {failures[c.id]?.message}
                        </li>
                      ))}
                  </ul>
                  <p>
                    Sua sessão e os demais itens já foram salvos. Corrija e confirme de novo: só o
                    que falta será enviado.
                  </p>
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <Button type="button" variant="outline" onClick={() => goTo("commitments")}>
                      Editar compromissos
                    </Button>
                    {sleepFailure ? (
                      <Button type="button" variant="outline" onClick={() => goTo("wellbeing")}>
                        Ajustar horário de sono
                      </Button>
                    ) : null}
                  </div>
                </AlertDescription>
              </Alert>
            ) : null}

            {submitError ? (
              <Alert variant="destructive">
                <ShieldAlert aria-hidden />
                <AlertTitle>
                  {submitError.kind === "validation"
                    ? "Revise alguns campos"
                    : submitError.kind === "conflict"
                      ? "Regra protegida da agenda"
                      : "Não foi possível salvar"}
                </AlertTitle>
                <AlertDescription>
                  {submitError.kind === "validation" && submitError.fieldErrors.length > 0 ? (
                    <ul className="list-disc pl-4">
                      {describeFieldErrors(submitError.fieldErrors).map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  ) : (
                    submitError.message
                  )}
                </AlertDescription>
              </Alert>
            ) : null}

            <StepReview
              consent={consent}
              wellbeing={wellbeing}
              commitments={commitments}
              attachments={attachments}
              savedKeys={savedKeys}
              onGoTo={goTo}
            />
          </>
        ) : null}

        {stepError ? (
          <p role="alert" className="text-sm text-destructive-subtle-foreground">
            {stepError}
          </p>
        ) : null}
      </section>

      <div className="flex flex-col-reverse gap-2 border-t pt-4 sm:flex-row sm:justify-between">
        {stepIndex > 0 ? (
          <Button type="button" variant="ghost" onClick={back} disabled={submitting}>
            <ArrowLeft aria-hidden />
            Voltar
          </Button>
        ) : (
          <span aria-hidden className="hidden sm:block" />
        )}
        {isLast ? (
          <Button type="button" size="lg" onClick={() => void handleSubmit()} disabled={submitting}>
            {submitting ? (
              <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
            ) : (
              <Check aria-hidden />
            )}
            {submitting ? (progress ?? "Salvando…") : "Confirmar e salvar"}
          </Button>
        ) : (
          <Button type="button" size="lg" onClick={next}>
            Continuar
            <ArrowRight aria-hidden />
          </Button>
        )}
      </div>

      <p aria-live="polite" className="sr-only">
        {progress ?? ""}
      </p>
    </>
  );
}
