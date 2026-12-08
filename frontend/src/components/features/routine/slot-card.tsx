"use client";

import {
  AlertTriangle,
  Briefcase,
  Bus,
  CalendarClock,
  CheckCircle2,
  GraduationCap,
  Lock,
  Moon,
  Plus,
  Sparkles,
} from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type {
  Interval,
  ProposedBlock,
  ScheduleItemKind,
  ScheduleItemResponse,
  ScheduleSlot,
  SessionPreferences,
} from "@/types/api";

import {
  MODALITY_LABELS,
  durationMinutes,
  formatMinutes,
  toLocalTimeHHMM,
} from "./schedule-utils";

const KIND_CLASS: Record<ScheduleItemKind, string> = {
  class: "vezo-slot-class",
  work: "vezo-slot-work",
  commute: "vezo-slot-commute",
  study: "vezo-slot-study-confirmed",
  sleep: "vezo-slot-sleep",
  other: "vezo-slot-work",
};

function KindIcon({ kind, className }: { kind: ScheduleItemKind; className?: string }) {
  const props = { "aria-hidden": true, className: cn("size-3.5 shrink-0", className) };
  switch (kind) {
    case "class":
      return <GraduationCap {...props} />;
    case "work":
      return <Briefcase {...props} />;
    case "commute":
      return <Bus {...props} />;
    case "sleep":
      return <Moon {...props} />;
    case "study":
      return <CheckCircle2 {...props} />;
    default:
      return <CalendarClock {...props} />;
  }
}

export function ScheduleSlotCard({
  item,
  timeZone,
  hasConflict = false,
  isPast = false,
  plannerDesktop = false,
  onSelect,
}: {
  item: ScheduleItemResponse;
  timeZone: string;
  hasConflict?: boolean;
  isPast?: boolean;
  plannerDesktop?: boolean;
  onSelect: (item: ScheduleItemResponse) => void;
}) {
  const start = toLocalTimeHHMM(item.start, timeZone);
  const end = toLocalTimeHHMM(item.end, timeZone);
  const mins = durationMinutes(item.start, item.end);
  const slotClass =
    hasConflict && !isPast ? "vezo-slot-conflict" : KIND_CLASS[item.kind];

  const extraMeta: string[] = [];
  if (item.is_recurring) extraMeta.push("Semanal");
  if (item.modality && item.modality !== "presencial") {
    extraMeta.push(MODALITY_LABELS[item.modality]);
  }
  if (item.allow_overlap) extraMeta.push("Paralelo");
  if (item.buffer_before_minutes > 0) {
    extraMeta.push(`Ida ${formatMinutes(item.buffer_before_minutes)}`);
  }
  if (item.buffer_after_minutes > 0) {
    extraMeta.push(`Volta ${formatMinutes(item.buffer_after_minutes)}`);
  }

  return (
    <button
      type="button"
      onClick={() => onSelect(item)}
      title={`${item.label} · ${start}–${end} (${formatMinutes(mins)})`}
      className={cn(
        slotClass,
        "group flex min-h-11 w-full min-w-0 cursor-pointer flex-col gap-1 px-3 py-2.5 text-left transition-[filter,opacity] motion-reduce:transition-none hover:brightness-[0.97] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring dark:hover:brightness-110",
        item.kind === "commute" && "py-2",
        isPast && "opacity-60 saturate-50 hover:opacity-85",
        plannerDesktop && "lg:min-h-0 lg:gap-1 lg:px-2 lg:py-1.5",
      )}
    >
      <div className="flex w-full min-w-0 flex-wrap items-center justify-between gap-1">
        <span
          className={cn(
            "inline-flex min-w-0 items-center gap-1.5 font-mono text-xs font-semibold tabular-nums",
            plannerDesktop && "lg:gap-1 lg:text-[0.68rem]",
          )}
        >
          <KindIcon kind={item.kind} className={plannerDesktop ? "lg:size-3" : undefined} />
          <span className={cn("truncate", plannerDesktop && "lg:hidden")}>
            {start} – {end}
          </span>
          {plannerDesktop ? (
            <span className="hidden truncate lg:inline">
              {start}–{end}
            </span>
          ) : null}
          <span
            className={cn(
              "shrink-0 font-normal opacity-80",
              plannerDesktop && "lg:hidden",
            )}
          >
            ({formatMinutes(mins)})
          </span>
        </span>

        {isPast ? (
          <Badge
            variant="outline"
            className={cn(
              "text-muted-foreground",
              plannerDesktop && "lg:h-4 lg:px-1.5 lg:text-[0.65rem]",
            )}
          >
            <CheckCircle2 aria-hidden />
            Realizado
          </Badge>
        ) : hasConflict ? (
          <Badge
            variant="destructive"
            className={plannerDesktop ? "lg:h-4 lg:px-1.5 lg:text-[0.65rem]" : undefined}
          >
            <AlertTriangle aria-hidden />
            Conflito
          </Badge>
        ) : null}
      </div>

      <p
        title={item.label}
        className={cn(
          "line-clamp-2 w-full break-words text-sm leading-snug",
          isPast ? "font-medium" : "font-semibold",
          plannerDesktop && "lg:line-clamp-3 lg:text-xs lg:leading-snug",
        )}
      >
        {item.label}
      </p>

      {extraMeta.length > 0 ? (
        <p
          title={extraMeta.join(" · ")}
          className={cn(
            "truncate text-xs opacity-80",
            plannerDesktop && "lg:text-[0.68rem]",
          )}
        >
          {extraMeta.join(" · ")}
        </p>
      ) : null}
    </button>
  );
}

export function ProposedDisruptionCard({
  slot,
  timeZone,
  plannerDesktop = false,
}: {
  slot: ScheduleSlot;
  timeZone: string;
  plannerDesktop?: boolean;
}) {
  const start = toLocalTimeHHMM(slot.start, timeZone);
  const end = toLocalTimeHHMM(slot.end, timeZone);
  const mins = durationMinutes(slot.start, slot.end);

  return (
    <div
      role="group"
      className={cn(
        "flex min-w-0 flex-col gap-1.5 rounded-lg border-2 border-dashed border-warning bg-warning-subtle/70 px-3 py-2.5 text-warning-subtle-foreground",
        plannerDesktop && "lg:gap-1 lg:px-2 lg:py-1.5",
      )}
      aria-label={`Imprevisto pendente: ${slot.label}`}
    >
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1">
        <span
          className={cn(
            "inline-flex min-w-0 items-center gap-1.5 font-mono text-xs font-semibold tabular-nums",
            plannerDesktop && "lg:gap-1 lg:text-[0.68rem]",
          )}
        >
          <AlertTriangle
            aria-hidden
            className={cn("size-3.5 shrink-0", plannerDesktop && "lg:size-3")}
          />
          <span className={plannerDesktop ? "lg:hidden" : undefined}>
            {start} – {end}
          </span>
          {plannerDesktop ? (
            <span className="hidden lg:inline">
              {start}–{end}
            </span>
          ) : null}
          <span
            className={cn("font-normal opacity-80", plannerDesktop && "lg:hidden")}
          >
            ({formatMinutes(mins)})
          </span>
        </span>
        <Badge
          variant="warning"
          className={plannerDesktop ? "lg:h-4 lg:px-1.5 lg:text-[0.65rem]" : undefined}
        >
          Imprevisto
        </Badge>
      </div>
      <p
        title={slot.label}
        className={cn(
          "line-clamp-2 break-words text-sm font-semibold leading-snug",
          plannerDesktop && "lg:text-xs",
        )}
      >
        {slot.label}
      </p>
    </div>
  );
}

export function ProposedSlotCard({
  block,
  timeZone,
  tagLabel = "Proposta",
  plannerDesktop = false,
}: {
  block: ProposedBlock;
  timeZone: string;
  tagLabel?: string;
  plannerDesktop?: boolean;
}) {
  const start = toLocalTimeHHMM(block.start, timeZone);
  const end = toLocalTimeHHMM(block.end, timeZone);
  const mins = durationMinutes(block.start, block.end);

  return (
    <div
      role="group"
      className={cn(
        "vezo-slot-study-proposed flex min-w-0 flex-col gap-1.5 px-3 py-2.5",
        plannerDesktop && "lg:gap-1 lg:px-2 lg:py-1.5",
      )}
      aria-label={`Proposta pendente: ${block.title}`}
    >
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1">
        <span
          className={cn(
            "inline-flex min-w-0 items-center gap-1.5 font-mono text-xs font-semibold tabular-nums",
            plannerDesktop && "lg:gap-1 lg:text-[0.68rem]",
          )}
        >
          <Sparkles
            aria-hidden
            className={cn("size-3.5 shrink-0", plannerDesktop && "lg:size-3")}
          />
          <span className={plannerDesktop ? "lg:hidden" : undefined}>
            {start} – {end}
          </span>
          {plannerDesktop ? (
            <span className="hidden lg:inline">
              {start}–{end}
            </span>
          ) : null}
          <span
            className={cn("font-normal opacity-80", plannerDesktop && "lg:hidden")}
          >
            ({formatMinutes(mins)})
          </span>
        </span>
        <Badge
          variant="proposal"
          className={plannerDesktop ? "lg:h-4 lg:px-1.5 lg:text-[0.65rem]" : undefined}
        >
          {tagLabel}
        </Badge>
      </div>
      <p
        title={block.title}
        className={cn(
          "line-clamp-2 break-words text-sm font-semibold leading-snug",
          plannerDesktop && "lg:text-xs",
        )}
      >
        {block.title}
      </p>
    </div>
  );
}

export function ProtectedSleepCard({
  preferences,
  compact = false,
}: {
  preferences: SessionPreferences;
  compact?: boolean;
}) {
  const sleepStart = preferences.sleep_start.slice(0, 5);
  const sleepEnd = preferences.sleep_end.slice(0, 5);

  return (
    <div
      role="group"
      className={cn(
        "vezo-slot-sleep flex min-w-0 flex-col gap-1 px-3",
        compact ? "py-2" : "py-2.5",
      )}
      aria-label={`Sono protegido das ${sleepStart} às ${sleepEnd}`}
    >
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1.5">
        <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold tabular-nums">
          <Moon aria-hidden className="size-3.5 shrink-0" />
          {sleepStart} – {sleepEnd}
        </span>
        <Badge variant="outline" className="border-slot-sleep bg-slot-sleep-bg text-slot-sleep-fg">
          <Lock aria-hidden />
          Sono protegido
        </Badge>
      </div>
      {!compact ? (
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2 text-xs opacity-90">
          <span className="break-words">
            Horário reservado para descanso; nada é agendado automaticamente aqui.
          </span>
          <Link
            href="/ajustes"
            className="inline-flex min-h-11 shrink-0 items-center font-medium underline underline-offset-4 hover:opacity-100"
          >
            Ajustar em preferências
          </Link>
        </div>
      ) : null}
    </div>
  );
}

export function FreeWindowCard({
  window,
  timeZone,
  plannerDesktop = false,
  onQuickAdd,
}: {
  window: Interval;
  timeZone: string;
  plannerDesktop?: boolean;
  onQuickAdd?: (window: Interval) => void;
}) {
  const start = toLocalTimeHHMM(window.start, timeZone);
  const end = toLocalTimeHHMM(window.end, timeZone);
  const mins = durationMinutes(window.start, window.end);

  return (
    <div
      className={cn(
        "flex min-w-0 flex-wrap items-center justify-between gap-2 rounded-md border border-dashed border-border bg-muted/50 px-3 py-2 text-xs text-muted-foreground",
        plannerDesktop && "lg:flex-col lg:items-start lg:gap-1 lg:px-2 lg:py-1.5 lg:text-[0.68rem]",
      )}
    >
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-1.5 gap-y-0.5">
        <span className="font-mono font-medium text-foreground tabular-nums">
          {start} – {end}
        </span>
        <span>· Livre ({formatMinutes(mins)})</span>
      </div>
      {onQuickAdd ? (
        <Button
          type="button"
          variant="ghost"
          size="xs"
          className="shrink-0"
          onClick={() => onQuickAdd(window)}
          aria-label={`Adicionar compromisso na janela livre ${start} às ${end}`}
        >
          <Plus aria-hidden />
          Agendar
        </Button>
      ) : null}
    </div>
  );
}
