"use client";

import { useId, type KeyboardEvent } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { TimePickerField } from "@/components/ui/time-picker-field";
import { cn } from "@/lib/utils";
import type { ScheduleModality, WeekdayCode } from "@/types/api";

import {
  RECURRENCE_PERIOD_OPTIONS,
  WEEKDAYS,
  type CommitmentDayOverride,
  type CommitmentDayOverrides,
  type RecurrencePeriodPreset,
} from "../onboarding/onboarding-model";
import { MODALITY_LABELS, MODALITY_OPTIONS } from "./schedule-utils";

const compactSelectClass =
  "h-11 w-full min-w-0 rounded-lg border border-input bg-card px-2.5 text-sm text-foreground outline-none transition-colors focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

export function derivePeriodPreset(
  durationWeeks: number | null,
  untilDate: string | null,
): RecurrencePeriodPreset {
  if (untilDate !== null) return "until";
  if (durationWeeks === 4) return "4w";
  if (durationWeeks === 8) return "8w";
  if (durationWeeks === 16) return "16w";
  return "continuous";
}

export function WeekdayToggleGrid({
  selected,
  onToggle,
  legend = "Dias da semana",
  error,
  errorId,
}: {
  selected: number[];
  onToggle: (weekdayIndex: number) => void;
  legend?: string;
  error?: string;
  errorId?: string;
}) {
  return (
    <fieldset
      className="flex flex-col gap-2"
      aria-describedby={error && errorId ? errorId : undefined}
    >
      <legend className="mb-1 text-sm font-medium">{legend}</legend>
      <div className="grid grid-cols-7 gap-1">
        {WEEKDAYS.map((day) => {
          const pressed = selected.includes(day.index);
          return (
            <button
              key={day.code}
              type="button"
              aria-pressed={pressed}
              aria-label={day.long}
              onClick={() => onToggle(day.index)}
              className={cn(
                "flex min-h-11 items-center justify-center rounded-lg border text-sm font-medium transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                pressed
                  ? "border-primary bg-primary text-primary-foreground"
                  : "border-border bg-card text-foreground hover:bg-muted",
              )}
            >
              {day.short}
            </button>
          );
        })}
      </div>
      {error ? (
        <p id={errorId} role="alert" className="text-sm text-destructive-subtle-foreground">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}

export function RecurrencePeriodField({
  durationWeeks,
  untilDate,
  minDateKey,
  onChange,
  error,
  errorId,
}: {
  durationWeeks: number | null;
  untilDate: string | null;
  minDateKey?: string;
  onChange: (next: { durationWeeks: number | null; untilDate: string | null }) => void;
  error?: string;
  errorId?: string;
}) {
  const fieldId = useId();
  const preset = derivePeriodPreset(durationWeeks, untilDate);

  function selectPreset(nextPreset: RecurrencePeriodPreset) {
    if (nextPreset === "continuous") {
      onChange({ durationWeeks: null, untilDate: null });
      return;
    }
    if (nextPreset === "until") {
      onChange({ durationWeeks: null, untilDate: untilDate || minDateKey || "" });
      return;
    }
    const found = RECURRENCE_PERIOD_OPTIONS.find((opt) => opt.value === nextPreset);
    onChange({ durationWeeks: found?.weeks ?? null, untilDate: null });
  }

  function handlePresetKeyDown(event: KeyboardEvent<HTMLButtonElement>, currentIndex: number) {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const delta = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : -1;
    const nextIndex =
      (currentIndex + delta + RECURRENCE_PERIOD_OPTIONS.length) % RECURRENCE_PERIOD_OPTIONS.length;
    const nextOpt = RECURRENCE_PERIOD_OPTIONS[nextIndex];
    if (nextOpt) {
      selectPreset(nextOpt.value);
      const buttons =
        event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="radio"]');
      buttons?.[nextIndex]?.focus();
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <span id={`${fieldId}-label`} className="text-sm font-medium">
        Período de repetição
      </span>
      <div
        role="radiogroup"
        aria-labelledby={`${fieldId}-label`}
        className="flex flex-wrap gap-1.5"
      >
        {RECURRENCE_PERIOD_OPTIONS.map((option, idx) => {
          const active = preset === option.value;
          return (
            <button
              key={option.value}
              type="button"
              role="radio"
              aria-checked={active}
              onClick={() => selectPreset(option.value)}
              onKeyDown={(event) => handlePresetKeyDown(event, idx)}
              className={cn(
                "min-h-11 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-10 sm:text-sm",
                active
                  ? "border-primary bg-accent text-accent-foreground"
                  : "border-border bg-card text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {option.label}
            </button>
          );
        })}
      </div>

      {preset === "until" ? (
        <div className="flex flex-col gap-1.5 pt-1 sm:max-w-xs">
          <Label htmlFor={`${fieldId}-until`} className="text-xs text-muted-foreground">
            Repetir até
          </Label>
          <Input
            id={`${fieldId}-until`}
            name="until_date"
            type="date"
            min={minDateKey || undefined}
            value={untilDate ?? ""}
            onChange={(event) =>
              onChange({ durationWeeks: null, untilDate: event.target.value })
            }
            aria-invalid={error ? true : undefined}
            aria-describedby={error && errorId ? errorId : undefined}
            className="font-mono tabular-nums"
          />
        </div>
      ) : null}

      {error ? (
        <p id={errorId} role="alert" className="text-sm text-destructive-subtle-foreground">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function FlexibleDaysOverrideSection({
  weekdays,
  enabled,
  overrides,
  defaults,
  onToggleEnabled,
  onChangeOverride,
  error,
  errorId,
}: {
  weekdays: number[];
  enabled: boolean;
  overrides: CommitmentDayOverrides;
  defaults: CommitmentDayOverride;
  onToggleEnabled: (checked: boolean) => void;
  onChangeOverride: (code: WeekdayCode, next: CommitmentDayOverride) => void;
  error?: string;
  errorId?: string;
}) {
  const baseId = useId();
  if (weekdays.length < 2) return null;

  const sortedDays = Array.from(new Set(weekdays)).sort((a, b) => a - b);

  return (
    <div className="flex flex-col gap-3">
      <label
        htmlFor={`${baseId}-toggle`}
        className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border bg-muted/25 p-3 text-sm text-foreground select-none transition-colors hover:bg-muted/40 has-[:checked]:border-primary has-[:checked]:bg-accent/40"
      >
        <input
          id={`${baseId}-toggle`}
          type="checkbox"
          checked={enabled}
          onChange={(event) => onToggleEnabled(event.target.checked)}
          className="mt-0.5 size-5 shrink-0 accent-primary"
        />
        <span className="flex flex-col gap-0.5">
          <span className="font-medium">Horário ou modalidade diferente em algum dia?</span>
          <span className="text-xs text-muted-foreground">
            Personalize cada dia selecionado (ex.: Seg–Qua 08:00–18:00 e Sex 08:00–12:00).
          </span>
        </span>
      </label>

      {enabled ? (
        <div
          className="divide-y divide-border rounded-lg border bg-muted/20"
          role="group"
          aria-label="Horários e modalidades por dia da semana"
        >
          {sortedDays.map((weekdayIndex) => {
            const day = WEEKDAYS[weekdayIndex];
            if (!day) return null;
            const current: CommitmentDayOverride = overrides[day.code] ?? defaults;
            const rowId = `${baseId}-${day.code}`;
            const invalidRange =
              Boolean(current.startTime) &&
              Boolean(current.endTime) &&
              current.endTime <= current.startTime;

            return (
              <div key={day.code} className="flex flex-col gap-2.5 p-3">
                <div className="flex items-center justify-between gap-3">
                  <span className="text-sm font-semibold text-foreground">{day.short}</span>
                  <div className="w-40 shrink-0">
                    <select
                      id={`${rowId}-modality`}
                      name={`modality_${day.code}`}
                      aria-label={`Modalidade em ${day.long}`}
                      value={current.modality}
                      onChange={(event) => {
                        const modality = event.target.value as ScheduleModality;
                        onChangeOverride(day.code, {
                          ...current,
                          modality,
                          ...(modality === "remoto"
                            ? { commuteBeforeMinutes: 0, commuteAfterMinutes: 0 }
                            : {}),
                        });
                      }}
                      className={compactSelectClass}
                    >
                      {MODALITY_OPTIONS.map((m) => (
                        <option key={m} value={m}>
                          {MODALITY_LABELS[m]}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <div className="flex flex-col gap-1">
                    <Label htmlFor={`${rowId}-start`} className="text-xs text-muted-foreground">
                      Início
                    </Label>
                    <TimePickerField
                      id={`${rowId}-start`}
                      label={`Início (${day.short})`}
                      value={current.startTime}
                      onChange={(startTime) =>
                        onChangeOverride(day.code, { ...current, startTime })
                      }
                      invalid={invalidRange}
                    />
                  </div>
                  <div className="flex flex-col gap-1">
                    <Label htmlFor={`${rowId}-end`} className="text-xs text-muted-foreground">
                      Término
                    </Label>
                    <TimePickerField
                      id={`${rowId}-end`}
                      label={`Término (${day.short})`}
                      value={current.endTime}
                      onChange={(endTime) =>
                        onChangeOverride(day.code, { ...current, endTime })
                      }
                      invalid={invalidRange}
                    />
                  </div>
                </div>

                {current.modality !== "remoto" ? (
                  <div className="grid grid-cols-2 gap-2">
                    <div className="flex flex-col gap-1">
                      <Label
                        htmlFor={`${rowId}-before`}
                        className="text-xs text-muted-foreground"
                      >
                        Ida (min)
                      </Label>
                      <Input
                        id={`${rowId}-before`}
                        name={`commute_before_${day.code}`}
                        type="number"
                        inputMode="numeric"
                        min={0}
                        max={180}
                        value={current.commuteBeforeMinutes}
                        onChange={(event) => {
                          const parsed =
                            event.target.value === "" ? 0 : Number(event.target.value);
                          onChangeOverride(day.code, {
                            ...current,
                            commuteBeforeMinutes: Number.isNaN(parsed) ? 0 : parsed,
                          });
                        }}
                        className="font-mono tabular-nums"
                      />
                    </div>
                    <div className="flex flex-col gap-1">
                      <Label
                        htmlFor={`${rowId}-after`}
                        className="text-xs text-muted-foreground"
                      >
                        Volta (min)
                      </Label>
                      <Input
                        id={`${rowId}-after`}
                        name={`commute_after_${day.code}`}
                        type="number"
                        inputMode="numeric"
                        min={0}
                        max={180}
                        value={current.commuteAfterMinutes}
                        onChange={(event) => {
                          const parsed =
                            event.target.value === "" ? 0 : Number(event.target.value);
                          onChangeOverride(day.code, {
                            ...current,
                            commuteAfterMinutes: Number.isNaN(parsed) ? 0 : parsed,
                          });
                        }}
                        className="font-mono tabular-nums"
                      />
                    </div>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      ) : null}

      {error ? (
        <p id={errorId} role="alert" className="text-sm text-destructive-subtle-foreground">
          {error}
        </p>
      ) : null}
    </div>
  );
}
