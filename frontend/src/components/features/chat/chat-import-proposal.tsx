"use client";

import { CalendarPlus, Check, Clock3, Pencil, Plus, Trash2, X } from "lucide-react";
import { useState } from "react";

import {
  formatShortDateTime,
  KIND_LABELS,
  MODALITY_LABELS,
  toLocalTimeHHMM,
} from "@/components/features/routine/schedule-utils";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, isApiError } from "@/lib/api";
import type {
  ScheduleImportOperation,
  ScheduleImportProposalResponse,
} from "@/types/api";

type ActionState = "pending" | "confirmed" | "rejected";

interface ChatImportProposalProps {
  proposal: ScheduleImportProposalResponse;
  timeZone?: string;
  onSessionExpired?: () => void;
  onDismiss?: () => void;
}

function actionMeta(action: ScheduleImportOperation["action"]) {
  if (action === "add") {
    return { label: "Adicionar", Icon: Plus, badgeVariant: "secondary" as const };
  }
  if (action === "update") {
    return { label: "Alterar", Icon: Pencil, badgeVariant: "outline" as const };
  }
  return { label: "Remover", Icon: Trash2, badgeVariant: "destructive" as const };
}

export function ChatImportProposal({
  proposal,
  timeZone = "America/Sao_Paulo",
  onSessionExpired,
  onDismiss,
}: ChatImportProposalProps) {
  const [status, setStatus] = useState<ActionState>("pending");
  const [busy, setBusy] = useState<"confirm" | "reject" | null>(null);
  const [resultMessage, setResultMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const isEmpty = proposal.status === "empty" || !proposal.proposal_id;

  async function act(action: "confirm" | "reject") {
    if (!proposal.proposal_id || busy || status !== "pending") return;
    setBusy(action);
    setError(null);
    try {
      if (action === "confirm") {
        const res = await api.schedule.confirmImport(proposal.proposal_id);
        setStatus("confirmed");
        setResultMessage(res.message);
        window.dispatchEvent(new Event("vezo:schedule-updated"));
      } else {
        const res = await api.schedule.rejectImport(proposal.proposal_id);
        setStatus("rejected");
        setResultMessage(res.message);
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
      aria-label="Sugestão de atualização da agenda por documento"
      className="space-y-3 rounded-lg border-2 border-dashed border-slot-study-proposed bg-slot-study-proposed-bg p-3 text-slot-study-proposed-fg"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <CalendarPlus aria-hidden className="size-4 shrink-0" />
          <h3 className="text-sm font-semibold">
            {proposal.filename === "Mensagem no chat"
              ? "Sugestão de alteração na agenda"
              : `Sugestão a partir de ${proposal.filename}`}
          </h3>
          <Badge variant={status === "pending" && !isEmpty ? "proposal" : "outline"}>
            {isEmpty
              ? "Sem alterações"
              : status === "pending"
                ? "Aguardando confirmação"
                : status === "confirmed"
                  ? "Aplicada"
                  : "Descartada"}
          </Badge>
        </div>
        {onDismiss && (isEmpty || status !== "pending") && (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={onDismiss}
            aria-label="Fechar sugestão"
            className="h-7 px-2 text-xs"
          >
            <X aria-hidden className="size-3.5" />
          </Button>
        )}
      </div>

      <p className="text-xs leading-relaxed">{proposal.summary}</p>

      {!isEmpty && (
        <p className="text-xs">
          {status === "pending"
            ? "Nada foi alterado na sua agenda ainda. Revise os itens extraídos e confirme se quiser aplicar."
            : (resultMessage ??
              (status === "confirmed"
                ? "Agenda atualizada após sua confirmação."
                : "Sugestão descartada. Sua agenda permaneceu intacta."))}
        </p>
      )}

      {proposal.operations.length > 0 && (
        <ul className="space-y-2" aria-label="Alterações sugeridas na agenda">
          {proposal.operations.map((op) => {
            const { label, Icon, badgeVariant } = actionMeta(op.action);
            const item = op.item;
            return (
              <li
                key={op.op_id}
                className="space-y-1 rounded-md border border-dashed border-slot-study-proposed bg-card p-2.5 text-xs text-card-foreground"
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge variant={badgeVariant} className="gap-1">
                    <Icon aria-hidden className="size-3" />
                    {label}
                  </Badge>
                  <span className="font-medium">
                    {item?.label ?? op.target_label ?? "Compromisso"}
                  </span>
                  {item?.kind && (
                    <Badge variant="outline">
                      {KIND_LABELS[item.kind] ?? item.kind}
                    </Badge>
                  )}
                  {item?.modality && (
                    <Badge variant="outline">
                      {MODALITY_LABELS[item.modality] ?? item.modality}
                    </Badge>
                  )}
                </div>

                {op.previous_summary && (
                  <p className="text-muted-foreground">
                    Atual na agenda: {op.previous_summary}
                  </p>
                )}

                {item && (
                  <div className="flex items-center gap-1.5 text-muted-foreground">
                    <Clock3 aria-hidden className="size-3.5 shrink-0" />
                    <time dateTime={item.start}>
                      {formatShortDateTime(item.start, timeZone)}
                    </time>
                    <span aria-hidden>–</span>
                    <time dateTime={item.end}>
                      {toLocalTimeHHMM(item.end, timeZone)}
                    </time>
                  </div>
                )}

                <p className="text-muted-foreground">Motivo: {op.reason}</p>
              </li>
            );
          })}
        </ul>
      )}

      {proposal.warnings.length > 0 && (
        <Alert variant="warning">
          <AlertDescription className="space-y-1 text-xs">
            <strong>Avisos de auditoria:</strong>
            <ul className="list-disc pl-4">
              {proposal.warnings.map((warning, idx) => (
                <li key={idx}>{warning}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}

      {error && (
        <Alert variant="destructive">
          <AlertDescription className="text-xs">{error}</AlertDescription>
        </Alert>
      )}

      {!isEmpty && status === "pending" && (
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
