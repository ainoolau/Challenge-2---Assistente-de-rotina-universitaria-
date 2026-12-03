"use client";

import {
  AlertTriangle,
  ArrowRight,
  Check,
  ChevronDown,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import type { ApiError } from "@/lib/api";
import type { ScheduleProposalResponse, StudyGoal } from "@/types/api";

import {
  classifyConflictError,
  durationMinutes,
  formatDayHeader,
  formatMinutes,
  formatShortDateTime,
  isoToDateKey,
  toLocalTimeHHMM,
} from "./schedule-utils";

interface ProposalReviewPanelProps {
  proposal: ScheduleProposalResponse;
  timeZone: string;
  goalsById: Record<string, StudyGoal>;
  busyAction: "confirm" | "reject" | "recalculate" | null;
  actionError: ApiError | null;
  onConfirm: () => void;
  onReject: () => void;
  onRecalculate?: () => void;
  weekKeys?: string[];
  excludedDates?: string[];
  onToggleExcludedDate?: (dateKey: string) => void;
}

export function ProposalReviewPanel({
  proposal,
  timeZone,
  goalsById,
  busyAction,
  actionError,
  onConfirm,
  onReject,
  onRecalculate,
  weekKeys,
  excludedDates = [],
  onToggleExcludedDate,
}: ProposalReviewPanelProps) {
  const isReallocate = proposal.proposal_type === "reallocate" && proposal.rebalance !== null;
  const rebalance = proposal.rebalance;
  const planning = proposal.planning;

  const diffSummary = rebalance?.diff_summary ?? planning?.diff_summary ?? "";
  const unallocated = rebalance?.unallocated ?? planning?.unallocated ?? [];
  const reasons = rebalance?.reasons ?? [];
  const proposedBlocks = rebalance?.proposed_blocks ?? planning?.proposed_blocks ?? [];
  const inputConflicts = proposal.input_conflicts ?? [];

  const isVersionConflict =
    actionError?.kind === "conflict" && classifyConflictError(actionError.message) === "version";

  const goalLabel = (goalId: string) => goalsById[goalId]?.title ?? goalId;

  return (
    <Card className="min-w-0 border-2 border-dashed border-slot-study-proposed bg-card [--card-spacing:--spacing(3.5)] sm:[--card-spacing:--spacing(4)]">
      <CardHeader className="gap-2">
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <Sparkles aria-hidden className="size-4 shrink-0 text-slot-study-proposed" />
            <CardTitle className="break-words text-base sm:text-lg">
              {isReallocate ? "Revisar proposta de rebalanceamento" : "Revisar proposta de estudos"}
            </CardTitle>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge variant="proposal">Aguardando confirmação</Badge>
          </div>
        </div>
        <CardDescription>
          Nenhuma alteração foi gravada na sua agenda. Os blocos tracejados abaixo só serão
          aplicados após você clicar em <strong>Confirmar e aplicar</strong>.
        </CardDescription>
      </CardHeader>

      <CardContent className="flex min-w-0 flex-col gap-4">
        {diffSummary ? (
          <div className="break-words rounded-lg border bg-muted/60 px-3 py-2.5 text-sm text-foreground">
            {diffSummary}
          </div>
        ) : null}

        {inputConflicts.length > 0 ? (
          <Alert variant="destructive">
            <AlertTriangle aria-hidden />
            <AlertTitle>
              {inputConflicts.length === 1
                ? "1 conflito entre compromissos fixos detectado"
                : `${inputConflicts.length} conflitos entre compromissos fixos detectados`}
            </AlertTitle>
            <AlertDescription className="flex min-w-0 flex-col gap-2">
              <p className="break-words">
                Compromissos fixos sobrepostos foram preservados sem alteração automática.
              </p>
              <details className="group">
                <summary className="inline-flex cursor-pointer list-none items-center gap-1 text-xs font-medium underline underline-offset-4 select-none [&::-webkit-details-marker]:hidden">
                  <ChevronDown
                    aria-hidden
                    className="size-3.5 transition-transform group-open:rotate-180"
                  />
                  Ver {inputConflicts.length}{" "}
                  {inputConflicts.length === 1 ? "detalhe" : "detalhes"}
                </summary>
                <ul className="mt-2 list-disc space-y-1 pl-4 text-xs">
                  {inputConflicts.map((msg, idx) => (
                    <li key={idx} className="break-words">
                      {msg}
                    </li>
                  ))}
                </ul>
              </details>
            </AlertDescription>
          </Alert>
        ) : null}

        {reasons.length > 0 ? (
          <div className="flex flex-col gap-1.5">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Resumo das mudanças
            </p>
            <ul className="list-disc space-y-1 pl-5 text-sm text-foreground">
              {reasons.map((reason, idx) => (
                <li key={idx}>{reason}</li>
              ))}
            </ul>
          </div>
        ) : null}

        {isReallocate && rebalance ? (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap gap-2">
              <Badge variant="proposal">+{rebalance.diff.added.length} adicionados</Badge>
              <Badge variant="warning">{rebalance.diff.moved.length} movidos</Badge>
              <Badge variant="secondary">{rebalance.diff.kept.length} preservados</Badge>
              {rebalance.diff.removed.length > 0 ? (
                <Badge variant="destructive">{rebalance.diff.removed.length} removidos</Badge>
              ) : null}
            </div>

            {rebalance.diff.moved.length > 0 ? (
              <div className="flex flex-col gap-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Blocos movidos (antes → depois)
                </p>
                <ul className="flex flex-col gap-2">
                  {rebalance.diff.moved.map((m, idx) => (
                    <li
                      key={`${m.goal_id}-${idx}`}
                      className="vezo-slot-study-proposed flex flex-col gap-1.5 px-3 py-2.5 text-sm"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold">{m.title}</span>
                        <Badge variant="warning">Movido</Badge>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 font-mono text-xs tabular-nums">
                        <span className="line-through opacity-75">
                          {formatShortDateTime(m.previous_start, timeZone)}–
                          {toLocalTimeHHMM(m.previous_end, timeZone)}
                        </span>
                        <ArrowRight aria-hidden className="size-3.5 shrink-0" />
                        <span className="font-semibold">
                          {formatShortDateTime(m.new_start, timeZone)}–
                          {toLocalTimeHHMM(m.new_end, timeZone)}
                        </span>
                      </div>
                      <p className="text-xs opacity-90">{m.reason}</p>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {rebalance.diff.added.length > 0 ? (
              <div className="flex flex-col gap-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Novos blocos sugeridos
                </p>
                <ul className="flex flex-col gap-2">
                  {rebalance.diff.added.map((block, idx) => (
                    <li
                      key={`${block.goal_id}-add-${idx}`}
                      className="vezo-slot-study-proposed flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm"
                    >
                      <div>
                        <p className="font-semibold">{block.title}</p>
                        <p className="font-mono text-xs tabular-nums">
                          {formatShortDateTime(block.start, timeZone)}–
                          {toLocalTimeHHMM(block.end, timeZone)} (
                          {formatMinutes(durationMinutes(block.start, block.end))})
                        </p>
                      </div>
                      <Badge variant="proposal">+ Adicionado</Badge>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {rebalance.diff.removed.length > 0 ? (
              <div className="flex flex-col gap-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Blocos removidos / fragmentados
                </p>
                <ul className="flex flex-col gap-1.5">
                  {rebalance.diff.removed.map((block, idx) => (
                    <li
                      key={`${block.goal_id}-rem-${idx}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-destructive/40 bg-destructive-subtle px-3 py-2 text-xs text-destructive-subtle-foreground"
                    >
                      <span className="line-through font-medium">{block.title}</span>
                      <span className="font-mono tabular-nums">
                        {formatShortDateTime(block.start, timeZone)}–
                        {toLocalTimeHHMM(block.end, timeZone)}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {rebalance.diff.kept.length > 0 ? (
              <details className="group rounded-lg border bg-muted/30 px-3 py-2">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-xs font-medium text-muted-foreground hover:text-foreground select-none [&::-webkit-details-marker]:hidden">
                  <span>Blocos preservados ({rebalance.diff.kept.length})</span>
                  <ChevronDown
                    aria-hidden
                    className="size-3.5 shrink-0 transition-transform group-open:rotate-180"
                  />
                </summary>
                <ul className="mt-2 flex flex-col gap-1.5">
                  {rebalance.diff.kept.map((block, idx) => (
                    <li
                      key={`${block.goal_id}-kept-${idx}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-background px-3 py-2 text-xs text-foreground"
                    >
                      <span className="font-medium">{block.title}</span>
                      <span className="font-mono text-muted-foreground tabular-nums">
                        {formatShortDateTime(block.start, timeZone)}–
                        {toLocalTimeHHMM(block.end, timeZone)}
                      </span>
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            {weekKeys && weekKeys.length > 0 && onToggleExcludedDate ? (
              <details className="group rounded-lg border bg-muted/30 px-3 py-2">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-xs font-medium text-muted-foreground hover:text-foreground select-none [&::-webkit-details-marker]:hidden">
                  <span>
                    Evitar dias específicos
                    {excludedDates.length > 0
                      ? ` (${excludedDates.length} ${excludedDates.length === 1 ? "dia evitado" : "dias evitados"})`
                      : ""}
                  </span>
                  <ChevronDown
                    aria-hidden
                    className="size-3.5 shrink-0 transition-transform group-open:rotate-180"
                  />
                </summary>
                <div className="mt-2.5 flex flex-col gap-2">
                  <p className="text-xs text-muted-foreground">
                    Desmarque os dias que quiser evitar e clique em{" "}
                    <strong className="text-foreground">Gerar nova sugestão</strong>.
                  </p>
                  <div
                    className="flex flex-wrap gap-1.5"
                    role="group"
                    aria-label="Dias disponíveis para estudo"
                  >
                    {weekKeys.map((dk) => {
                      const header = formatDayHeader(dk);
                      const excluded = excludedDates.includes(dk);
                      return (
                        <Button
                          key={dk}
                          type="button"
                          size="sm"
                          variant={excluded ? "outline" : "secondary"}
                          aria-pressed={!excluded}
                          disabled={busyAction !== null}
                          onClick={() => onToggleExcludedDate(dk)}
                          className={
                            excluded
                              ? "h-8 px-2.5 text-xs text-muted-foreground line-through opacity-75"
                              : "h-8 px-2.5 text-xs font-medium"
                          }
                        >
                          {header.weekdayShort} {header.dayMonth}
                        </Button>
                      );
                    })}
                  </div>
                </div>
              </details>
            ) : null}

            <div className="flex flex-col gap-2">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Blocos sugeridos ({proposedBlocks.length})
              </p>
              {proposedBlocks.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  Nenhum bloco pôde ser encaixado nas janelas livres dos dias selecionados.
                </p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {proposedBlocks.map((block, idx) => {
                    const blockDayKey = isoToDateKey(block.start, timeZone);
                    const isMarkedExcluded = excludedDates.includes(blockDayKey);
                    return (
                      <li
                        key={`${block.goal_id}-${idx}`}
                        className="vezo-slot-study-proposed flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm"
                      >
                        <div>
                          <p className="font-semibold">{block.title}</p>
                          <p className="font-mono text-xs tabular-nums">
                            {formatShortDateTime(block.start, timeZone)}–
                            {toLocalTimeHHMM(block.end, timeZone)} (
                            {formatMinutes(durationMinutes(block.start, block.end))})
                          </p>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {onToggleExcludedDate ? (
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              disabled={busyAction !== null}
                              onClick={() => onToggleExcludedDate(blockDayKey)}
                              className="h-7 px-2 text-xs"
                            >
                              {isMarkedExcluded ? "Dia evitado" : "Evitar este dia"}
                            </Button>
                          ) : null}
                          <Badge variant="proposal">Proposta</Badge>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>
        )}

        {unallocated.length > 0 ? (
          <Alert variant="warning">
            <AlertTriangle aria-hidden />
            <AlertTitle>Minutos não alocados (sono e fixos preservados)</AlertTitle>
            <AlertDescription>
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {unallocated.map((u) => (
                  <li key={u.goal_id}>
                    <strong>{goalLabel(u.goal_id)}</strong>: faltaram{" "}
                    <span className="font-mono font-semibold">
                      {formatMinutes(u.remaining_minutes)}
                    </span>{" "}
                    antes do prazo sem invadir sono protegido ou compromissos fixos.
                  </li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        ) : (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <ShieldCheck aria-hidden className="size-4 text-success" />
            <span>Verificado: seu sono e compromissos fixos estão preservados.</span>
          </div>
        )}

        {actionError ? (
          <Alert variant="destructive">
            <AlertTriangle aria-hidden />
            <AlertTitle>
              {isVersionConflict
                ? "Sua agenda mudou enquanto você revisava"
                : "Não foi possível aplicar a proposta"}
            </AlertTitle>
            <AlertDescription className="flex flex-col gap-2">
              <span>{actionError.message}</span>
              {isVersionConflict && onRecalculate ? (
                <div>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={busyAction !== null}
                    onClick={onRecalculate}
                  >
                    <RefreshCw aria-hidden />
                    {busyAction === "recalculate" ? "Recalculando…" : "Recalcular proposta"}
                  </Button>
                </div>
              ) : null}
            </AlertDescription>
          </Alert>
        ) : null}
      </CardContent>

      <Separator />

      <CardFooter className="flex flex-col-reverse gap-2 pt-4 sm:flex-row sm:justify-end">
        <Button
          type="button"
          variant="outline"
          disabled={busyAction !== null}
          onClick={onReject}
          className="w-full sm:w-auto"
        >
          <X aria-hidden />
          {busyAction === "reject" ? "Descartando…" : "Descartar"}
        </Button>
        {!isReallocate && onRecalculate ? (
          <Button
            type="button"
            variant="secondary"
            disabled={busyAction !== null}
            onClick={onRecalculate}
            className="w-full sm:w-auto"
          >
            <RefreshCw aria-hidden />
            {busyAction === "recalculate" ? "Gerando…" : "Gerar nova sugestão"}
          </Button>
        ) : null}
        <Button
          type="button"
          disabled={busyAction !== null || isVersionConflict}
          onClick={onConfirm}
          className="w-full sm:w-auto"
        >
          <Check aria-hidden />
          {busyAction === "confirm" ? "Aplicando…" : "Confirmar e aplicar"}
        </Button>
      </CardFooter>
    </Card>
  );
}
