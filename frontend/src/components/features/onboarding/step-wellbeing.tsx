"use client";

import {
  AlertTriangle,
  ArrowLeftRight,
  Info,
  Lock,
  Moon,
  ShieldAlert,
  Sunrise,
} from "lucide-react";
import { useId } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { TimePickerField } from "@/components/ui/time-picker-field";

import { ChoiceGroup, FieldMessage, selectClassName } from "./onboarding-fields";
import {
  BUFFER_OPTIONS,
  MAX_BLOCK_OPTIONS,
  assessSleepWindow,
  formatMinutesLabel,
  suggestSleepStartForHours,
  timezoneOptions,
  type FieldErrors,
  type WellbeingDraft,
  type WellbeingErrorField,
} from "./onboarding-model";

interface StepWellbeingProps {
  draft: WellbeingDraft;
  onChange: (patch: Partial<WellbeingDraft>) => void;
  errors: FieldErrors<WellbeingErrorField>;
  overloadConfirmed?: boolean;
  onOverloadConfirmedChange?: (confirmed: boolean) => void;
}

/** Etapa 2 — Restrições de bem-estar: fuso, sono protegido, bloco máximo e intervalo. */
export function StepWellbeing({
  draft,
  onChange,
  errors,
  overloadConfirmed = false,
  onOverloadConfirmedChange,
}: StepWellbeingProps) {
  const ids = {
    timezone: useId(),
    timezoneError: useId(),
    sleepHeading: useId(),
    sleepStart: useId(),
    sleepStartError: useId(),
    sleepEnd: useId(),
    sleepEndError: useId(),
    sleepHint: useId(),
    overloadConfirm: useId(),
    overloadError: useId(),
    maxBlockError: useId(),
    bufferError: useId(),
  };

  const maxBlockOptions = MAX_BLOCK_OPTIONS.includes(
    draft.maxBlockMinutes as (typeof MAX_BLOCK_OPTIONS)[number],
  )
    ? MAX_BLOCK_OPTIONS
    : [...MAX_BLOCK_OPTIONS, draft.maxBlockMinutes].sort((a, b) => a - b);
  const bufferOptions = BUFFER_OPTIONS.includes(
    draft.bufferMinutes as (typeof BUFFER_OPTIONS)[number],
  )
    ? BUFFER_OPTIONS
    : [...BUFFER_OPTIONS, draft.bufferMinutes].sort((a, b) => a - b);

  const hasBothSleepTimes = Boolean(draft.sleepStart && draft.sleepEnd);
  const assessment = hasBothSleepTimes
    ? assessSleepWindow(draft.sleepStart, draft.sleepEnd)
    : null;
  const isBlockedSleep =
    assessment !== null &&
    (assessment.level === "blocked_same" ||
      assessment.level === "blocked_short" ||
      assessment.level === "blocked_long");

  function handleSwapSleep() {
    onOverloadConfirmedChange?.(false);
    onChange({ sleepStart: draft.sleepEnd, sleepEnd: draft.sleepStart });
  }

  function handleAdjustToSevenHours() {
    onOverloadConfirmedChange?.(false);
    onChange({ sleepStart: suggestSleepStartForHours(draft.sleepEnd, 7) });
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <Label htmlFor={ids.timezone}>Fuso horário</Label>
        <select
          id={ids.timezone}
          name="timezone"
          className={selectClassName}
          value={draft.timezone}
          onChange={(event) => onChange({ timezone: event.target.value })}
          aria-invalid={errors.timezone ? true : undefined}
          aria-describedby={errors.timezone ? ids.timezoneError : undefined}
        >
          {timezoneOptions(draft.timezone).map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <FieldMessage id={ids.timezoneError}>{errors.timezone}</FieldMessage>
      </div>

      <Separator />

      <section aria-labelledby={ids.sleepHeading} className="flex flex-col gap-3">
        <div className="flex flex-col gap-1">
          <h3 id={ids.sleepHeading} className="flex items-center gap-2 text-sm font-semibold">
            <Lock aria-hidden className="size-4 text-slot-sleep-fg" />
            Sono protegido
          </h3>
          <p id={ids.sleepHint} className="text-sm text-muted-foreground">
            Nada será agendado nesse intervalo, nem pelo assistente. Pode atravessar a meia-noite
            (ex.: acordar às 06:00 e dormir às 22:00).
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="flex flex-col gap-2">
            <Label htmlFor={ids.sleepEnd} className="flex items-center gap-1.5">
              <Sunrise aria-hidden className="size-4 text-muted-foreground" />
              Acordar às
            </Label>
            <TimePickerField
              id={ids.sleepEnd}
              label="Acordar às"
              value={draft.sleepEnd}
              onChange={(sleepEnd) => onChange({ sleepEnd })}
              invalid={Boolean(errors.sleepEnd) || isBlockedSleep}
              describedBy={[ids.sleepHint, errors.sleepEnd ? ids.sleepEndError : ""]
                .filter(Boolean)
                .join(" ")}
            />
            {!draft.sleepEnd ? (
              <FieldMessage id={ids.sleepEndError}>{errors.sleepEnd}</FieldMessage>
            ) : null}
          </div>

          <div className="flex flex-col gap-2">
            <Label htmlFor={ids.sleepStart} className="flex items-center gap-1.5">
              <Moon aria-hidden className="size-4 text-muted-foreground" />
              Dormir às
            </Label>
            <TimePickerField
              id={ids.sleepStart}
              label="Dormir às"
              value={draft.sleepStart}
              onChange={(sleepStart) => onChange({ sleepStart })}
              invalid={Boolean(errors.sleepStart) || isBlockedSleep}
              describedBy={[ids.sleepHint, errors.sleepStart ? ids.sleepStartError : ""]
                .filter(Boolean)
                .join(" ")}
            />
            {!draft.sleepStart ? (
              <FieldMessage id={ids.sleepStartError}>{errors.sleepStart}</FieldMessage>
            ) : null}
          </div>
        </div>

        {assessment && assessment.level !== "blocked_same" ? (
          <p
            aria-live="polite"
            className="font-mono text-xs text-muted-foreground tabular-nums"
          >
            Dia ativo: {draft.sleepEnd}–{draft.sleepStart} ({assessment.formattedActiveDuration}) ·
            Sono protegido: {draft.sleepStart}–{draft.sleepEnd} ({assessment.formattedDuration})
          </p>
        ) : null}

        {assessment?.level === "blocked_same" ? (
          <Alert variant="destructive">
            <ShieldAlert aria-hidden />
            <AlertTitle>Horários iguais</AlertTitle>
            <AlertDescription>
              O horário de acordar e o de dormir precisam ser diferentes para proteger sua janela de
              sono.
            </AlertDescription>
          </Alert>
        ) : null}

        {assessment?.level === "blocked_long" ? (
          <Alert variant="destructive">
            <ShieldAlert aria-hidden />
            <AlertTitle>Janela de sono acima de 14h ({assessment.formattedDuration})</AlertTitle>
            <AlertDescription className="flex flex-col gap-2.5">
              <span>
                Os horários informados reservam {assessment.formattedDuration} de sono protegido e
                apenas {assessment.formattedActiveDuration} de dia ativo. Talvez os campos de
                acordar e dormir estejam invertidos.
              </span>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-11 w-fit"
                onClick={handleSwapSleep}
              >
                <ArrowLeftRight aria-hidden />
                Inverter horários
              </Button>
            </AlertDescription>
          </Alert>
        ) : null}

        {assessment?.level === "blocked_short" ? (
          <Alert variant="destructive">
            <ShieldAlert aria-hidden />
            <AlertTitle>Sono protegido insuficiente ({assessment.formattedDuration})</AlertTitle>
            <AlertDescription>
              Configure pelo menos 4 horas de sono protegido. O Vezo não monta rotinas sem um
              descanso mínimo seguro.
            </AlertDescription>
          </Alert>
        ) : null}

        {assessment?.level === "overload" ? (
          <Alert variant="warning">
            <AlertTriangle aria-hidden />
            <AlertTitle>
              Atenção à sobrecarga ({assessment.formattedDuration} de sono)
            </AlertTitle>
            <AlertDescription className="flex flex-col gap-3">
              <span>
                Dormir menos de 6 horas por noite afeta sua qualidade de vida, consolidação da
                memória e foco nos estudos. Sempre que possível, proteja pelo menos 7h de descanso.
              </span>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-11 w-fit bg-card text-foreground"
                onClick={handleAdjustToSevenHours}
              >
                Ajustar para 7h
              </Button>
              <div className="flex flex-col gap-1.5">
                <label
                  htmlFor={ids.overloadConfirm}
                  className="flex min-h-11 cursor-pointer items-start gap-2.5 rounded-lg border border-warning/50 bg-card p-3 text-sm text-foreground has-[:checked]:border-primary has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50"
                >
                  <input
                    id={ids.overloadConfirm}
                    type="checkbox"
                    checked={overloadConfirmed}
                    onChange={(event) => onOverloadConfirmedChange?.(event.target.checked)}
                    aria-invalid={errors.sleepOverload ? true : undefined}
                    aria-describedby={errors.sleepOverload ? ids.overloadError : undefined}
                    className="mt-0.5 size-5 shrink-0 accent-primary"
                  />
                  <span>
                    Estou ciente do risco de sobrecarga e quero manter esta janela temporariamente
                  </span>
                </label>
                <FieldMessage id={ids.overloadError}>{errors.sleepOverload}</FieldMessage>
              </div>
            </AlertDescription>
          </Alert>
        ) : null}

        {assessment?.level === "caution" ? (
          <p
            aria-live="polite"
            className="flex items-start gap-2 text-xs text-muted-foreground"
          >
            <Info aria-hidden className="mt-0.5 size-3.5 shrink-0" />
            <span>
              Menos de 7h pode reduzir foco nos estudos. Recomendamos 7h–9h sempre que possível.
            </span>
          </p>
        ) : null}
      </section>

      <Separator />

      <ChoiceGroup
        name="max-block"
        legend="Duração máxima de um bloco de estudo"
        description="Blocos mais curtos ajudam a manter o foco em dias cansativos."
        options={maxBlockOptions.map((value) => ({ value, label: formatMinutesLabel(value) }))}
        value={draft.maxBlockMinutes}
        onChange={(value) => onChange({ maxBlockMinutes: value })}
        error={errors.maxBlockMinutes}
        errorId={ids.maxBlockError}
      />

      <ChoiceGroup
        name="buffer"
        legend="Intervalo entre blocos"
        description="Tempo de respiro entre um compromisso e um bloco de estudo."
        options={bufferOptions.map((value) => ({ value, label: formatMinutesLabel(value) }))}
        value={draft.bufferMinutes}
        onChange={(value) => onChange({ bufferMinutes: value })}
        error={errors.bufferMinutes}
        errorId={ids.bufferError}
      />
    </div>
  );
}
