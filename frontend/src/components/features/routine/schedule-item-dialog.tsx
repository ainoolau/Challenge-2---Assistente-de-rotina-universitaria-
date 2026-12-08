"use client";

import { AlertTriangle, Loader2, Lock, Repeat, ShieldAlert, Trash2 } from "lucide-react";
import Link from "next/link";
import { useId, useState, type FormEvent, type KeyboardEvent } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { TimePickerField } from "@/components/ui/time-picker-field";
import { ApiError, api, isApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  RecurrenceDayEntry,
  ScheduleItemKind,
  ScheduleItemResponse,
  ScheduleModality,
  ScheduleMutationScope,
  ScheduleRuleCreate,
  ScheduleRuleResponse,
  ScheduleRuleUpdate,
  SessionPreferences,
  StudyGoal,
  WeekdayCode,
} from "@/types/api";

import {
  WEEKDAYS,
  weekdayCodeFromIndex,
  type CommitmentDayOverride,
  type CommitmentDayOverrides,
} from "../onboarding/onboarding-model";
import {
  FlexibleDaysOverrideSection,
  RecurrencePeriodField,
  WeekdayToggleGrid,
} from "./recurrence-fields";
import {
  EDITABLE_KINDS,
  KIND_LABELS,
  MODALITY_LABELS,
  MODALITY_OPTIONS,
  addDaysToKey,
  buildZonedIso,
  classifyConflictError,
  dateKeyToWeekdayIndex,
  formatDayHeader,
  isoToDateKey,
  toLocalTimeHHMM,
} from "./schedule-utils";

export interface ScheduleItemDraft {
  dateKey: string;
  startTime: string;
  endTime: string;
  kind?: Exclude<ScheduleItemKind, "sleep">;
  fixed?: boolean;
}

interface ScheduleItemDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  preferences: SessionPreferences;
  editingItem: ScheduleItemResponse | null;
  editingRule?: ScheduleRuleResponse | null;
  initialDraft: ScheduleItemDraft;
  onAddGoal?: (goal: StudyGoal) => void;
  onSaved: (message: string) => void;
}

type PendingForceAction = "update" | "delete" | null;
type CreateMode = "once" | "weekly" | "goal";

const toApiTime = (hhmm: string) => (hhmm.length === 5 ? `${hhmm}:00` : hhmm.slice(0, 8));
const toHHMM = (apiTime: string) => apiTime.slice(0, 5);

function weekdayIndexFromCode(code: WeekdayCode): number | null {
  const found = WEEKDAYS.find((day) => day.code === code);
  return found ? found.index : null;
}

function deriveRuleInitialState(rule: ScheduleRuleResponse | null | undefined, fallbackDateKey: string) {
  if (!rule || rule.day_entries.length === 0) {
    return {
      weekdays: fallbackDateKey ? [dateKeyToWeekdayIndex(fallbackDateKey)] : [],
      untilDate: null as string | null,
      hasFlexibleDays: false,
      dayOverrides: {} as CommitmentDayOverrides,
    };
  }

  const weekdays: number[] = [];
  const dayOverrides: CommitmentDayOverrides = {};
  for (const entry of rule.day_entries) {
    const idx = weekdayIndexFromCode(entry.weekday);
    if (idx !== null && !weekdays.includes(idx)) {
      weekdays.push(idx);
    }
    dayOverrides[entry.weekday] = {
      startTime: toHHMM(entry.start_time),
      endTime: toHHMM(entry.end_time),
      modality: entry.modality ?? "presencial",
      commuteBeforeMinutes: entry.buffer_before_minutes ?? 0,
      commuteAfterMinutes: entry.buffer_after_minutes ?? 0,
    };
  }
  weekdays.sort((a, b) => a - b);

  const first = rule.day_entries[0];
  const hasDifferences =
    rule.day_entries.length >= 2 &&
    rule.day_entries.some(
      (entry) =>
        toHHMM(entry.start_time) !== toHHMM(first.start_time) ||
        toHHMM(entry.end_time) !== toHHMM(first.end_time) ||
        (entry.modality ?? "presencial") !== (first.modality ?? "presencial") ||
        (entry.buffer_before_minutes ?? 0) !== (first.buffer_before_minutes ?? 0) ||
        (entry.buffer_after_minutes ?? 0) !== (first.buffer_after_minutes ?? 0),
    );

  return {
    weekdays,
    untilDate: rule.until_date ?? null,
    hasFlexibleDays: hasDifferences,
    dayOverrides,
  };
}

export function ScheduleItemDialog({
  open,
  onOpenChange,
  preferences,
  editingItem,
  editingRule = null,
  initialDraft,
  onAddGoal,
  onSaved,
}: ScheduleItemDialogProps) {
  const instanceKey = editingItem
    ? `edit-${editingItem.item_id}-${editingItem.updated_at}-${editingRule?.updated_at ?? ""}`
    : `new-${initialDraft.dateKey}-${initialDraft.startTime}-${initialDraft.endTime}`;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? (
        <ScheduleItemDialogBody
          key={instanceKey}
          onClose={() => onOpenChange(false)}
          preferences={preferences}
          editingItem={editingItem}
          editingRule={editingRule}
          initialDraft={initialDraft}
          onAddGoal={onAddGoal}
          onSaved={onSaved}
        />
      ) : null}
    </Dialog>
  );
}

function ScheduleItemDialogBody({
  onClose,
  preferences,
  editingItem,
  editingRule = null,
  initialDraft,
  onAddGoal,
  onSaved,
}: Omit<ScheduleItemDialogProps, "open" | "onOpenChange"> & { onClose: () => void }) {
  const formId = useId();
  const isEditing = Boolean(editingItem);
  const isRecurringItem = Boolean(editingItem?.is_recurring);
  const ruleSeed = deriveRuleInitialState(editingRule, initialDraft.dateKey);

  // Modo criação: "Data única" vs "Toda semana" vs "Meta de estudo"
  const [createMode, setCreateMode] = useState<CreateMode>("once");
  // Modo edição/remoção de item recorrente: "Só este dia" vs "Toda a série"
  const [recurringScope, setRecurringScope] = useState<ScheduleMutationScope>("occurrence");
  const isEditingSeries =
    isEditing && isRecurringItem && recurringScope === "series" && Boolean(editingRule);
  const showWeeklyFields = (!isEditing && createMode === "weekly") || isEditingSeries;

  const [label, setLabel] = useState(editingItem?.label ?? "");
  const [kind, setKind] = useState<Exclude<ScheduleItemKind, "sleep">>(
    editingItem
      ? editingItem.kind === "sleep"
        ? "other"
        : editingItem.kind
      : (initialDraft.kind ?? "class"),
  );
  const [dateKey, setDateKey] = useState(
    editingItem
      ? isoToDateKey(editingItem.start, preferences.timezone)
      : initialDraft.dateKey,
  );
  const [startTime, setStartTime] = useState(
    editingItem
      ? toLocalTimeHHMM(editingItem.start, preferences.timezone)
      : initialDraft.startTime,
  );
  const [endTime, setEndTime] = useState(
    editingItem
      ? toLocalTimeHHMM(editingItem.end, preferences.timezone)
      : initialDraft.endTime,
  );
  const [fixed, setFixed] = useState(
    editingItem ? editingItem.fixed : (initialDraft.fixed ?? true),
  );
  const [modality, setModality] = useState<ScheduleModality>(
    editingItem?.modality ?? "presencial",
  );
  const [allowOverlap, setAllowOverlap] = useState(editingItem?.allow_overlap ?? false);
  const [bufferBefore, setBufferBefore] = useState(
    editingItem ? String(editingItem.buffer_before_minutes) : "0",
  );
  const [bufferAfter, setBufferAfter] = useState(
    editingItem ? String(editingItem.buffer_after_minutes) : "0",
  );

  // Estado de recorrência semanal (criação "Toda semana" e edição "Toda a série")
  const [weekdays, setWeekdays] = useState<number[]>(() => ruleSeed.weekdays);
  const [ruleStartDate, setRuleStartDate] = useState<string>(
    () => editingRule?.start_date ?? initialDraft.dateKey,
  );
  const [durationWeeks, setDurationWeeks] = useState<number | null>(null);
  const [untilDate, setUntilDate] = useState<string | null>(() => ruleSeed.untilDate);
  const [hasFlexibleDays, setHasFlexibleDays] = useState<boolean>(() => ruleSeed.hasFlexibleDays);
  const [dayOverrides, setDayOverrides] = useState<CommitmentDayOverrides>(
    () => ruleSeed.dayOverrides,
  );

  // Estado exclusivo do modo "Prova / Prazo" (meta de estudo com prazo para otimização)
  const [goalDuration, setGoalDuration] = useState("120");
  const [goalPriority, setGoalPriority] = useState("4");
  const [goalDeadlineTime, setGoalDeadlineTime] = useState("21:00");

  const [submitting, setSubmitting] = useState(false);
  const [apiError, setApiError] = useState<ApiError | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [pendingForce, setPendingForce] = useState<PendingForceAction>(null);

  const defaultDayOverride: CommitmentDayOverride = {
    startTime,
    endTime,
    modality,
    commuteBeforeMinutes: modality === "remoto" ? 0 : Number(bufferBefore) || 0,
    commuteAfterMinutes: modality === "remoto" ? 0 : Number(bufferAfter) || 0,
  };

  function toggleWeekday(dayIndex: number) {
    setWeekdays((prev) => {
      const next = prev.includes(dayIndex)
        ? prev.filter((d) => d !== dayIndex)
        : [...prev, dayIndex].sort((a, b) => a - b);
      if (next.length < 2) {
        setHasFlexibleDays(false);
      }
      return next;
    });
  }

  function handleToggleFlexibleDays(checked: boolean) {
    setHasFlexibleDays(checked);
  }

  function handleChangeOverride(code: WeekdayCode, next: CommitmentDayOverride) {
    setDayOverrides((cur) => ({ ...cur, [code]: next }));
  }

  function validateLocally(): string | null {
    if (!label.trim()) {
      return createMode === "goal"
        ? "Informe o nome da prova, entrega ou estudo."
        : "Informe um título para o compromisso.";
    }

    if (!isEditing && createMode === "goal") {
      const mins = Number(goalDuration);
      if (!Number.isInteger(mins) || mins < 15 || mins > 10080) {
        return "O tempo de estudo deve estar entre 15 e 10080 minutos.";
      }
      if (!dateKey || !goalDeadlineTime) {
        return "Informe a data e a hora limite do prazo.";
      }
      return null;
    }

    if (showWeeklyFields) {
      const effectiveStartDate = isEditingSeries ? ruleStartDate : dateKey;
      if (weekdays.length === 0) return "Selecione pelo menos um dia da semana.";
      if (untilDate !== null) {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(untilDate)) {
          return "Escolha uma data final válida para a repetição.";
        }
        if (effectiveStartDate && untilDate < effectiveStartDate) {
          return "A data final deve ser igual ou posterior à data inicial.";
        }
      }
    } else if (!dateKey) {
      return "Selecione a data do compromisso.";
    }

    if (!startTime || !endTime) return "Informe o horário de início e término.";
    if (endTime <= startTime) {
      return "O horário de término deve ser posterior ao horário de início.";
    }
    const before = modality === "remoto" ? 0 : Number(bufferBefore);
    const after = modality === "remoto" ? 0 : Number(bufferAfter);
    if (Number.isNaN(before) || before < 0 || before > 180) {
      return "O deslocamento de ida deve estar entre 0 e 180 minutos.";
    }
    if (Number.isNaN(after) || after < 0 || after > 180) {
      return "O deslocamento de volta deve estar entre 0 e 180 minutos.";
    }

    if (showWeeklyFields && hasFlexibleDays && weekdays.length >= 2) {
      for (const wd of [...weekdays].sort((a, b) => a - b)) {
        const dayInfo = WEEKDAYS[wd];
        if (!dayInfo) continue;
        const entry = dayOverrides[dayInfo.code] ?? defaultDayOverride;
        if (!entry.startTime || !entry.endTime) {
          return `${dayInfo.short}: informe o horário de início e término.`;
        }
        if (entry.endTime <= entry.startTime) {
          return `${dayInfo.short}: o término deve ser posterior ao início.`;
        }
        const entryBefore = entry.modality === "remoto" ? 0 : entry.commuteBeforeMinutes;
        const entryAfter = entry.modality === "remoto" ? 0 : entry.commuteAfterMinutes;
        if (
          Number.isNaN(entryBefore) ||
          entryBefore < 0 ||
          entryBefore > 180 ||
          Number.isNaN(entryAfter) ||
          entryAfter < 0 ||
          entryAfter > 180
        ) {
          return `${dayInfo.short}: deslocamento deve estar entre 0 e 180 minutos.`;
        }
      }
    }

    return null;
  }

  function buildRulePayload(): ScheduleRuleCreate {
    const sorted = Array.from(new Set(weekdays)).sort((a, b) => a - b);
    const day_entries: RecurrenceDayEntry[] = [];
    for (const wd of sorted) {
      const code = weekdayCodeFromIndex(wd);
      if (!code) continue;
      const entry = hasFlexibleDays && dayOverrides[code] ? dayOverrides[code] : defaultDayOverride;
      day_entries.push({
        weekday: code,
        start_time: toApiTime(entry.startTime),
        end_time: toApiTime(entry.endTime),
        modality: entry.modality,
        buffer_before_minutes: entry.modality === "remoto" ? 0 : entry.commuteBeforeMinutes,
        buffer_after_minutes: entry.modality === "remoto" ? 0 : entry.commuteAfterMinutes,
      });
    }

    const startDate = (isEditingSeries ? ruleStartDate : dateKey) || initialDraft.dateKey;
    let resolvedUntil: string | null = null;
    if (untilDate) {
      resolvedUntil = untilDate;
    } else if (durationWeeks !== null && durationWeeks > 0 && startDate) {
      resolvedUntil = addDaysToKey(startDate, durationWeeks * 7 - 1);
    }

    return {
      label: label.trim(),
      kind,
      fixed,
      allow_overlap: allowOverlap,
      start_date: startDate || null,
      until_date: resolvedUntil,
      day_entries,
    };
  }

  function buildRuleUpdatePayload(): ScheduleRuleUpdate {
    const rulePayload = buildRulePayload();
    return {
      label: rulePayload.label,
      kind: rulePayload.kind,
      fixed: rulePayload.fixed,
      allow_overlap: rulePayload.allow_overlap,
      start_date: rulePayload.start_date,
      until_date: rulePayload.until_date,
      clear_until_date: rulePayload.until_date === null,
      day_entries: rulePayload.day_entries,
    };
  }

  async function submitSave(forceFixed: boolean) {
    const validationMsg = validateLocally();
    if (validationMsg) {
      setLocalError(validationMsg);
      if (!label.trim()) {
        document.getElementById(`${formId}-label`)?.focus();
      } else if (!dateKey && (isEditing || createMode === "once")) {
        document.getElementById(`${formId}-date`)?.focus();
      } else if (!startTime) {
        document.getElementById(`${formId}-start`)?.focus();
      } else if (!endTime || endTime <= startTime) {
        document.getElementById(`${formId}-end`)?.focus();
      }
      return;
    }

    if (!isEditing && createMode === "goal" && onAddGoal) {
      const trimmed = label.trim();
      const mins = Number(goalDuration);
      const prio = Number(goalPriority);
      const slug = trimmed
        .toLowerCase()
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "")
        .slice(0, 32);
      const uniqueId = `${slug || "meta"}-${Date.now().toString(36).slice(-4)}`;
      onAddGoal({
        goal_id: uniqueId,
        title: trimmed,
        duration_minutes: mins,
        deadline: buildZonedIso(dateKey, goalDeadlineTime, preferences.timezone),
        priority: Math.min(5, Math.max(1, prio || 4)),
      });
      onClose();
      return;
    }

    setLocalError(null);
    setApiError(null);
    setSubmitting(true);

    try {
      if (editingItem) {
        if (isEditingSeries && editingRule) {
          const updatePayload = buildRuleUpdatePayload();
          await api.schedule.updateRule(editingRule.rule_id, updatePayload, { forceFixed });
          onSaved(`Série “${updatePayload.label ?? editingItem.label}” atualizada.`);
        } else {
          const payload = {
            label: label.trim(),
            kind,
            start: buildZonedIso(dateKey, startTime, preferences.timezone),
            end: buildZonedIso(dateKey, endTime, preferences.timezone),
            fixed,
            modality,
            allow_overlap: allowOverlap,
            buffer_before_minutes: modality === "remoto" ? 0 : Number(bufferBefore) || 0,
            buffer_after_minutes: modality === "remoto" ? 0 : Number(bufferAfter) || 0,
          };
          const scope = isRecurringItem ? recurringScope : undefined;
          await api.schedule.update(editingItem.item_id, payload, { forceFixed, scope });
          const msg =
            isRecurringItem && recurringScope === "series"
              ? `Série “${payload.label}” atualizada.`
              : isRecurringItem
                ? `Compromisso “${payload.label}” atualizado só neste dia.`
                : `Compromisso “${payload.label}” atualizado.`;
          onSaved(msg);
        }
      } else if (createMode === "weekly") {
        const rulePayload = buildRulePayload();
        await api.schedule.createRule(rulePayload);
        onSaved(`Compromisso recorrente “${rulePayload.label}” adicionado à agenda.`);
      } else {
        const payload = {
          label: label.trim(),
          kind,
          start: buildZonedIso(dateKey, startTime, preferences.timezone),
          end: buildZonedIso(dateKey, endTime, preferences.timezone),
          fixed,
          modality,
          allow_overlap: allowOverlap,
          buffer_before_minutes: modality === "remoto" ? 0 : Number(bufferBefore) || 0,
          buffer_after_minutes: modality === "remoto" ? 0 : Number(bufferAfter) || 0,
        };
        await api.schedule.create(payload);
        onSaved(`Compromisso “${payload.label}” adicionado à agenda.`);
      }
      onClose();
    } catch (err) {
      const error = isApiError(err)
        ? err
        : new ApiError(0, "unknown", "Não foi possível salvar o compromisso.");
      setApiError(error);
      if (error.kind === "conflict" && classifyConflictError(error.message) === "fixed") {
        setPendingForce("update");
      } else {
        setPendingForce(null);
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function submitDelete(forceFixed: boolean) {
    if (!editingItem) return;

    setLocalError(null);
    setApiError(null);
    setSubmitting(true);

    try {
      const scope = isRecurringItem ? recurringScope : undefined;
      await api.schedule.remove(editingItem.item_id, { forceFixed, scope });
      const msg =
        isRecurringItem && recurringScope === "series"
          ? `Série “${editingItem.label}” removida da agenda.`
          : isRecurringItem
            ? `Ocorrência de “${editingItem.label}” removida.`
            : `Compromisso “${editingItem.label}” removido da agenda.`;
      onSaved(msg);
      onClose();
    } catch (err) {
      const error = isApiError(err)
        ? err
        : new ApiError(0, "unknown", "Não foi possível remover o compromisso.");
      setApiError(error);
      if (error.kind === "conflict" && classifyConflictError(error.message) === "fixed") {
        setPendingForce("delete");
      } else {
        setPendingForce(null);
      }
    } finally {
      setSubmitting(false);
    }
  }

  function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitSave(false);
  }

  const conflictKind =
    apiError?.kind === "conflict" ? classifyConflictError(apiError.message) : null;
  const fieldError = (name: string) =>
    apiError?.fieldErrors.find((item) => item.field.includes(name))?.message;

  const sleepStart = preferences.sleep_start.slice(0, 5);
  const sleepEnd = preferences.sleep_end.slice(0, 5);
  const occurrenceLabel = editingItem?.occurrence_date
    ? formatDayHeader(editingItem.occurrence_date).dayMonth
    : dateKey
      ? formatDayHeader(dateKey).dayMonth
      : "";

  function handleRadioGroupKeyDown<T extends string>(
    event: KeyboardEvent<HTMLButtonElement>,
    options: readonly T[],
    currentValue: T,
    onSelect: (next: T) => void,
  ) {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const index = options.indexOf(currentValue);
    const delta = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : -1;
    const next = options[(index + delta + options.length) % options.length];
    if (next) {
      onSelect(next);
      const group = event.currentTarget.parentElement;
      const buttons = group?.querySelectorAll<HTMLButtonElement>('[role="radio"]');
      buttons?.[(index + delta + options.length) % options.length]?.focus();
    }
  }

  return (
    <DialogContent className="max-h-[90dvh] overflow-y-auto overscroll-contain sm:max-w-lg">
      <DialogHeader>
        <DialogTitle>
          {editingItem ? "Editar compromisso" : "Novo compromisso"}
        </DialogTitle>
        <DialogDescription>
          Seu horário de descanso (
          <span className="font-mono tabular-nums">
            {sleepStart}–{sleepEnd}
          </span>
          ) permanece sempre protegido.
        </DialogDescription>
      </DialogHeader>

      <form id={formId} onSubmit={handleFormSubmit} className="flex flex-col gap-4" noValidate>
        {/* Seletor de modo no cadastro: Data única | Toda semana | Prova / Prazo */}
        {!isEditing ? (
          <div
            role="radiogroup"
            aria-label="Tipo de cadastro"
            className={cn(
              "grid gap-1 rounded-lg border bg-muted/40 p-1",
              onAddGoal ? "grid-cols-3" : "grid-cols-2",
            )}
          >
            {(
              onAddGoal
                ? ([
                    { value: "once", label: "Data única" },
                    { value: "weekly", label: "Toda semana" },
                    { value: "goal", label: "Meta de estudo" },
                  ] as const)
                : ([
                    { value: "once", label: "Data única" },
                    { value: "weekly", label: "Toda semana" },
                  ] as const)
            ).map((option) => {
              const active = createMode === option.value;
              const modeOptions: readonly CreateMode[] = onAddGoal
                ? ["once", "weekly", "goal"]
                : ["once", "weekly"];
              return (
                <button
                  key={option.value}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  onClick={() => {
                    setCreateMode(option.value);
                    setLocalError(null);
                  }}
                  onKeyDown={(event) =>
                    handleRadioGroupKeyDown(event, modeOptions, createMode, (v) => {
                      setCreateMode(v);
                      setLocalError(null);
                    })
                  }
                  className={cn(
                    "min-h-11 rounded-md px-2 text-xs font-medium transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:px-3 sm:text-sm",
                    active
                      ? "bg-card text-foreground shadow-xs"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {option.label}
                </button>
              );
            })}
          </div>
        ) : null}

        {/* Seletor de escopo na edição/remoção de ocorrência recorrente */}
        {isRecurringItem ? (
          <div className="flex flex-col gap-2 rounded-lg border bg-muted/30 p-3">
            <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              <Repeat aria-hidden className="size-3.5 shrink-0" />
              <span>Compromisso recorrente — aplicar alteração ou remoção em:</span>
            </div>
            <div
              role="radiogroup"
              aria-label="Escopo da alteração"
              className="grid grid-cols-2 gap-1 rounded-lg border bg-background p-1"
            >
              {(
                [
                  { value: "occurrence", label: "Só este dia" },
                  { value: "series", label: "Toda a série" },
                ] as const
              ).map((option) => {
                const active = recurringScope === option.value;
                return (
                  <button
                    key={option.value}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={() => {
                      setRecurringScope(option.value);
                      setPendingForce(null);
                      setApiError(null);
                    }}
                    onKeyDown={(event) =>
                      handleRadioGroupKeyDown(
                        event,
                        ["occurrence", "series"] as const,
                        recurringScope,
                        (v) => {
                          setRecurringScope(v);
                          setPendingForce(null);
                          setApiError(null);
                        },
                      )
                    }
                    className={cn(
                      "min-h-11 rounded-md px-3 text-sm font-medium transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                      active
                        ? "bg-accent text-accent-foreground shadow-xs"
                        : "text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
            <p className="text-xs text-muted-foreground">
              {recurringScope === "occurrence"
                ? `Altera ou remove apenas a ocorrência de ${occurrenceLabel || "hoje"}.`
                : "Permite alterar dias da semana, horários flexíveis por dia e período de toda a série, ou removê-la por completo."}
            </p>
          </div>
        ) : null}

        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${formId}-label`}>
            {!isEditing && createMode === "goal" ? "Prova, entrega ou meta de estudo" : "Título"}
          </Label>
          <Input
            id={`${formId}-label`}
            name="label"
            autoComplete="off"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder={
              !isEditing && createMode === "goal"
                ? "Ex.: Prova P2 de Cálculo, Entrega do Projeto ou Revisão…"
                : !isEditing && createMode === "weekly"
                  ? "Ex.: Aula de Econometria ou Residência…"
                  : "Ex.: Prova de Circuitos, Aula extra ou Reunião…"
            }
            maxLength={200}
            aria-invalid={Boolean(fieldError("label") || (localError && !label.trim()))}
            aria-describedby={fieldError("label") ? `${formId}-label-error` : undefined}
            required
          />
          {fieldError("label") ? (
            <p
              id={`${formId}-label-error`}
              role="alert"
              className="text-xs text-destructive-subtle-foreground"
            >
              {fieldError("label")}
            </p>
          ) : null}
        </div>

        {!isEditing && createMode === "goal" ? (
          <div className="flex flex-col gap-3.5">
            <p className="rounded-lg border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
              Adiciona uma meta com prazo e tempo de preparo em <strong>Planejar</strong> para o
              Vezo distribuir blocos de estudo nos seus espaços livres. Para marcar o horário exato
              de uma prova na agenda, use <strong>Data única</strong>.
            </p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${formId}-goal-dur`}>Tempo de preparo (min)</Label>
                <Input
                  id={`${formId}-goal-dur`}
                  name="goal_duration"
                  type="number"
                  inputMode="numeric"
                  min={15}
                  max={10080}
                  step={15}
                  value={goalDuration}
                  onChange={(e) => setGoalDuration(e.target.value)}
                  className="font-mono tabular-nums"
                />
              </div>
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${formId}-goal-prio`}>Prioridade</Label>
                <select
                  id={`${formId}-goal-prio`}
                  name="goal_priority"
                  value={goalPriority}
                  onChange={(e) => setGoalPriority(e.target.value)}
                  className="h-11 w-full min-w-0 rounded-lg border border-input bg-card px-3 text-base text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
                >
                  <option value="5">5 — Crítica</option>
                  <option value="4">4 — Alta</option>
                  <option value="3">3 — Média</option>
                  <option value="2">2 — Normal</option>
                  <option value="1">1 — Baixa</option>
                </select>
              </div>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${formId}-date`}>Data da prova / prazo</Label>
                <Input
                  id={`${formId}-date`}
                  name="date"
                  type="date"
                  value={dateKey}
                  onChange={(e) => setDateKey(e.target.value)}
                  className="font-mono tabular-nums"
                  required
                />
              </div>
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${formId}-goal-time`}>Hora limite</Label>
                <TimePickerField
                  id={`${formId}-goal-time`}
                  label="Hora limite"
                  value={goalDeadlineTime}
                  onChange={setGoalDeadlineTime}
                />
              </div>
            </div>
          </div>
        ) : (
          <>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor={`${formId}-kind`}>Categoria</Label>
            <select
              id={`${formId}-kind`}
              name="kind"
              value={kind}
              onChange={(e) => {
                const nextKind = e.target.value as Exclude<ScheduleItemKind, "sleep">;
                setKind(nextKind);
                if (nextKind === "study") setFixed(false);
              }}
              className="h-11 w-full min-w-0 rounded-lg border border-input bg-card px-3 text-base text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              {EDITABLE_KINDS.map((k) => (
                <option key={k} value={k}>
                  {KIND_LABELS[k]}
                </option>
              ))}
            </select>
          </div>

          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor={`${formId}-date`}>
              {showWeeklyFields ? "A partir de" : "Data"}
            </Label>
            <Input
              id={`${formId}-date`}
              name="date"
              type="date"
              value={isEditingSeries ? ruleStartDate : dateKey}
              onChange={(e) => {
                if (isEditingSeries) {
                  setRuleStartDate(e.target.value);
                } else {
                  setDateKey(e.target.value);
                }
              }}
              aria-invalid={Boolean(fieldError("start") || fieldError("start_date"))}
              className="font-mono tabular-nums"
              required
            />
          </div>
        </div>

        {/* Grade de dias + período de repetição quando "Toda semana" ou editando "Toda a série" */}
        {showWeeklyFields ? (
          <div className="flex flex-col gap-4">
            <WeekdayToggleGrid selected={weekdays} onToggle={toggleWeekday} />
            <RecurrencePeriodField
              durationWeeks={durationWeeks}
              untilDate={untilDate}
              minDateKey={(isEditingSeries ? ruleStartDate : dateKey) || initialDraft.dateKey}
              onChange={({ durationWeeks: nextWeeks, untilDate: nextUntil }) => {
                setDurationWeeks(nextWeeks);
                setUntilDate(nextUntil);
              }}
            />
          </div>
        ) : null}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor={`${formId}-start`}>
              {showWeeklyFields && hasFlexibleDays ? "Início padrão" : "Início"}
            </Label>
            <TimePickerField
              id={`${formId}-start`}
              label="Início"
              value={startTime}
              onChange={setStartTime}
              invalid={Boolean(fieldError("start") || fieldError("start_time"))}
            />
          </div>

          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor={`${formId}-end`}>
              {showWeeklyFields && hasFlexibleDays ? "Término padrão" : "Término"}
            </Label>
            <TimePickerField
              id={`${formId}-end`}
              label="Término"
              value={endTime}
              onChange={setEndTime}
              invalid={Boolean(
                fieldError("end") ||
                  fieldError("end_time") ||
                  (startTime && endTime && endTime <= startTime),
              )}
            />
          </div>
        </div>

        {/* Horários/modalidades flexíveis por dia logo abaixo dos horários padrão */}
        {showWeeklyFields && weekdays.length >= 2 ? (
          <FlexibleDaysOverrideSection
            weekdays={weekdays}
            enabled={hasFlexibleDays}
            overrides={dayOverrides}
            defaults={defaultDayOverride}
            onToggleEnabled={handleToggleFlexibleDays}
            onChangeOverride={handleChangeOverride}
          />
        ) : null}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor={`${formId}-modality`}>
              {showWeeklyFields && hasFlexibleDays ? "Modalidade padrão" : "Modalidade"}
            </Label>
            <select
              id={`${formId}-modality`}
              name="modality"
              value={modality}
              onChange={(e) => {
                const next = e.target.value as ScheduleModality;
                setModality(next);
                if (next === "remoto") {
                  setBufferBefore("0");
                  setBufferAfter("0");
                }
              }}
              className="h-11 w-full min-w-0 rounded-lg border border-input bg-card px-3 text-base text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              {MODALITY_OPTIONS.map((m) => (
                <option key={m} value={m}>
                  {MODALITY_LABELS[m]}
                </option>
              ))}
            </select>
          </div>

          <div className="flex min-w-0 flex-col justify-end text-xs text-muted-foreground">
            {modality === "remoto"
              ? "Compromissos remotos não reservam tempo de deslocamento."
              : "Presencial e híbrido permitem informar deslocamento de ida e volta."}
          </div>
        </div>

        {modality !== "remoto" ? (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${formId}-buf-before`}>
                Deslocamento ida / antes (min)
              </Label>
              <Input
                id={`${formId}-buf-before`}
                name="buffer_before_minutes"
                type="number"
                inputMode="numeric"
                min={0}
                max={180}
                value={bufferBefore}
                onChange={(e) => setBufferBefore(e.target.value)}
                className="font-mono tabular-nums"
              />
            </div>
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${formId}-buf-after`}>
                Deslocamento volta / depois (min)
              </Label>
              <Input
                id={`${formId}-buf-after`}
                name="buffer_after_minutes"
                type="number"
                inputMode="numeric"
                min={0}
                max={180}
                value={bufferAfter}
                onChange={(e) => setBufferAfter(e.target.value)}
                className="font-mono tabular-nums"
              />
            </div>
          </div>
        ) : null}

        <label
          htmlFor={`${formId}-fixed`}
          className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm has-[:checked]:border-primary has-[:checked]:bg-accent has-[:focus-visible]:border-ring has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50"
        >
          <input
            id={`${formId}-fixed`}
            type="checkbox"
            checked={fixed}
            onChange={(e) => setFixed(e.target.checked)}
            className="mt-0.5 size-5 shrink-0 accent-primary"
          />
          <span>
            <strong>Compromisso fixo</strong> — o Vezo nunca move este horário ao otimizar ou
            rebalancear sua semana.
          </span>
        </label>

        <label
          htmlFor={`${formId}-overlap`}
          className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm has-[:checked]:border-primary has-[:checked]:bg-accent has-[:focus-visible]:border-ring has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50"
        >
          <input
            id={`${formId}-overlap`}
            type="checkbox"
            checked={allowOverlap}
            onChange={(e) => setAllowOverlap(e.target.checked)}
            className="mt-0.5 size-5 shrink-0 accent-primary"
          />
          <span>
            <strong>Pode ocorrer em paralelo</strong> — permite coexistir com outro compromisso no
            mesmo horário sem marcar conflito.
          </span>
        </label>
          </>
        )}

        {localError ? (
          <Alert variant="destructive">
            <AlertTriangle aria-hidden />
            <AlertTitle>Revise os campos</AlertTitle>
            <AlertDescription>{localError}</AlertDescription>
          </Alert>
        ) : null}

        {apiError && conflictKind === "sleep" ? (
          <Alert variant="destructive">
            <ShieldAlert aria-hidden />
            <AlertTitle>
              Bloqueado: sono protegido (
              <span className="font-mono tabular-nums">
                {sleepStart}–{sleepEnd}
              </span>
              )
            </AlertTitle>
            <AlertDescription className="flex flex-col gap-2">
              <span>{apiError.message}</span>
              <span>
                Ajuste o horário do compromisso ou edite sua janela de descanso em{" "}
                <Link href="/ajustes" className="font-semibold underline underline-offset-4">
                  Ajustes
                </Link>
                .
              </span>
            </AlertDescription>
          </Alert>
        ) : null}

        {apiError && conflictKind === "fixed" && pendingForce ? (
          <Alert variant="warning">
            <Lock aria-hidden />
            <AlertTitle>Confirmação dupla — compromisso fixo protegido</AlertTitle>
            <AlertDescription className="flex flex-col gap-3">
              <span>
                {apiError.message} Confirme explicitamente abaixo se realmente deseja{" "}
                {pendingForce === "delete"
                  ? isRecurringItem && recurringScope === "series"
                    ? "remover toda a série fixa"
                    : "remover este compromisso fixo"
                  : isRecurringItem && recurringScope === "series"
                    ? "alterar toda a série fixa"
                    : "alterar este compromisso fixo"}
                .
              </span>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  disabled={submitting}
                  onClick={() =>
                    pendingForce === "delete"
                      ? void submitDelete(true)
                      : void submitSave(true)
                  }
                >
                  {pendingForce === "delete"
                    ? isRecurringItem && recurringScope === "series"
                      ? "Confirmar remoção da série"
                      : "Confirmar remoção de item fixo"
                    : isRecurringItem && recurringScope === "series"
                      ? "Confirmar alteração da série"
                      : "Confirmar alteração de item fixo"}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setPendingForce(null);
                    setApiError(null);
                  }}
                >
                  Cancelar
                </Button>
              </div>
            </AlertDescription>
          </Alert>
        ) : null}

        {apiError && conflictKind !== "sleep" && !(conflictKind === "fixed" && pendingForce) ? (
          <Alert variant="destructive">
            <AlertTriangle aria-hidden />
            <AlertTitle>
              {apiError.kind === "validation"
                ? "Revise os campos"
                : "Não foi possível concluir"}
            </AlertTitle>
            <AlertDescription>{apiError.message}</AlertDescription>
          </Alert>
        ) : null}
      </form>

      <DialogFooter className="sm:items-center sm:justify-between">
        {editingItem ? (
          <Button
            type="button"
            variant="destructive"
            disabled={submitting}
            onClick={() => void submitDelete(false)}
            className="w-full sm:mr-auto sm:w-auto"
          >
            <Trash2 aria-hidden />
            {isRecurringItem && recurringScope === "series" ? "Remover série" : "Remover"}
          </Button>
        ) : null}

        <div className="flex flex-col-reverse gap-2 sm:ml-auto sm:flex-row">
          <Button
            type="button"
            variant="outline"
            disabled={submitting}
            onClick={onClose}
            className="w-full sm:w-auto"
          >
            Cancelar
          </Button>
          <Button
            type="submit"
            form={formId}
            disabled={submitting}
            className="w-full sm:w-auto"
          >
            {submitting ? (
              <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
            ) : null}
            {submitting
              ? "Salvando…"
              : editingItem
                ? isRecurringItem && recurringScope === "series"
                  ? "Salvar na série"
                  : "Salvar alterações"
                : createMode === "goal"
                  ? "Salvar prova / prazo"
                  : createMode === "weekly"
                    ? "Adicionar série semanal"
                    : "Adicionar compromisso"}
          </Button>
        </div>
      </DialogFooter>
    </DialogContent>
  );
}
