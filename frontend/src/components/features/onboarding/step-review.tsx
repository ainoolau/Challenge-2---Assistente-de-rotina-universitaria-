"use client";

import { CheckCircle2, FileText, Lock, Pencil, ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatFileSize } from "@/lib/file-validation";
import { cn } from "@/lib/utils";

import {
  KIND_LABEL,
  assessSleepWindow,
  formatBuffersLabel,
  formatCommitmentSummary,
  formatMinutesLabel,
  formatRecurrencePeriod,
  formatTimezoneLabel,
  type CommitmentDraft,
  type StepId,
  type WellbeingDraft,
} from "./onboarding-model";
import { KIND_ICON, KIND_SLOT_CLASS } from "./step-commitments";

function ReviewSection({
  title,
  onEdit,
  editLabel,
  children,
}: {
  title: string;
  onEdit: () => void;
  editLabel: string;
  children: ReactNode;
}) {
  return (
    <section className="flex flex-col gap-3 rounded-lg border bg-card p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-base font-semibold">{title}</h3>
        <Button type="button" variant="ghost" size="sm" onClick={onEdit} aria-label={editLabel}>
          <Pencil aria-hidden />
          Editar
        </Button>
      </div>
      {children}
    </section>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 border-t pt-2 first:border-t-0 first:pt-0 sm:flex-row sm:justify-between sm:gap-4">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-sm font-medium sm:text-right">{children}</dd>
    </div>
  );
}

/** Etapa 4 — Resumo editável de tudo que será enviado à API. */
export function StepReview({
  consent,
  wellbeing,
  commitments,
  attachments = [],
  savedKeys,
  onGoTo,
}: {
  consent: boolean;
  wellbeing: WellbeingDraft;
  commitments: CommitmentDraft[];
  attachments?: File[];
  savedKeys: ReadonlySet<string>;
  onGoTo: (step: StepId) => void;
}) {
  const pendingCommitments = commitments.filter((c) => !savedKeys.has(c.id));
  const pendingWeekly = pendingCommitments.filter((c) => c.recurrenceMode === "weekly").length;
  const pendingOnce = pendingCommitments.length - pendingWeekly;
  const sleepAssessment = assessSleepWindow(wellbeing.sleepStart, wellbeing.sleepEnd);

  function describePending(): string {
    if (pendingCommitments.length === 0) {
      return "Todos os compromissos já foram salvos.";
    }
    const parts: string[] = [];
    if (pendingWeekly > 0) {
      parts.push(
        pendingWeekly === 1
          ? "1 regra semanal recorrente"
          : `${pendingWeekly} regras semanais recorrentes`,
      );
    }
    if (pendingOnce > 0) {
      parts.push(pendingOnce === 1 ? "1 evento pontual" : `${pendingOnce} eventos pontuais`);
    }
    const subject = parts.join(" e ");
    const onlyWeekly = pendingWeekly > 0 && pendingOnce === 0;
    const verb =
      pendingCommitments.length === 1
        ? onlyWeekly
          ? "será salva"
          : "será salvo"
        : onlyWeekly
          ? "serão salvas"
          : "serão salvos";
    return `${subject} ${verb} na sua agenda.`;
  }

  return (
    <div className="flex flex-col gap-4">
      <p className="text-base">
        Confira tudo antes de salvar. Nada é enviado até você confirmar.
      </p>

      <ReviewSection
        title="Privacidade"
        onEdit={() => onGoTo("consent")}
        editLabel="Editar consentimento"
      >
        <p className="flex items-center gap-2 text-sm">
          {consent ? (
            <>
              <ShieldCheck aria-hidden className="size-4 text-success" />
              Consentimento aceito. A data e a hora do aceite são registradas pelo servidor.
            </>
          ) : (
            <span className="text-destructive-subtle-foreground">Consentimento pendente.</span>
          )}
        </p>
      </ReviewSection>

      <ReviewSection
        title="Sono e ritmo"
        onEdit={() => onGoTo("wellbeing")}
        editLabel="Editar sono e ritmo de estudo"
      >
        <dl className="flex flex-col gap-2">
          <Row label="Fuso horário">{formatTimezoneLabel(wellbeing.timezone)}</Row>
          <Row label="Sono protegido">
            <span className="inline-flex items-center gap-1.5 font-mono tabular-nums">
              <Lock aria-hidden className="size-3.5" />
              {wellbeing.sleepStart} – {wellbeing.sleepEnd} ({sleepAssessment.formattedDuration})
            </span>
          </Row>
          <Row label="Bloco máximo de estudo">{formatMinutesLabel(wellbeing.maxBlockMinutes)}</Row>
          <Row label="Intervalo entre blocos">{formatMinutesLabel(wellbeing.bufferMinutes)}</Row>
        </dl>
      </ReviewSection>

      <ReviewSection
        title="Compromissos fixos"
        onEdit={() => onGoTo("commitments")}
        editLabel="Editar compromissos fixos"
      >
        {commitments.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Nenhum compromisso. Você pode adicioná-los depois, direto na agenda.
          </p>
        ) : (
          <>
            <p className="text-sm text-muted-foreground">{describePending()}</p>
            <ul className="flex flex-col gap-2">
              {commitments.map((c) => {
                const fullySaved = savedKeys.has(c.id);
                const periodLabel = formatRecurrencePeriod(c);
                const buffersLabel =
                  !c.hasFlexibleDays && c.modality !== "remoto"
                    ? formatBuffersLabel(c.bufferBeforeMinutes, c.bufferAfterMinutes)
                    : null;
                return (
                  <li
                    key={c.id}
                    className={cn("flex items-start justify-between gap-3 rounded-lg p-3", KIND_SLOT_CLASS[c.kind])}
                  >
                    <div className="flex min-w-0 flex-col gap-0.5">
                      <span className="flex flex-wrap items-center gap-1.5 text-xs font-medium">
                        <span aria-hidden>{KIND_ICON[c.kind]}</span>
                        <span>{KIND_LABEL[c.kind]}</span>
                        <span>· {periodLabel}</span>
                        {buffersLabel ? <span>· {buffersLabel}</span> : null}
                        {c.allowOverlap ? <span>· Paralelo</span> : null}
                      </span>
                      <span className="line-clamp-2 text-sm font-semibold">{c.label}</span>
                      <span className="font-mono text-sm tabular-nums">
                        {formatCommitmentSummary(c)}
                      </span>
                    </div>
                    {fullySaved ? (
                      <Badge variant="success">
                        <CheckCircle2 aria-hidden />
                        Salvo
                      </Badge>
                    ) : (
                      <Badge variant="secondary">Fixo</Badge>
                    )}
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </ReviewSection>

      {attachments.length > 0 ? (
        <ReviewSection
          title="Meus Arquivos"
          onEdit={() => onGoTo("commitments")}
          editLabel="Editar arquivos anexados"
        >
          <p className="text-sm text-muted-foreground">
            {attachments.length === 1
              ? "1 arquivo será enviado para Meus Arquivos ao confirmar:"
              : `${attachments.length} arquivos serão enviados para Meus Arquivos ao confirmar:`}
          </p>
          <ul className="flex flex-col gap-1.5">
            {attachments.map((file) => (
              <li
                key={file.name}
                className="flex items-center justify-between gap-2 rounded-md border bg-secondary/40 px-3 py-2 text-sm"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <FileText aria-hidden className="size-4 shrink-0 text-muted-foreground" />
                  <span className="truncate font-medium">{file.name}</span>
                </span>
                <span className="shrink-0 font-mono text-xs text-muted-foreground tabular-nums">
                  {formatFileSize(file.size)}
                </span>
              </li>
            ))}
          </ul>
        </ReviewSection>
      ) : null}
    </div>
  );
}
