/**
 * Modelo do onboarding (TASK-F1-02): rascunho local, validações de cliente,
 * cenário de exemplo e conversão para os contratos da API FastAPI.
 *
 * Regras de privacidade (LGPD — minimização):
 * - O rascunho de preenchimento pode usar `sessionStorage` (apenas na aba atual,
 *   nunca `localStorage`, nunca tokens ou dados pessoais identificáveis) e é
 *   apagado ao concluir o onboarding ou revogar a sessão.
 * - O cenário de exemplo é 100% fictício (sem nomes, matrícula ou instituição).
 * - Toda regra de agenda (sono protegido, conflitos) é decidida pelo backend;
 *   aqui só validamos formato, duração sustentável de sono e coerência básica.
 */

import type { FieldError } from "@/lib/api";
import type {
  PreferencesUpdateRequest,
  RecurrenceDayEntry,
  ScheduleItemCreate,
  ScheduleModality,
  ScheduleRuleCreate,
  SessionCreateRequest,
  SessionPreferences,
  WeekdayCode,
} from "@/types/api";

import {
  MODALITY_LABELS,
  addDaysToKey,
  buildZonedIso,
  formatDayHeader,
} from "../routine/schedule-utils";

// ---------------------------------------------------------------------------
// Tipos do rascunho
// ---------------------------------------------------------------------------

export const DEFAULT_TIMEZONE = "America/Sao_Paulo";

/** Tipos aceitos no onboarding. */
export type CommitmentKind = "class" | "work" | "commute" | "other";

/** Frequência do compromisso no onboarding: recorrente na semana ou em data única. */
export type CommitmentFrequency = "weekly" | "once";

export interface WellbeingDraft {
  timezone: string;
  /** "HH:MM" */
  sleepStart: string;
  /** "HH:MM" */
  sleepEnd: string;
  maxBlockMinutes: number;
  bufferMinutes: number;
}

export interface CommitmentDayOverride {
  /** "HH:MM" */
  startTime: string;
  /** "HH:MM" */
  endTime: string;
  modality: ScheduleModality;
  commuteBeforeMinutes: number;
  commuteAfterMinutes: number;
}

export type CommitmentDayOverrides = Partial<Record<WeekdayCode, CommitmentDayOverride>>;

export interface CommitmentDraft {
  id: string;
  kind: CommitmentKind;
  label: string;
  recurrenceMode: CommitmentFrequency;
  /** Índices 0 (domingo) a 6 (sábado) — usado quando recurrenceMode === "weekly". */
  weekdays: number[];
  /** Data específica "YYYY-MM-DD" (usada quando recurrenceMode === "once"). */
  dateKey: string;
  /** Duração em semanas (`null` = contínuo/sem fim definido; ex.: 4, 8, 16). */
  durationWeeks: number | null;
  /** Data final inclusiva "YYYY-MM-DD" quando o usuário escolhe "Até uma data…". */
  untilDate: string | null;
  /** "HH:MM" (horário padrão para dias sem override). */
  startTime: string;
  /** "HH:MM" (horário padrão para dias sem override). */
  endTime: string;
  modality: ScheduleModality;
  allowOverlap: boolean;
  /** Deslocamento / margem antes do compromisso em minutos (0 a 180). */
  bufferBeforeMinutes: number;
  /** Deslocamento / margem depois do compromisso em minutos (0 a 180). */
  bufferAfterMinutes: number;
  /** Habilita customização de horário/modalidade/deslocamento por dia quando há >= 2 dias. */
  hasFlexibleDays?: boolean;
  dayOverrides?: CommitmentDayOverrides;
}

export type StepId = "consent" | "wellbeing" | "commitments" | "review";

export const STEPS: readonly { id: StepId; title: string; short: string }[] = [
  { id: "consent", title: "Transparência e consentimento", short: "Privacidade" },
  { id: "wellbeing", title: "Sono e ritmo de estudo", short: "Bem-estar" },
  { id: "commitments", title: "Compromissos fixos", short: "Agenda" },
  { id: "review", title: "Revisar antes de salvar", short: "Revisão" },
] as const;

export const KIND_OPTIONS: readonly { value: CommitmentKind; label: string; hint: string }[] = [
  { value: "class", label: "Aula", hint: "Disciplinas, residência, laboratórios ou monitorias" },
  { value: "work", label: "Trabalho", hint: "Emprego, estágio, tradução ou plantão" },
  { value: "other", label: "Outro compromisso", hint: "Provas, consultas, entregas ou eventos" },
] as const;

export const KIND_LABEL: Record<CommitmentKind, string> = {
  class: "Aula",
  work: "Trabalho",
  commute: "Deslocamento",
  other: "Outro compromisso",
};

export const FREQUENCY_OPTIONS: readonly {
  value: CommitmentFrequency;
  label: string;
  hint: string;
}[] = [
  { value: "weekly", label: "Toda semana", hint: "Repete nos dias escolhidos" },
  { value: "once", label: "Data específica", hint: "Prova, consulta ou evento pontual" },
] as const;

export const WEEKDAYS: readonly {
  index: number;
  code: WeekdayCode;
  short: string;
  long: string;
}[] = [
  { index: 0, code: "sun", short: "Dom", long: "domingo" },
  { index: 1, code: "mon", short: "Seg", long: "segunda-feira" },
  { index: 2, code: "tue", short: "Ter", long: "terça-feira" },
  { index: 3, code: "wed", short: "Qua", long: "quarta-feira" },
  { index: 4, code: "thu", short: "Qui", long: "quinta-feira" },
  { index: 5, code: "fri", short: "Sex", long: "sexta-feira" },
  { index: 6, code: "sat", short: "Sáb", long: "sábado" },
] as const;

export type RecurrencePeriodPreset = "continuous" | "4w" | "8w" | "16w" | "until";

export const RECURRENCE_PERIOD_OPTIONS: readonly {
  value: RecurrencePeriodPreset;
  label: string;
  weeks: number | null;
}[] = [
  { value: "continuous", label: "Contínuo", weeks: null },
  { value: "4w", label: "4 semanas", weeks: 4 },
  { value: "8w", label: "8 semanas", weeks: 8 },
  { value: "16w", label: "Semestre (16 sem.)", weeks: 16 },
  { value: "until", label: "Até data…", weeks: null },
] as const;

const VALID_WEEKDAY_CODES = new Set<WeekdayCode>(WEEKDAYS.map((w) => w.code));

export function weekdayCodeFromIndex(index: number): WeekdayCode | null {
  return WEEKDAYS[index]?.code ?? null;
}

export const MAX_BLOCK_OPTIONS = [30, 45, 60, 90, 120] as const;
export const BUFFER_OPTIONS = [0, 10, 15, 30] as const;

/** Fusos brasileiros mais comuns com rótulos amigáveis; o valor interno segue padrão IANA. */
const BRAZIL_TIMEZONES: readonly { value: string; label: string }[] = [
  { value: "America/Sao_Paulo", label: "Horário de Brasília" },
  { value: "America/Manaus", label: "Amazonas" },
  { value: "America/Cuiaba", label: "Mato Grosso" },
  { value: "America/Belem", label: "Pará" },
  { value: "America/Fortaleza", label: "Ceará" },
  { value: "America/Recife", label: "Pernambuco" },
  { value: "America/Bahia", label: "Bahia" },
  { value: "America/Rio_Branco", label: "Acre" },
  { value: "America/Noronha", label: "Fernando de Noronha" },
];

export function formatTimezoneLabel(value: string): string {
  return BRAZIL_TIMEZONES.find((item) => item.value === value)?.label ?? value;
}

export function timezoneOptions(current: string): { value: string; label: string }[] {
  const options = [...BRAZIL_TIMEZONES];
  const extras = [current, browserTimezone()].filter(
    (tz, index, all) => tz && all.indexOf(tz) === index,
  );
  for (const tz of extras) {
    if (!options.some((option) => option.value === tz)) {
      options.push({ value: tz, label: `${tz} (detectado)` });
    }
  }
  return options;
}

export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || DEFAULT_TIMEZONE;
  } catch {
    return DEFAULT_TIMEZONE;
  }
}

export function isValidTimezone(value: string): boolean {
  if (!value) return false;
  try {
    new Intl.DateTimeFormat("pt-BR", { timeZone: value });
    return true;
  } catch {
    return false;
  }
}

const hhmm = (value: string) => value.slice(0, 5);

export function initialWellbeing(prefs: SessionPreferences | null): WellbeingDraft {
  if (!prefs) {
    return {
      timezone: DEFAULT_TIMEZONE,
      sleepStart: "22:00",
      sleepEnd: "06:00",
      maxBlockMinutes: 60,
      bufferMinutes: 10,
    };
  }
  return {
    timezone: prefs.timezone,
    sleepStart: hhmm(prefs.sleep_start),
    sleepEnd: hhmm(prefs.sleep_end),
    maxBlockMinutes: prefs.max_block_minutes,
    bufferMinutes: prefs.buffer_minutes,
  };
}

let idCounter = 0;
export function newCommitmentId(): string {
  idCounter += 1;
  return `c${Date.now().toString(36)}${idCounter}`;
}

export function emptyCommitment(
  kind: CommitmentKind = "class",
  defaultDateKey = "",
): CommitmentDraft {
  return {
    id: newCommitmentId(),
    kind,
    label: "",
    recurrenceMode: kind === "other" ? "once" : "weekly",
    weekdays: [],
    dateKey: defaultDateKey,
    durationWeeks: null,
    untilDate: null,
    startTime: "",
    endTime: "",
    modality: "presencial",
    allowOverlap: false,
    bufferBeforeMinutes: 0,
    bufferAfterMinutes: 0,
    hasFlexibleDays: false,
    dayOverrides: {},
  };
}

/**
 * Cenário fictício de multijornada para teste rápido (estágio com deslocamento,
 * aulas noturnas e um compromisso pontual). Nenhum dado pessoal real.
 */
export function exampleScenario(defaultDateKey: string): CommitmentDraft[] {
  return [
    {
      id: newCommitmentId(),
      kind: "work",
      label: "Expediente de estágio",
      recurrenceMode: "weekly",
      weekdays: [1, 3, 5],
      dateKey: defaultDateKey,
      durationWeeks: null,
      untilDate: null,
      startTime: "07:00",
      endTime: "13:00",
      modality: "presencial",
      allowOverlap: false,
      bufferBeforeMinutes: 40,
      bufferAfterMinutes: 40,
      hasFlexibleDays: false,
      dayOverrides: {},
    },
    {
      id: newCommitmentId(),
      kind: "class",
      label: "Aula de Estatística",
      recurrenceMode: "weekly",
      weekdays: [2, 4],
      dateKey: defaultDateKey,
      durationWeeks: null,
      untilDate: null,
      startTime: "19:00",
      endTime: "21:30",
      modality: "presencial",
      allowOverlap: false,
      bufferBeforeMinutes: 30,
      bufferAfterMinutes: 30,
      hasFlexibleDays: false,
      dayOverrides: {},
    },
    {
      id: newCommitmentId(),
      kind: "other",
      label: "Consulta médica",
      recurrenceMode: "once",
      weekdays: [],
      dateKey: addDaysToKey(defaultDateKey, 2),
      durationWeeks: null,
      untilDate: null,
      startTime: "16:00",
      endTime: "17:00",
      modality: "presencial",
      allowOverlap: false,
      bufferBeforeMinutes: 20,
      bufferAfterMinutes: 20,
      hasFlexibleDays: false,
      dayOverrides: {},
    },
  ];
}

// ---------------------------------------------------------------------------
// Avaliação de janela de sono e proteção contra sobrecarga
// ---------------------------------------------------------------------------

const MINUTES_PER_DAY = 24 * 60;

export type SleepAssessmentLevel =
  | "blocked_same"
  | "blocked_short"
  | "blocked_long"
  | "overload"
  | "caution"
  | "healthy";

export interface SleepWindowAssessment {
  minutes: number;
  formattedDuration: string;
  activeMinutes: number;
  formattedActiveDuration: string;
  level: SleepAssessmentLevel;
}

function parseHHMMToMinutes(value: string): number | null {
  const match = /^(\d{2}):(\d{2})/.exec(value.trim());
  if (!match) return null;
  const hours = Number(match[1]);
  const mins = Number(match[2]);
  if (
    Number.isNaN(hours) ||
    Number.isNaN(mins) ||
    hours < 0 ||
    hours > 23 ||
    mins < 0 ||
    mins > 59
  ) {
    return null;
  }
  return hours * 60 + mins;
}

export function formatSleepDuration(minutes: number): string {
  if (minutes <= 0) return "0h";
  if (minutes < 60) return `${minutes}min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m === 0 ? `${h}h` : `${h}h${String(m).padStart(2, "0")}`;
}

/**
 * Calcula a duração cíclica (em minutos) entre `sleepStart` e `sleepEnd`,
 * tratando corretamente virada de meia-noite (ex.: 22:00 → 06:00 = 480 min).
 */
export function computeSleepDurationMinutes(sleepStart: string, sleepEnd: string): number {
  const start = parseHHMMToMinutes(sleepStart);
  const end = parseHHMMToMinutes(sleepEnd);
  if (start === null || end === null || start === end) return 0;
  const diff = end - start;
  return diff > 0 ? diff : MINUTES_PER_DAY + diff;
}

/**
 * Classifica a janela de sono em faixas de segurança e qualidade de vida:
 * - 0 min -> blocked_same
 * - < 4h (240 min) -> blocked_short
 * - > 14h (840 min) -> blocked_long
 * - 4h–5h59 (240..359) -> overload (exige confirmação consciente)
 * - 6h–6h59 (360..419) -> caution (dica informacional leve)
 * - 7h–14h (420..840) -> healthy
 */
export function assessSleepWindow(
  sleepStart: string,
  sleepEnd: string,
): SleepWindowAssessment {
  const minutes = computeSleepDurationMinutes(sleepStart, sleepEnd);
  const activeMinutes = Math.max(0, MINUTES_PER_DAY - minutes);
  let level: SleepAssessmentLevel;
  if (minutes === 0) {
    level = "blocked_same";
  } else if (minutes < 240) {
    level = "blocked_short";
  } else if (minutes > 840) {
    level = "blocked_long";
  } else if (minutes < 360) {
    level = "overload";
  } else if (minutes < 420) {
    level = "caution";
  } else {
    level = "healthy";
  }
  return {
    minutes,
    formattedDuration: formatSleepDuration(minutes),
    activeMinutes,
    formattedActiveDuration: formatSleepDuration(activeMinutes),
    level,
  };
}

/**
 * Calcula `sleepStart` correspondente a `hours` horas antes de `sleepEnd`,
 * arredondado para baixo em múltiplos de 5 min para garantir >= `hours` horas.
 */
export function suggestSleepStartForHours(sleepEnd: string, hours = 7): string {
  const end = parseHHMMToMinutes(sleepEnd);
  if (end === null) return "23:00";
  const raw = (end - hours * 60 + MINUTES_PER_DAY * 2) % MINUTES_PER_DAY;
  const rounded = Math.floor(raw / 5) * 5;
  const h = Math.floor(rounded / 60) % 24;
  const m = rounded % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

// ---------------------------------------------------------------------------
// Validações de cliente (formato e coerência — regras de agenda ficam no backend)
// ---------------------------------------------------------------------------

export type FieldErrors<K extends string> = Partial<Record<K, string>>;
export type WellbeingErrorField = keyof WellbeingDraft | "sleepOverload";

export function validateWellbeing(
  draft: WellbeingDraft,
  options: { overloadConfirmed?: boolean } = {},
): FieldErrors<WellbeingErrorField> {
  const errors: FieldErrors<WellbeingErrorField> = {};
  if (!isValidTimezone(draft.timezone)) errors.timezone = "Escolha um fuso horário válido.";
  if (!draft.sleepEnd) errors.sleepEnd = "Informe quando você costuma acordar.";
  if (!draft.sleepStart) errors.sleepStart = "Informe quando você costuma dormir.";
  if (draft.sleepStart && draft.sleepEnd) {
    const assessment = assessSleepWindow(draft.sleepStart, draft.sleepEnd);
    if (assessment.level === "blocked_same") {
      errors.sleepStart = "O horário de dormir precisa ser diferente do de acordar.";
    } else if (assessment.level === "blocked_short") {
      errors.sleepStart =
        "Configure pelo menos 4 horas de sono protegido para manter uma rotina sustentável.";
    } else if (assessment.level === "blocked_long") {
      errors.sleepStart =
        "A janela de sono passou de 14 horas. Verifique se os horários de acordar e dormir não estão invertidos.";
    } else if (assessment.level === "overload" && !options.overloadConfirmed) {
      errors.sleepOverload =
        "Confirme que está ciente do risco de sobrecarga ou ajuste sua janela para pelo menos 6 horas.";
    }
  }
  if (draft.maxBlockMinutes < 15 || draft.maxBlockMinutes > 240) {
    errors.maxBlockMinutes = "Escolha entre 15 e 240 minutos.";
  }
  if (draft.bufferMinutes < 0 || draft.bufferMinutes > 120) {
    errors.bufferMinutes = "Escolha entre 0 e 120 minutos.";
  }
  return errors;
}

// ---------------------------------------------------------------------------
// Rascunho efêmero em sessionStorage (nunca salva tokens nem PII)
// ---------------------------------------------------------------------------

export const ONBOARDING_DRAFT_STORAGE_KEY = "vezo:onboarding-draft-v1";
export const ONBOARDING_UPLOADED_FILES_KEY = "vezo:onboarding-uploaded-files";
export const ONBOARDING_UPLOAD_WARNINGS_KEY = "vezo:onboarding-upload-warnings";

export interface OnboardingDraftSnapshot {
  version: 2;
  stepIndex: number;
  consent: boolean;
  wellbeing: WellbeingDraft;
  overloadConfirmed: boolean;
  commitments: CommitmentDraft[];
}

function isValidCommitmentKind(value: unknown): value is CommitmentKind {
  return value === "class" || value === "work" || value === "commute" || value === "other";
}

function isValidModality(value: unknown): value is ScheduleModality {
  return value === "presencial" || value === "remoto" || value === "hibrido";
}

function clampMinutes(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value)
    ? Math.max(0, Math.min(180, Math.trunc(value)))
    : 0;
}

function sanitizeDayOverrides(raw: unknown): CommitmentDayOverrides {
  if (!raw || typeof raw !== "object") return {};
  const result: CommitmentDayOverrides = {};
  for (const [key, entry] of Object.entries(raw as Record<string, unknown>)) {
    if (!VALID_WEEKDAY_CODES.has(key as WeekdayCode)) continue;
    if (!entry || typeof entry !== "object") continue;
    const obj = entry as Record<string, unknown>;
    const modality = isValidModality(obj.modality) ? obj.modality : "presencial";
    result[key as WeekdayCode] = {
      startTime: typeof obj.startTime === "string" ? obj.startTime : "",
      endTime: typeof obj.endTime === "string" ? obj.endTime : "",
      modality,
      commuteBeforeMinutes: modality === "remoto" ? 0 : clampMinutes(obj.commuteBeforeMinutes),
      commuteAfterMinutes: modality === "remoto" ? 0 : clampMinutes(obj.commuteAfterMinutes),
    };
  }
  return result;
}

function sanitizeCommitment(raw: unknown, isLegacyV1: boolean): CommitmentDraft | null {
  if (!raw || typeof raw !== "object") return null;
  const item = raw as Record<string, unknown>;
  if (typeof item.id !== "string" || !item.id) return null;

  const rawMode = item.recurrenceMode ?? item.frequency;
  const recurrenceMode: CommitmentFrequency = rawMode === "once" ? "once" : "weekly";

  const rawWeekdays = Array.isArray(item.weekdays)
    ? item.weekdays.filter(
        (d): d is number => typeof d === "number" && Number.isInteger(d) && d >= 0 && d <= 6,
      )
    : [];
  // Na versão 1 do rascunho, 0=Seg..5=Sáb, 6=Dom. Na versão 2, 0=Dom..6=Sáb.
  const weekdays = Array.from(
    new Set(isLegacyV1 ? rawWeekdays.map((d) => (d + 1) % 7) : rawWeekdays),
  ).sort((a, b) => a - b);

  const durationWeeks =
    typeof item.durationWeeks === "number" &&
    Number.isInteger(item.durationWeeks) &&
    item.durationWeeks > 0 &&
    item.durationWeeks <= 104
      ? item.durationWeeks
      : null;

  const untilDate =
    typeof item.untilDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(item.untilDate)
      ? item.untilDate
      : null;

  const hasFlexibleDays = Boolean(item.hasFlexibleDays) && weekdays.length >= 2;
  const dayOverrides = sanitizeDayOverrides(item.dayOverrides);

  return {
    id: item.id,
    kind: isValidCommitmentKind(item.kind) ? item.kind : "class",
    label: typeof item.label === "string" ? item.label : "",
    recurrenceMode,
    weekdays,
    dateKey: typeof item.dateKey === "string" ? item.dateKey : "",
    durationWeeks,
    untilDate,
    startTime: typeof item.startTime === "string" ? item.startTime : "",
    endTime: typeof item.endTime === "string" ? item.endTime : "",
    modality: isValidModality(item.modality) ? item.modality : "presencial",
    allowOverlap: Boolean(item.allowOverlap),
    bufferBeforeMinutes: clampMinutes(item.bufferBeforeMinutes),
    bufferAfterMinutes: clampMinutes(item.bufferAfterMinutes),
    hasFlexibleDays,
    dayOverrides,
  };
}

export function loadOnboardingDraft(): OnboardingDraftSnapshot | null {
  try {
    if (typeof window === "undefined") return null;
    const raw = window.sessionStorage.getItem(ONBOARDING_DRAFT_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Record<string, unknown> | null;
    if (!parsed || (parsed.version !== 1 && parsed.version !== 2) || !parsed.wellbeing) {
      return null;
    }
    const isLegacyV1 = parsed.version === 1;
    const fallback = initialWellbeing(null);
    const wb = parsed.wellbeing as Partial<WellbeingDraft>;
    const wellbeing: WellbeingDraft = {
      timezone:
        typeof wb.timezone === "string" && isValidTimezone(wb.timezone)
          ? wb.timezone
          : fallback.timezone,
      sleepStart: typeof wb.sleepStart === "string" ? wb.sleepStart : fallback.sleepStart,
      sleepEnd: typeof wb.sleepEnd === "string" ? wb.sleepEnd : fallback.sleepEnd,
      maxBlockMinutes:
        typeof wb.maxBlockMinutes === "number" && Number.isFinite(wb.maxBlockMinutes)
          ? wb.maxBlockMinutes
          : fallback.maxBlockMinutes,
      bufferMinutes:
        typeof wb.bufferMinutes === "number" && Number.isFinite(wb.bufferMinutes)
          ? wb.bufferMinutes
          : fallback.bufferMinutes,
    };
    const rawStep = typeof parsed.stepIndex === "number" ? Math.trunc(parsed.stepIndex) : 0;
    const stepIndex = Math.max(0, Math.min(STEPS.length - 1, rawStep));
    const commitments = Array.isArray(parsed.commitments)
      ? parsed.commitments
          .map((entry) => sanitizeCommitment(entry, isLegacyV1))
          .filter((item): item is CommitmentDraft => item !== null)
      : [];
    return {
      version: 2,
      stepIndex,
      consent: Boolean(parsed.consent),
      wellbeing,
      overloadConfirmed: Boolean(parsed.overloadConfirmed),
      commitments,
    };
  } catch {
    return null;
  }
}

export function saveOnboardingDraft(
  snapshot: Omit<OnboardingDraftSnapshot, "version">,
): void {
  try {
    if (typeof window === "undefined") return;
    const payload: OnboardingDraftSnapshot = {
      version: 2,
      stepIndex: snapshot.stepIndex,
      consent: snapshot.consent,
      wellbeing: snapshot.wellbeing,
      overloadConfirmed: snapshot.overloadConfirmed,
      commitments: snapshot.commitments,
    };
    window.sessionStorage.setItem(ONBOARDING_DRAFT_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // Storage indisponível (SSR, modo privado restrito ou cota excedida) — segue normalmente.
  }
}

export function clearOnboardingDraft(): void {
  try {
    if (typeof window === "undefined") return;
    window.sessionStorage.removeItem(ONBOARDING_DRAFT_STORAGE_KEY);
  } catch {
    // Ignora falhas de storage em modo restrito.
  }
}

export function saveOnboardingUploadedFiles(filenames: string[]): void {
  try {
    if (typeof window === "undefined" || filenames.length === 0) return;
    window.sessionStorage.setItem(ONBOARDING_UPLOADED_FILES_KEY, JSON.stringify(filenames));
  } catch {
    // Ignora falhas de storage.
  }
}

export function clearOnboardingUploadedFiles(): void {
  try {
    if (typeof window === "undefined") return;
    window.sessionStorage.removeItem(ONBOARDING_UPLOADED_FILES_KEY);
    window.sessionStorage.removeItem(ONBOARDING_UPLOAD_WARNINGS_KEY);
  } catch {
    // Ignora falhas de storage.
  }
}

export function saveOnboardingUploadWarnings(filenames: string[]): void {
  try {
    if (typeof window === "undefined" || filenames.length === 0) return;
    window.sessionStorage.setItem(ONBOARDING_UPLOAD_WARNINGS_KEY, JSON.stringify(filenames));
  } catch {
    // Ignora falhas de storage.
  }
}

export type CommitmentField =
  | "label"
  | "weekdays"
  | "dateKey"
  | "untilDate"
  | "startTime"
  | "endTime"
  | "bufferBeforeMinutes"
  | "bufferAfterMinutes"
  | "dayOverrides";

export function resolveDayEntry(
  draft: CommitmentDraft,
  weekdayIndex: number,
): CommitmentDayOverride {
  const code = weekdayCodeFromIndex(weekdayIndex);
  const override =
    draft.hasFlexibleDays && code ? draft.dayOverrides?.[code] : undefined;
  const modality = override?.modality ?? draft.modality;
  return {
    startTime: override?.startTime ?? draft.startTime,
    endTime: override?.endTime ?? draft.endTime,
    modality,
    commuteBeforeMinutes:
      modality === "remoto"
        ? 0
        : (override?.commuteBeforeMinutes ?? draft.bufferBeforeMinutes),
    commuteAfterMinutes:
      modality === "remoto"
        ? 0
        : (override?.commuteAfterMinutes ?? draft.bufferAfterMinutes),
  };
}

export function validateCommitment(
  draft: CommitmentDraft,
  options: { minDateKey?: string } = {},
): FieldErrors<CommitmentField> {
  const errors: FieldErrors<CommitmentField> = {};
  const label = draft.label.trim();
  if (!label) errors.label = "Dê um nome ao compromisso.";
  else if (label.length > 200) errors.label = "Use no máximo 200 caracteres.";
  if (draft.recurrenceMode === "weekly" && draft.weekdays.length === 0) {
    errors.weekdays = "Selecione pelo menos um dia.";
  }
  if (draft.recurrenceMode === "once" && !draft.dateKey) {
    errors.dateKey = "Escolha a data do compromisso.";
  }
  if (draft.recurrenceMode === "weekly" && draft.untilDate !== null) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(draft.untilDate)) {
      errors.untilDate = "Escolha uma data final válida.";
    } else if (options.minDateKey && draft.untilDate < options.minDateKey) {
      errors.untilDate = "A data final precisa ser igual ou posterior à data inicial.";
    }
  }
  if (!draft.startTime) errors.startTime = "Informe o horário de início.";
  if (!draft.endTime) errors.endTime = "Informe o horário de término.";
  if (draft.startTime && draft.endTime && draft.endTime <= draft.startTime) {
    errors.endTime = "O término precisa ser depois do início (no mesmo dia).";
  }
  if (
    Number.isNaN(draft.bufferBeforeMinutes) ||
    draft.bufferBeforeMinutes < 0 ||
    draft.bufferBeforeMinutes > 180
  ) {
    errors.bufferBeforeMinutes = "Informe entre 0 e 180 minutos.";
  }
  if (
    Number.isNaN(draft.bufferAfterMinutes) ||
    draft.bufferAfterMinutes < 0 ||
    draft.bufferAfterMinutes > 180
  ) {
    errors.bufferAfterMinutes = "Informe entre 0 e 180 minutos.";
  }

  if (draft.recurrenceMode === "weekly" && draft.hasFlexibleDays && draft.weekdays.length >= 2) {
    const sorted = [...draft.weekdays].sort((a, b) => a - b);
    for (const weekday of sorted) {
      const dayLabel = WEEKDAYS[weekday]?.short ?? "";
      const entry = resolveDayEntry(draft, weekday);
      if (!entry.startTime || !entry.endTime) {
        errors.dayOverrides = `${dayLabel}: informe o horário de início e término.`;
        break;
      }
      if (entry.endTime <= entry.startTime) {
        errors.dayOverrides = `${dayLabel}: o término precisa ser depois do início.`;
        break;
      }
      if (
        Number.isNaN(entry.commuteBeforeMinutes) ||
        entry.commuteBeforeMinutes < 0 ||
        entry.commuteBeforeMinutes > 180 ||
        Number.isNaN(entry.commuteAfterMinutes) ||
        entry.commuteAfterMinutes < 0 ||
        entry.commuteAfterMinutes > 180
      ) {
        errors.dayOverrides = `${dayLabel}: deslocamento deve estar entre 0 e 180 minutos.`;
        break;
      }
    }
  }

  return errors;
}

export const hasErrors = (errors: object) => Object.keys(errors).length > 0;

// ---------------------------------------------------------------------------
// Conversão para contratos da API
// ---------------------------------------------------------------------------

const toApiTime = (value: string) => `${value}:00`;

export function toSessionCreate(draft: WellbeingDraft): SessionCreateRequest {
  return {
    timezone: draft.timezone,
    sleep_start: toApiTime(draft.sleepStart),
    sleep_end: toApiTime(draft.sleepEnd),
    buffer_minutes: draft.bufferMinutes,
    max_block_minutes: draft.maxBlockMinutes,
    consent_accepted: true,
  };
}

export function toPreferencesUpdate(
  draft: WellbeingDraft,
  current: SessionPreferences | null,
): PreferencesUpdateRequest {
  return {
    timezone: draft.timezone,
    sleep_start: toApiTime(draft.sleepStart),
    sleep_end: toApiTime(draft.sleepEnd),
    buffer_minutes: draft.bufferMinutes,
    max_block_minutes: draft.maxBlockMinutes,
    // Evita 422 se o mínimo salvo antes for maior que o novo máximo.
    min_block_minutes: Math.min(current?.min_block_minutes ?? 1, draft.maxBlockMinutes),
    consent_accepted: true,
  };
}

/**
 * Constrói uma regra recorrente (`POST /schedule/rules`) a partir de um rascunho semanal,
 * respeitando overrides individuais por dia (horário, modalidade e deslocamento).
 */
export function buildScheduleRuleFromDraft(
  draft: CommitmentDraft,
  referenceDateKey: string,
): ScheduleRuleCreate {
  const sortedDays = Array.from(new Set(draft.weekdays)).sort((a, b) => a - b);
  const day_entries: RecurrenceDayEntry[] = [];

  for (const weekday of sortedDays) {
    const code = weekdayCodeFromIndex(weekday);
    if (!code) continue;
    const resolved = resolveDayEntry(draft, weekday);
    day_entries.push({
      weekday: code,
      start_time: toApiTime(resolved.startTime),
      end_time: toApiTime(resolved.endTime),
      modality: resolved.modality,
      buffer_before_minutes:
        resolved.modality === "remoto" ? 0 : resolved.commuteBeforeMinutes,
      buffer_after_minutes:
        resolved.modality === "remoto" ? 0 : resolved.commuteAfterMinutes,
    });
  }

  let untilDate: string | null = null;
  if (draft.untilDate) {
    untilDate = draft.untilDate;
  } else if (draft.durationWeeks !== null && draft.durationWeeks > 0) {
    untilDate = addDaysToKey(referenceDateKey, draft.durationWeeks * 7 - 1);
  }

  return {
    label: draft.label.trim(),
    kind: draft.kind,
    fixed: true,
    allow_overlap: draft.allowOverlap,
    start_date: referenceDateKey,
    until_date: untilDate,
    day_entries,
  };
}

/** Constrói um compromisso pontual (`POST /schedule`) a partir de um rascunho de data única. */
export function buildSingleItemFromDraft(
  draft: CommitmentDraft,
  timezone: string,
): ScheduleItemCreate {
  return {
    label: draft.label.trim(),
    kind: draft.kind,
    fixed: true,
    modality: draft.modality,
    allow_overlap: draft.allowOverlap,
    buffer_before_minutes: draft.modality === "remoto" ? 0 : draft.bufferBeforeMinutes,
    buffer_after_minutes: draft.modality === "remoto" ? 0 : draft.bufferAfterMinutes,
    start: buildZonedIso(draft.dateKey, draft.startTime, timezone),
    end: buildZonedIso(draft.dateKey, draft.endTime, timezone),
  };
}

export function formatCommitmentSchedule(commitment: CommitmentDraft): string {
  if (commitment.recurrenceMode === "once") {
    if (!commitment.dateKey) return "Data a definir";
    const header = formatDayHeader(commitment.dateKey);
    return `${header.weekdayShort} · ${header.dayMonth}`;
  }
  return formatWeekdays(commitment.weekdays);
}

/**
 * Resume dias, horários e modalidades de um compromisso agrupando dias idênticos.
 * Ex.: "Seg, Qua · 08:00–17:00 · Sex · 08:00–12:00 (Remoto)".
 */
export function formatCommitmentSummary(draft: CommitmentDraft): string {
  if (draft.recurrenceMode === "once") {
    const dateLabel = formatCommitmentSchedule(draft);
    const modSuffix =
      draft.modality !== "presencial" ? ` (${MODALITY_LABELS[draft.modality]})` : "";
    return `${dateLabel} · ${draft.startTime}–${draft.endTime}${modSuffix}`;
  }

  const sorted = Array.from(new Set(draft.weekdays)).sort((a, b) => a - b);
  if (sorted.length === 0) {
    return `${draft.startTime}–${draft.endTime}`;
  }

  interface SummaryGroup {
    key: string;
    weekdays: number[];
    startTime: string;
    endTime: string;
    modality: ScheduleModality;
  }

  const groups: SummaryGroup[] = [];
  for (const weekday of sorted) {
    const entry = resolveDayEntry(draft, weekday);
    const key = `${entry.startTime}|${entry.endTime}|${entry.modality}`;
    const existing = groups.find((g) => g.key === key);
    if (existing) {
      existing.weekdays.push(weekday);
    } else {
      groups.push({
        key,
        weekdays: [weekday],
        startTime: entry.startTime,
        endTime: entry.endTime,
        modality: entry.modality,
      });
    }
  }

  return groups
    .map((group) => {
      const daysLabel = formatWeekdays(group.weekdays);
      const modSuffix =
        group.modality !== "presencial" ? ` (${MODALITY_LABELS[group.modality]})` : "";
      return `${daysLabel} · ${group.startTime}–${group.endTime}${modSuffix}`;
    })
    .join(" · ");
}

export function formatRecurrencePeriod(draft: CommitmentDraft): string {
  if (draft.recurrenceMode === "once") return "Data única";
  if (draft.untilDate) {
    const header = formatDayHeader(draft.untilDate);
    return `Até ${header.dayMonth}`;
  }
  if (draft.durationWeeks !== null && draft.durationWeeks > 0) {
    return draft.durationWeeks === 16 ? "Semestre (16 sem.)" : `${draft.durationWeeks} semanas`;
  }
  return "Toda semana";
}

export function formatWeekdays(weekdays: number[]): string {
  const sorted = Array.from(new Set(weekdays)).sort((a, b) => a - b);
  if (sorted.length === 5 && sorted.every((d, i) => d === i + 1)) return "Seg a Sex";
  if (sorted.length === 7) return "Todos os dias";
  return sorted
    .map((d) => WEEKDAYS[d]?.short ?? "")
    .filter(Boolean)
    .join(", ");
}

export function formatMinutesLabel(minutes: number): string {
  if (minutes === 0) return "Sem intervalo";
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m === 0 ? `${h}h` : `${h}h${String(m).padStart(2, "0")}`;
}

export function formatBuffersLabel(before: number, after: number): string | null {
  const parts: string[] = [];
  if (before > 0) parts.push(`Ida ${formatMinutesLabel(before)}`);
  if (after > 0) parts.push(`Volta ${formatMinutesLabel(after)}`);
  return parts.length > 0 ? parts.join(" · ") : null;
}

// ---------------------------------------------------------------------------
// Mensagens de erro da API em português
// ---------------------------------------------------------------------------

const FIELD_LABELS: Record<string, string> = {
  timezone: "Fuso horário",
  sleep_start: "Início do sono",
  sleep_end: "Fim do sono",
  buffer_minutes: "Intervalo entre blocos",
  max_block_minutes: "Duração máxima do bloco",
  min_block_minutes: "Duração mínima do bloco",
  consent_accepted: "Consentimento",
  label: "Nome do compromisso",
  start: "Início",
  end: "Término",
  start_time: "Início",
  end_time: "Término",
  start_date: "Data inicial",
  until_date: "Data final",
  day_entries: "Dias da semana",
  kind: "Tipo",
};

function translatePydanticMessage(message: string): string {
  const rules: [RegExp, (m: RegExpMatchArray) => string][] = [
    [/greater than or equal to (\S+)/i, (m) => `deve ser maior ou igual a ${m[1]}`],
    [/less than or equal to (\S+)/i, (m) => `deve ser menor ou igual a ${m[1]}`],
    [/at least (\d+) character/i, (m) => `precisa ter pelo menos ${m[1]} caractere(s)`],
    [/at most (\d+) character/i, (m) => `pode ter no máximo ${m[1]} caracteres`],
    [/field required/i, () => "é obrigatório"],
    [/valid time/i, () => "precisa ser um horário válido"],
    [/valid datetime|timezone/i, () => "precisa ser uma data/hora válida com fuso"],
    [/extra inputs are not permitted/i, () => "não é aceito pela API"],
  ];
  for (const [pattern, build] of rules) {
    const match = message.match(pattern);
    if (match) return build(match);
  }
  return message; // validadores do backend já respondem em português
}

/** Converte erros 422 do FastAPI em frases legíveis ("Fim do sono: ..."). */
export function describeFieldErrors(fieldErrors: FieldError[]): string[] {
  return fieldErrors.map(({ field, message }) => {
    const leaf = field.split(".").pop() ?? "";
    const label = FIELD_LABELS[leaf];
    const text = translatePydanticMessage(message);
    return label ? `${label}: ${text}` : text.charAt(0).toUpperCase() + text.slice(1);
  });
}
