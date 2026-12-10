"use client";

import { CalendarPlus, Check, Clock3, X } from "lucide-react";
import { useState } from "react";

import {
  formatMinutes,
  formatShortDateTime,
  toLocalTimeHHMM,
} from "@/components/features/routine/schedule-utils";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, isApiError } from "@/lib/api";
import type { PlanningProposal, StudyGoal } from "@/types/api";

type ActionState = "pending" | "confirmed" | "rejected";

interface ChatProposalProps {
  proposal: PlanningProposal | null;
  proposalId: string | null;
  goalsById?: Record<string, StudyGoal>;
  timeZone?: string;
  onSessionExpired?: () => void;
}

export function ChatProposal({
  proposal,
  proposalId,
  goalsById,
  timeZone = "America/Sao_Paulo",
  onSessionExpired,
}: ChatProposalProps) {
  const [status, setStatus] = useState<ActionState>("pending");
  const [busy, setBusy] = useState<"confirm" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!proposal || !proposalId) return null;

  const blockTitleByGoalId = new Map<string, string>();
  for (const block of proposal.proposed_blocks) {
    if (!blockTitleByGoalId.has(block.goal_id) && block.title) {
      blockTitleByGoalId.set(block.goal_id, block.title);
    }
  }

  function resolveGoalTitle(goalId: string): string {
    return (
      goalsById?.[goalId]?.title ??
      blockTitleByGoalId.get(goalId) ??
      "Demanda cadastrada"
    );
  }

  async function act(action: "confirm" | "reject") {
    if (!proposalId || busy || status !== "pending") return;
    setBusy(action);
    setError(null);
    try {
      if (action === "confirm") {
        await api.schedule.confirmProposal(proposalId);
        setStatus("confirmed");
        // A tela de rotina escuta este evento e recarrega a agenda do backend.
        window.dispatchEvent(new Event("vezo:schedule-updated"));
      } else {
        await api.schedule.rejectProposal(proposalId);
        setStatus("rejected");
      }
    } catch (cause) {
      if (isApiError(cause) && cause.kind === "unauthorized") {
        onSessionExpired?.();
        return;
      }
      setError(
        isApiError(cause)
          ? cause.message
          : "Não foi possível concluir a ação. Tente novamente.",
      );
    } finally {
      setBusy(null);
    }
  }

  return (
    <section
      aria-label="Sugestão de agenda"
      className="space-y-3 rounded-lg border-2 border-dashed border-slot-study-proposed bg-slot-study-proposed-bg p-3 text-slot-study-proposed-fg"
    >
      <div className="flex flex-wrap items-center gap-2">
        <CalendarPlus aria-hidden className="size-4 shrink-0" />
        <h3 className="font-semibold">Sugestão de agenda</h3>
        <Badge variant={status === "pending" ? "proposal" : "outline"}>
          {status === "pending"
            ? "Aguardando confirmação"
            : status === "confirmed"
              ? "Aplicada"
              : "Descartada"}
        </Badge>
      </div>
      <p className="text-sm">{proposal.diff_summary}</p>
      <p className="text-xs">
        {status === "pending"
          ? "Nada foi alterado na sua agenda ainda. Confirme se quiser salvar estes horários."
          : status === "confirmed"
            ? "Agenda atualizada após sua confirmação."
            : "Sugestão descartada. Sua agenda permaneceu intacta."}
      </p>
      {proposal.proposed_blocks.length > 0 && (
        <ul className="space-y-2" aria-label="Blocos de estudo sugeridos">
          {proposal.proposed_blocks.map((block, index) => (
            <li
              key={`${block.goal_id}-${block.start}-${index}`}
              className="rounded-md border border-dashed border-slot-study-proposed bg-card p-2.5 text-card-foreground"
            >
              <div className="font-medium">{block.title}</div>
              <div className="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground">
                <Clock3 aria-hidden className="size-3.5 shrink-0" />
                <time dateTime={block.start}>
                  {formatShortDateTime(block.start, timeZone)}
                </time>
                <span aria-hidden>–</span>
                <time dateTime={block.end}>{toLocalTimeHHMM(block.end, timeZone)}</time>
              </div>
            </li>
          ))}
        </ul>
      )}
      {proposal.unallocated.length > 0 && (
        <Alert variant="warning">
          <AlertDescription>
            <strong>Tempo que ainda não coube nesta semana:</strong>{" "}
            {proposal.unallocated
              .map(
                (item) =>
                  `${resolveGoalTitle(item.goal_id)} (${formatMinutes(item.remaining_minutes)})`,
              )
              .join("; ")}
            . Seu sono protegido e compromissos fixos foram mantidos.
          </AlertDescription>
        </Alert>
      )}
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {status === "pending" && (
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            onClick={() => void act("confirm")}
            disabled={busy !== null}
          >
            <Check aria-hidden />
            {busy === "confirm" ? "Confirmando…" : "Confirmar e aplicar"}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => void act("reject")}
            disabled={busy !== null}
          >
            <X aria-hidden />
            {busy === "reject" ? "Descartando…" : "Descartar"}
          </Button>
        </div>
      )}
    </section>
  );
}
