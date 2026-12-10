"use client";

import { AlertTriangle, Shuffle } from "lucide-react";
import { useId, useState, type FormEvent } from "react";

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
import type {
  Interval,
  ReallocateScheduleRequest,
  ScheduleModality,
  ScheduleProposalResponse,
  ScheduleSlotKind,
  SessionPreferences,
  StudyGoal,
} from "@/types/api";

import {
  KIND_LABELS,
  MODALITY_LABELS,
  MODALITY_OPTIONS,
  buildZonedIso,
} from "./schedule-utils";

const DISRUPTION_KINDS: readonly Exclude<ScheduleSlotKind, "sleep">[] = [
  "other",
  "work",
  "class",
] as const;

interface ReallocateDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  preferences: SessionPreferences;
  horizon: Interval;
  defaultDateKey: string;
  studyGoals: StudyGoal[];
  onProposalReady: (
    proposal: ScheduleProposalResponse,
    request: ReallocateScheduleRequest,
  ) => void;
}

export function ReallocateDialog({
  open,
  onOpenChange,
  preferences,
  horizon,
  defaultDateKey,
  studyGoals,
  onProposalReady,
}: ReallocateDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? (
        <ReallocateDialogBody
          key={defaultDateKey}
          onClose={() => onOpenChange(false)}
          preferences={preferences}
          horizon={horizon}
          defaultDateKey={defaultDateKey}
          studyGoals={studyGoals}
          onProposalReady={onProposalReady}
        />
      ) : null}
    </Dialog>
  );
}

function ReallocateDialogBody({
  onClose,
  preferences,
  horizon,
  defaultDateKey,
  studyGoals,
  onProposalReady,
}: Omit<ReallocateDialogProps, "open" | "onOpenChange"> & { onClose: () => void }) {
  const formId = useId();
  const [label, setLabel] = useState("");
  const [kind, setKind] = useState<Exclude<ScheduleSlotKind, "sleep">>("other");
  const [dateKey, setDateKey] = useState(defaultDateKey);
  const [startTime, setStartTime] = useState("08:00");
  const [endTime, setEndTime] = useState("09:00");
  const [modality, setModality] = useState<ScheduleModality>("presencial");
  const [bufferBefore, setBufferBefore] = useState("0");
  const [bufferAfter, setBufferAfter] = useState("0");
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!label.trim()) {
      setError("Descreva o imprevisto para calcular o rebalanceamento.");
      return;
    }
    if (!startTime || !endTime || endTime <= startTime) {
      setError("O término do imprevisto deve ser posterior ao início.");
      return;
    }
    const beforeMin = modality === "remoto" ? 0 : Number(bufferBefore);
    const afterMin = modality === "remoto" ? 0 : Number(bufferAfter);
    if (
      Number.isNaN(beforeMin) ||
      beforeMin < 0 ||
      beforeMin > 180 ||
      Number.isNaN(afterMin) ||
      afterMin < 0 ||
      afterMin > 180
    ) {
      setError("Informe deslocamento entre 0 e 180 minutos.");
      return;
    }

    setError(null);
    setSubmitting(true);

    const request: ReallocateScheduleRequest = {
      horizon,
      disruptions: [
        {
          label: label.trim(),
          kind,
          fixed: true,
          modality,
          buffer_before_minutes: beforeMin,
          buffer_after_minutes: afterMin,
          start: buildZonedIso(dateKey, startTime, preferences.timezone),
          end: buildZonedIso(dateKey, endTime, preferences.timezone),
        },
      ],
      study_goals: studyGoals,
      disruption_note: note.trim() || null,
    };

    try {
      const proposal = await api.schedule.reallocate(request);
      onProposalReady(proposal, request);
      onClose();
    } catch (err) {
      const apiErr = isApiError(err)
        ? err
        : new ApiError(0, "unknown", "Não foi possível calcular o rebalanceamento.");
      setError(apiErr.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <DialogContent className="flex max-h-[90dvh] flex-col overflow-hidden sm:max-w-lg">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <Shuffle aria-hidden className="size-4 text-primary" />
            Adicionar imprevisto e rebalancear
          </DialogTitle>
          <DialogDescription>
            Informe o compromisso inesperado (como consulta na UBS ou reunião extra). O Vezo mostra
            quais blocos de estudo serão movidos e, ao confirmar, registra o imprevisto na agenda e
            aplica os novos horários.
          </DialogDescription>
        </DialogHeader>

        <form
          id={formId}
          onSubmit={handleSubmit}
          className="flex min-h-0 min-w-0 flex-1 flex-col gap-4 overflow-y-auto overflow-x-hidden overscroll-contain pr-1"
          noValidate
        >
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor={`${formId}-label`}>Imprevisto</Label>
            <Input
              id={`${formId}-label`}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="Ex.: Consulta ou plantão extra"
              maxLength={200}
              required
            />
          </div>

          <div className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${formId}-kind`}>Tipo</Label>
              <select
                id={`${formId}-kind`}
                value={kind}
                onChange={(e) => setKind(e.target.value as Exclude<ScheduleSlotKind, "sleep">)}
                className="h-11 w-full min-w-0 rounded-lg border border-input bg-card px-3 text-base text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                {DISRUPTION_KINDS.map((k) => (
                  <option key={k} value={k}>
                    {KIND_LABELS[k]}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${formId}-date`}>Data</Label>
              <Input
                id={`${formId}-date`}
                type="date"
                value={dateKey}
                onChange={(e) => setDateKey(e.target.value)}
                required
              />
            </div>
          </div>

          <div className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${formId}-start`}>Início</Label>
              <TimePickerField
                id={`${formId}-start`}
                label="Início"
                value={startTime}
                onChange={setStartTime}
              />
            </div>
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${formId}-end`}>Término</Label>
              <TimePickerField
                id={`${formId}-end`}
                label="Término"
                value={endTime}
                onChange={setEndTime}
              />
            </div>
          </div>

          <div className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${formId}-modality`}>Modalidade</Label>
              <select
                id={`${formId}-modality`}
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
                ? "Sem deslocamento para compromissos remotos."
                : "Informe o deslocamento de ida/volta se precisar sair de casa."}
            </div>
          </div>

          {modality !== "remoto" ? (
            <div className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${formId}-buf-before`}>
                  Deslocamento ida / antes (min)
                </Label>
                <Input
                  id={`${formId}-buf-before`}
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={180}
                  value={bufferBefore}
                  onChange={(e) => setBufferBefore(e.target.value)}
                />
              </div>
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${formId}-buf-after`}>
                  Deslocamento volta / depois (min)
                </Label>
                <Input
                  id={`${formId}-buf-after`}
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={180}
                  value={bufferAfter}
                  onChange={(e) => setBufferAfter(e.target.value)}
                />
              </div>
            </div>
          ) : null}

          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor={`${formId}-note`}>Observação (opcional)</Label>
            <Input
              id={`${formId}-note`}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Ex.: Reunião remarcada"
              maxLength={500}
            />
          </div>

          {error ? (
            <Alert variant="destructive">
              <AlertTriangle aria-hidden />
              <AlertTitle>Não foi possível rebalancear</AlertTitle>
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          ) : null}
        </form>

        <DialogFooter className="mx-0 min-w-0 shrink-0 border-t pt-3">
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
            className="h-auto min-h-11 w-full whitespace-normal py-2 text-center sm:w-auto"
          >
            {submitting ? "Calculando nova proposta…" : "Gerar proposta de rebalanceamento"}
          </Button>
        </DialogFooter>
      </DialogContent>
  );
}
