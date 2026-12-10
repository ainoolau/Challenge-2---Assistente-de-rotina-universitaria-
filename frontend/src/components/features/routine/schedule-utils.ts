import type {
  Interval,
  IsoDateTime,
  ProposedBlock,
  ScheduleItemKind,
  ScheduleItemResponse,
  ScheduleModality,
} from "@/types/api";

export type RoutineViewMode = "hoje" | "semana" | "mes";

export type ConflictKind = "sleep" | "fixed" | "version" | "other";

export type DayLoadLevel = "leve" | "moderada" | "intensa" | "sobrecarga";

export const KIND_LABELS: Record<ScheduleItemKind, string> = {
  class: "Aula",
  work: "Trabalho",
  commute: "Deslocamento",
  study: "Estudo",
  sleep: "Sono protegido",
  other: "Outro",
};

export const MODALITY_LABELS: Record<ScheduleModality, string> = {
  presencial: "Presencial",
  remoto: "Remoto",
  hibrido: "Híbrido",
};

export const MODALITY_OPTIONS: readonly ScheduleModality[] = [
  "presencial",
  "remoto",
  "hibrido",
] as const;

export const EDITABLE_KINDS: readonly Exclude<ScheduleItemKind, "sleep">[] = [
  "class",
  "work",
  "commute",
  "study",
  "other",
] as const;

/** Formata um número inteiro com 2 dígitos. */
function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

/** Retorna "YYYY-MM-DD" de um Date no fuso IANA informado. */
export function toDateKey(date: Date, timeZone: string): string {
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(date);
    const year = parts.find((p) => p.type === "year")?.value ?? "2026";
    const month = parts.find((p) => p.type === "month")?.value ?? "01";
    const day = parts.find((p) => p.type === "day")?.value ?? "01";
    return `${year}-${month}-${day}`;
  } catch {
    return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
  }
}

/** Retorna "HH:MM" de uma string ISO 8601 no fuso IANA informado. */
export function toLocalTimeHHMM(iso: IsoDateTime, timeZone: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso.slice(11, 16);
  try {
    return new Intl.DateTimeFormat("pt-BR", {
      timeZone,
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(date);
  } catch {
    return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  }
}

/** Retorna "YYYY-MM-DD" de uma string ISO 8601 no fuso IANA informado. */
export function isoToDateKey(iso: IsoDateTime, timeZone: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso.slice(0, 10);
  return toDateKey(date, timeZone);
}

/** Adiciona N dias a uma chave "YYYY-MM-DD" (aritmética civil UTC sem DST drift). */
export function addDaysToKey(dateKey: string, days: number): string {
  const [y, m, d] = dateKey.split("-").map(Number);
  const utc = new Date(Date.UTC(y, (m ?? 1) - 1, (d ?? 1) + days));
  return `${utc.getUTCFullYear()}-${pad2(utc.getUTCMonth() + 1)}-${pad2(utc.getUTCDate())}`;
}

/** Retorna o índice civil do dia da semana (0=Dom, 1=Seg, ..., 6=Sáb) para "YYYY-MM-DD". */
export function dateKeyToWeekdayIndex(dateKey: string): number {
  const [y, m, d] = dateKey.split("-").map(Number);
  return new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1, d ?? 1)).getUTCDay();
}

/** Retorna o domingo da semana que contém `dateKey`. */
export function startOfWeekKey(dateKey: string): string {
  const [y, m, d] = dateKey.split("-").map(Number);
  const utc = new Date(Date.UTC(y, (m ?? 1) - 1, d ?? 1));
  const day = utc.getUTCDay(); // 0=dom, 1=seg, ..., 6=sáb
  return addDaysToKey(dateKey, -day);
}

/** Retorna os 7 dateKeys da semana (domingo a sábado). */
export function getWeekKeys(anchorDateKey: string): string[] {
  const sunday = startOfWeekKey(anchorDateKey);
  return Array.from({ length: 7 }, (_, i) => addDaysToKey(sunday, i));
}

/** Retorna a grade do mês (35 ou 42 células iniciando no domingo). */
export function getMonthGridKeys(anchorDateKey: string): {
  monthLabel: string;
  currentMonthPrefix: string;
  days: string[];
} {
  const [y, m] = anchorDateKey.split("-").map(Number);
  const year = y ?? 2026;
  const month = m ?? 1;
  const firstOfMonth = `${year}-${pad2(month)}-01`;
  const gridStart = startOfWeekKey(firstOfMonth);
  const lastDayOfMonth = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const lastOfMonth = `${year}-${pad2(month)}-${pad2(lastDayOfMonth)}`;
  const lastWeekStart = startOfWeekKey(lastOfMonth);
  const gridEnd = addDaysToKey(lastWeekStart, 6);

  const days: string[] = [];
  let cursor = gridStart;
  while (cursor <= gridEnd && days.length < 42) {
    days.push(cursor);
    cursor = addDaysToKey(cursor, 1);
  }

  const labelDate = new Date(Date.UTC(year, month - 1, 15));
  const rawMonthLabel = new Intl.DateTimeFormat("pt-BR", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(labelDate);
  const monthLabel = capitalizeFirst(rawMonthLabel);

  return {
    monthLabel,
    currentMonthPrefix: `${year}-${pad2(month)}`,
    days,
  };
}

/**
 * Calcula o offset IANA ("±HH:MM") para uma data/hora civil em `timeZone`.
 * Garante que todos os datetimes enviados ao FastAPI tenham fuso explícito.
 */
function resolveTimeZoneOffset(dateKey: string, timeHHMM: string, timeZone: string): string {
  const [y, m, d] = dateKey.split("-").map(Number);
  const [hh, mm] = timeHHMM.split(":").map(Number);
  const approxUtc = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1, d ?? 1, hh ?? 0, mm ?? 0));

  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    }).formatToParts(approxUtc);

    const get = (type: string) => Number(parts.find((p) => p.type === type)?.value ?? 0);
    const asUtc = Date.UTC(
      get("year"),
      get("month") - 1,
      get("day"),
      get("hour"),
      get("minute"),
      get("second"),
    );
    const offsetMinutes = Math.round((asUtc - approxUtc.getTime()) / 60000);
    const sign = offsetMinutes >= 0 ? "+" : "-";
    const abs = Math.abs(offsetMinutes);
    return `${sign}${pad2(Math.floor(abs / 60))}:${pad2(abs % 60)}`;
  } catch {
    return "-03:00";
  }
}

/** Constrói um IsoDateTime com offset explícito a partir de data civil e hora local. */
export function buildZonedIso(dateKey: string, timeHHMM: string, timeZone: string): IsoDateTime {
  const cleanTime = timeHHMM.length === 5 ? `${timeHHMM}:00` : timeHHMM.slice(0, 8);
  const offset = resolveTimeZoneOffset(dateKey, cleanTime.slice(0, 5), timeZone);
  return `${dateKey}T${cleanTime}${offset}`;
}

/** Constrói um intervalo de horizonte cobrindo do 1º ao último dateKey (inclusive). */
export function buildHorizonForRange(dateKeys: string[], timeZone: string): Interval {
  const startKey = dateKeys[0];
  const endNextKey = addDaysToKey(dateKeys[dateKeys.length - 1], 1);
  return {
    start: buildZonedIso(startKey, "00:00", timeZone),
    end: buildZonedIso(endNextKey, "00:00", timeZone),
  };
}

/** Constrói o intervalo de horizonte (<= 14 dias) para consulta de free_windows / planejamento. */
export function buildHorizonForWeek(weekKeys: string[], timeZone: string): Interval {
  return buildHorizonForRange(weekKeys, timeZone);
}

export function buildHorizonForDay(dateKey: string, timeZone: string): Interval {
  return {
    start: buildZonedIso(dateKey, "00:00", timeZone),
    end: buildZonedIso(addDaysToKey(dateKey, 1), "00:00", timeZone),
  };
}

/** Arredonda `date` para cima até o próximo múltiplo de `stepMinutes` (padrão 15 min). */
export function ceilToMinutes(date: Date, stepMinutes = 15): Date {
  const stepMs = stepMinutes * 60 * 1000;
  return new Date(Math.ceil(date.getTime() / stepMs) * stepMs);
}

/**
 * Constrói horizonte de planejamento que nunca volta no tempo (TASK-F1-07).
 * Recorta o início para `max(weekStart, ceilToMinutes(now, 15))` e sinaliza
 * `isPastWeek = true` caso toda a semana já tenha encerrado.
 */
export function buildPlanningHorizon(
  weekKeys: string[],
  timeZone: string,
  now: Date = new Date(),
): { horizon: Interval; isPastWeek: boolean } {
  const raw = buildHorizonForWeek(weekKeys, timeZone);
  const weekStartMs = new Date(raw.start).getTime();
  const weekEndMs = new Date(raw.end).getTime();
  const ceiled = ceilToMinutes(now, 15);
  const ceiledMs = ceiled.getTime();

  if (ceiledMs >= weekEndMs) {
    return { horizon: raw, isPastWeek: true };
  }
  if (ceiledMs <= weekStartMs) {
    return { horizon: raw, isPastWeek: false };
  }
  const dateKey = toDateKey(ceiled, timeZone);
  const hhmm = toLocalTimeHHMM(ceiled.toISOString(), timeZone);
  return {
    horizon: {
      start: buildZonedIso(dateKey, hhmm, timeZone),
      end: raw.end,
    },
    isPastWeek: false,
  };
}

/** Oculta janelas livres encerradas e recorta a janela atual para não exibir passado. */
export function filterUpcomingFreeWindows(
  windows: Interval[],
  timeZone: string,
  now: Date = new Date(),
): Interval[] {
  const nowMs = now.getTime();
  const nowKey = toDateKey(now, timeZone);
  const nowHHMM = toLocalTimeHHMM(now.toISOString(), timeZone);
  const nowIso = buildZonedIso(nowKey, nowHHMM, timeZone);
  const result: Interval[] = [];
  for (const win of windows) {
    const startMs = new Date(win.start).getTime();
    const endMs = new Date(win.end).getTime();
    if (endMs <= nowMs) continue;
    if (startMs < nowMs) {
      if (new Date(nowIso).getTime() < endMs) {
        result.push({ start: nowIso, end: win.end });
      }
    } else {
      result.push(win);
    }
  }
  return result;
}

/** Capitaliza apenas a primeira letra sem alterar preposições como "de". */
export function capitalizeFirst(text: string): string {
  if (!text) return text;
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Formata data curta para cabeçalhos de coluna (ex.: "Seg · 23/11"). */
export function formatDayHeader(dateKey: string): {
  weekdayShort: string;
  dayNumber: string;
  dayMonth: string;
  fullLabel: string;
} {
  const [y, m, d] = dateKey.split("-").map(Number);
  const utc = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1, d ?? 1, 12));
  const weekdayShort = new Intl.DateTimeFormat("pt-BR", {
    weekday: "short",
    timeZone: "UTC",
  })
    .format(utc)
    .replace(/\.$/, "");
  const rawFullLabel = new Intl.DateTimeFormat("pt-BR", {
    weekday: "long",
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(utc);
  return {
    weekdayShort: capitalizeFirst(weekdayShort),
    dayNumber: pad2(d ?? 1),
    dayMonth: `${pad2(d ?? 1)}/${pad2(m ?? 1)}`,
    fullLabel: capitalizeFirst(rawFullLabel),
  };
}

export function formatShortDateTime(iso: IsoDateTime, timeZone: string): string {
  const key = isoToDateKey(iso, timeZone);
  const { weekdayShort, dayMonth } = formatDayHeader(key);
  return `${weekdayShort} ${dayMonth} · ${toLocalTimeHHMM(iso, timeZone)}`;
}

/** Duração em minutos entre dois timestamps ISO. */
export function durationMinutes(start: IsoDateTime, end: IsoDateTime): number {
  const ms = new Date(end).getTime() - new Date(start).getTime();
  return Math.max(0, Math.round(ms / 60000));
}

/**
 * Calcula minutos reais ocupados pela UNIÃO dos intervalos (mescla sobreposições).
 * Evita dupla contagem de compromissos marcados como "Paralelo".
 */
export function computeOccupiedMinutes(intervals: readonly Interval[]): number {
  const ranges = intervals
    .map((item) => [new Date(item.start).getTime(), new Date(item.end).getTime()] as const)
    .filter(([s, e]) => !Number.isNaN(s) && !Number.isNaN(e) && e > s)
    .sort((a, b) => a[0] - b[0]);

  if (ranges.length === 0) return 0;

  let totalMs = 0;
  let [curStart, curEnd] = ranges[0];
  for (let i = 1; i < ranges.length; i += 1) {
    const [nextStart, nextEnd] = ranges[i];
    if (nextStart <= curEnd) {
      curEnd = Math.max(curEnd, nextEnd);
    } else {
      totalMs += curEnd - curStart;
      curStart = nextStart;
      curEnd = nextEnd;
    }
  }
  totalMs += curEnd - curStart;
  return Math.max(0, Math.round(totalMs / 60000));
}

export function formatMinutes(totalMinutes: number): string {
  if (totalMinutes < 60) return `${totalMinutes} min`;
  const h = Math.floor(totalMinutes / 60);
  const m = totalMinutes % 60;
  return m === 0 ? `${h}h` : `${h}h${pad2(m)}`;
}

/** Classifica a carga diária conforme DESIGN.md §4.2 (Leve / Moderada / Intensa / Sobrecarga). */
export function getDayLoad(totalMinutes: number): {
  level: DayLoadLevel;
  label: string;
  badgeVariant: "success" | "secondary" | "warning" | "destructive";
} {
  if (totalMinutes <= 300) {
    return { level: "leve", label: `Leve · ${formatMinutes(totalMinutes)}`, badgeVariant: "success" };
  }
  if (totalMinutes <= 480) {
    return {
      level: "moderada",
      label: `Moderada · ${formatMinutes(totalMinutes)}`,
      badgeVariant: "secondary",
    };
  }
  if (totalMinutes <= 600) {
    return {
      level: "intensa",
      label: `Intensa · ${formatMinutes(totalMinutes)}`,
      badgeVariant: "warning",
    };
  }
  return {
    level: "sobrecarga",
    label: `Sobrecarga · ${formatMinutes(totalMinutes)}`,
    badgeVariant: "destructive",
  };
}

/** Identifica a causa exata de um HTTP 409 devolvido pelo backend FastAPI. */
export function classifyConflictError(message: string): ConflictKind {
  const lower = message.toLowerCase();
  if (lower.includes("sono")) return "sleep";
  if (lower.includes("fixo") || lower.includes("protegido bloqueado")) return "fixed";
  if (lower.includes("versão") || lower.includes("alterada") || lower.includes("defasad")) {
    return "version";
  }
  return "other";
}

const CONFLICT_ISO_RE = /\((\d{4}-\d{2}-\d{2}T[^)]+)\)\s*$/;

/** Verifica se um item persistido está envolvido em algum conflito real no seu horário. */
export function itemHasConflict(item: ScheduleItemResponse, conflicts: string[]): boolean {
  if (conflicts.length === 0 || !item.fixed || item.allow_overlap) return false;
  const itemStartMs = new Date(item.start).getTime();
  const itemEndMs = new Date(item.end).getTime();
  return conflicts.some((msg) => {
    if (!msg.includes(item.label)) return false;
    const match = CONFLICT_ISO_RE.exec(msg);
    if (!match) return true;
    const conflictMs = new Date(match[1]).getTime();
    if (Number.isNaN(conflictMs) || Number.isNaN(itemStartMs) || Number.isNaN(itemEndMs)) {
      return true;
    }
    return conflictMs >= itemStartMs && conflictMs < itemEndMs;
  });
}

/** Agrupa itens, propostas e janelas livres por dateKey no fuso da sessão. */
export function groupByDateKey<T extends Interval>(
  list: T[],
  timeZone: string,
): Record<string, T[]> {
  const map: Record<string, T[]> = {};
  for (const entry of list) {
    const key = isoToDateKey(entry.start, timeZone);
    if (!map[key]) map[key] = [];
    map[key].push(entry);
  }
  for (const key of Object.keys(map)) {
    map[key].sort((a, b) => new Date(a.start).getTime() - new Date(b.start).getTime());
  }
  return map;
}

/** Retorna blocos propostos ativos (seja de optimize ou de reallocate). */
export function extractProposedBlocks(
  planningBlocks: ProposedBlock[] | undefined,
  rebalanceBlocks: ProposedBlock[] | undefined,
): ProposedBlock[] {
  return rebalanceBlocks ?? planningBlocks ?? [];
}
