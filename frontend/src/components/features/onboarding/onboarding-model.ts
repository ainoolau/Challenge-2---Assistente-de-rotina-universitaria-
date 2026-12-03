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
  ScheduleItemCreate,
  ScheduleModality,
  SessionCreateRequest,
  SessionPreferences,
} from "@/types/api";

import {
  addDaysToKey,
  buildZonedIso,
  formatDayHeader,
  getWeekKeys,
  toDateKey,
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

export interface CommitmentDraft {
  id: string;
  kind: CommitmentKind;
  label: string;
  frequency: CommitmentFrequency;
  /** Índices 0 (segunda) a 6 (domingo) da semana atual (usado quando frequency === "weekly"). */
  weekdays: number[];
  /** Data específica "YYYY-MM-DD" (usada quando frequency === "once"). */
  dateKey: string;
  /** "HH:MM" */
  startTime: string;
  /** "HH:MM" */
  endTime: string;
  modality: ScheduleModality;
  allowOverlap: boolean;
  /** Deslocamento / margem antes do compromisso em minutos (0 a 180). */
  bufferBeforeMinutes: number;
  /** Deslocamento / margem depois do compromisso em minutos (0 a 180). */
  bufferAfterMinutes: number;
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

export const WEEKDAYS: readonly { short: string; long: string }[] = [
  { short: "Seg", long: "segunda-feira" },
  { short: "Ter", long: "terça-feira" },
  { short: "Qua", long: "quarta-feira" },
  { short: "Qui", long: "quinta-feira" },
  { short: "Sex", long: "sexta-feira" },
  { short: "Sáb", long: "sábado" },
  { short: "Dom", long: "domingo" },
] as const;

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
    frequency: kind === "other" ? "once" : "weekly",
    weekdays: [],
    dateKey: defaultDateKey,
    startTime: "",
    endTime: "",
    modality: "presencial",
    allowOverlap: false,
    bufferBeforeMinutes: 0,
    bufferAfterMinutes: 0,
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
      frequency: "weekly",
      weekdays: [0, 2, 4],
      dateKey: defaultDateKey,
      startTime: "07:00",
      endTime: "13:00",
      modality: "presencial",
      allowOverlap: false,
      bufferBeforeMinutes: 40,
      bufferAfterMinutes: 40,
    },
    {
      id: newCommitmentId(),
      kind: "class",
      label: "Aula de Estatística",
      frequency: "weekly",
      weekdays: [1, 3],
      dateKey: defaultDateKey,
      startTime: "19:00",
      endTime: "21:30",
      modality: "presencial",
      allowOverlap: false,
      bufferBeforeMinutes: 30,
      bufferAfterMinutes: 30,
    },
    {
      id: newCommitmentId(),
      kind: "other",
      label: "Consulta médica",
      frequency: "once",
      weekdays: [],
      dateKey: addDaysToKey(defaultDateKey, 2),
      startTime: "16:00",
      endTime: "17:00",
      modality: "presencial",
      allowOverlap: false,
      bufferBeforeMinutes: 20,
      bufferAfterMinutes: 20,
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
  version: 1;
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

function sanitizeCommitment(raw: unknown): CommitmentDraft | null {
  if (!raw || typeof raw !== "object") return null;
  const item = raw as Record<string, unknown>;
  if (typeof item.id !== "string" || !item.id) return null;
  return {
    id: item.id,
    kind: isValidCommitmentKind(item.kind) ? item.kind : "class",
    label: typeof item.label === "string" ? item.label : "",
    frequency: item.frequency === "once" ? "once" : "weekly",
    weekdays: Array.isArray(item.weekdays)
      ? item.weekdays.filter(
          (d): d is number => typeof d === "number" && Number.isInteger(d) && d >= 0 && d <= 6,
        )
      : [],
    dateKey: typeof item.dateKey === "string" ? item.dateKey : "",
    startTime: typeof item.startTime === "string" ? item.startTime : "",
    endTime: typeof item.endTime === "string" ? item.endTime : "",
    modality: isValidModality(item.modality) ? item.modality : "presencial",
    allowOverlap: Boolean(item.allowOverlap),
    bufferBeforeMinutes:
      typeof item.bufferBeforeMinutes === "number" && Number.isFinite(item.bufferBeforeMinutes)
        ? Math.max(0, Math.min(180, item.bufferBeforeMinutes))
        : 0,
    bufferAfterMinutes:
      typeof item.bufferAfterMinutes === "number" && Number.isFinite(item.bufferAfterMinutes)
        ? Math.max(0, Math.min(180, item.bufferAfterMinutes))
        : 0,
  };
}

export function loadOnboardingDraft(): OnboardingDraftSnapshot | null {
  try {
    if (typeof window === "undefined") return null;
    const raw = window.sessionStorage.getItem(ONBOARDING_DRAFT_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<OnboardingDraftSnapshot> | null;
    if (!parsed || parsed.version !== 1 || !parsed.wellbeing) return null;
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
          .map(sanitizeCommitment)
          .filter((item): item is CommitmentDraft => item !== null)
      : [];
    return {
      version: 1,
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
      version: 1,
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
  | "startTime"
  | "endTime"
  | "bufferBeforeMinutes"
  | "bufferAfterMinutes";

export function validateCommitment(draft: CommitmentDraft): FieldErrors<CommitmentField> {
  const errors: FieldErrors<CommitmentField> = {};
  const label = draft.label.trim();
  if (!label) errors.label = "Dê um nome ao compromisso.";
  else if (label.length > 200) errors.label = "Use no máximo 200 caracteres.";
  if (draft.frequency === "weekly" && draft.weekdays.length === 0) {
    errors.weekdays = "Selecione pelo menos um dia.";
  }
  if (draft.frequency === "once" && !draft.dateKey) {
    errors.dateKey = "Escolha a data do compromisso.";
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

/** Chave estável de uma ocorrência (compromisso + dia da semana ou data específica). */
export const occurrenceKey = (commitmentId: string, slot: string | number) =>
  `${commitmentId}|${slot}`;

export interface Occurrence {
  key: string;
  commitmentId: string;
  slotLabel: string;
  payload: ScheduleItemCreate;
}

/** Retorna todas as chaves de ocorrência previstas para um compromisso. */
export function commitmentOccurrenceKeys(commitment: CommitmentDraft): string[] {
  if (commitment.frequency === "once") {
    return commitment.dateKey ? [occurrenceKey(commitment.id, commitment.dateKey)] : [];
  }
  return [...commitment.weekdays]
    .sort((a, b) => a - b)
    .map((weekday) => occurrenceKey(commitment.id, weekday));
}

/**
 * Expande cada compromisso nos dias selecionados (semanal na semana atual ou
 * data única escolhida), já com offset explícito exigido pela API.
 */
export function expandOccurrences(
  commitments: CommitmentDraft[],
  timezone: string,
  now: Date = new Date(),
): Occurrence[] {
  const todayKey = toDateKey(now, timezone);
  const weekKeys = getWeekKeys(todayKey);
  const occurrences: Occurrence[] = [];
  for (const commitment of commitments) {
    if (commitment.frequency === "once") {
      if (!commitment.dateKey) continue;
      const header = formatDayHeader(commitment.dateKey);
      occurrences.push({
        key: occurrenceKey(commitment.id, commitment.dateKey),
        commitmentId: commitment.id,
        slotLabel: `${header.weekdayShort} ${header.dayMonth}`,
        payload: {
          label: commitment.label.trim(),
          kind: commitment.kind,
          fixed: true,
          modality: commitment.modality,
          allow_overlap: commitment.allowOverlap,
          buffer_before_minutes:
            commitment.modality === "remoto" ? 0 : commitment.bufferBeforeMinutes,
          buffer_after_minutes:
            commitment.modality === "remoto" ? 0 : commitment.bufferAfterMinutes,
          start: buildZonedIso(commitment.dateKey, commitment.startTime, timezone),
          end: buildZonedIso(commitment.dateKey, commitment.endTime, timezone),
        },
      });
      continue;
    }

    for (const weekday of [...commitment.weekdays].sort((a, b) => a - b)) {
      const baseDateKey = weekKeys[weekday];
      if (!baseDateKey) continue;
      // Se o dia da semana já passou nesta semana (ex.: hoje é domingo), projeta
      // automaticamente para a próxima ocorrência nos próximos 7 dias.
      const dateKey =
        baseDateKey < todayKey ? addDaysToKey(baseDateKey, 7) : baseDateKey;
      occurrences.push({
        key: occurrenceKey(commitment.id, weekday),
        commitmentId: commitment.id,
        slotLabel: WEEKDAYS[weekday]?.short ?? "",
        payload: {
          label: commitment.label.trim(),
          kind: commitment.kind,
          fixed: true,
          modality: commitment.modality,
          allow_overlap: commitment.allowOverlap,
          buffer_before_minutes:
            commitment.modality === "remoto" ? 0 : commitment.bufferBeforeMinutes,
          buffer_after_minutes:
            commitment.modality === "remoto" ? 0 : commitment.bufferAfterMinutes,
          start: buildZonedIso(dateKey, commitment.startTime, timezone),
          end: buildZonedIso(dateKey, commitment.endTime, timezone),
        },
      });
    }
  }
  return occurrences;
}

export function formatCommitmentSchedule(commitment: CommitmentDraft): string {
  if (commitment.frequency === "once") {
    if (!commitment.dateKey) return "Data a definir";
    const header = formatDayHeader(commitment.dateKey);
    return `${header.weekdayShort} · ${header.dayMonth}`;
  }
  return formatWeekdays(commitment.weekdays);
}

export function formatWeekdays(weekdays: number[]): string {
  const sorted = [...weekdays].sort((a, b) => a - b);
  if (sorted.length === 5 && sorted.every((d, i) => d === i)) return "Seg a Sex";
  if (sorted.length === 7) return "Todos os dias";
  return sorted.map((d) => WEEKDAYS[d]?.short ?? "").join(", ");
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
