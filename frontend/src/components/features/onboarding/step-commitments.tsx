"use client";

import {
  Briefcase,
  Bus,
  CheckCircle2,
  FileText,
  Flag,
  GraduationCap,
  Image as ImageIcon,
  Mic,
  Paperclip,
  Pencil,
  Plus,
  ShieldAlert,
  Trash2,
  Wand2,
  X,
} from "lucide-react";
import { useId, useRef, useState, type ChangeEvent, type ReactNode } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { TimePickerField } from "@/components/ui/time-picker-field";
import {
  ACCEPTED_EXTENSIONS,
  MAX_ONBOARDING_FILES,
  formatFileSize,
  isAudioFile,
  isImageFile,
  validateUploadFile,
} from "@/lib/file-validation";
import { cn } from "@/lib/utils";

import { MODALITY_LABELS, MODALITY_OPTIONS } from "../routine/schedule-utils";
import { ChoiceGroup, FieldMessage } from "./onboarding-fields";
import {
  FREQUENCY_OPTIONS,
  KIND_LABEL,
  KIND_OPTIONS,
  WEEKDAYS,
  commitmentOccurrenceKeys,
  emptyCommitment,
  exampleScenario,
  formatBuffersLabel,
  formatCommitmentSchedule,
  formatWeekdays,
  hasErrors,
  occurrenceKey,
  validateCommitment,
  type CommitmentDraft,
  type CommitmentField,
  type CommitmentKind,
  type FieldErrors,
} from "./onboarding-model";

export const KIND_ICON: Record<CommitmentKind, ReactNode> = {
  class: <GraduationCap className="size-4" />,
  work: <Briefcase className="size-4" />,
  commute: <Bus className="size-4" />,
  other: <Flag className="size-4" />,
};

/** Classes de domínio de `tokens.css` (DESIGN.md §3.3). */
export const KIND_SLOT_CLASS: Record<CommitmentKind, string> = {
  class: "vezo-slot-class",
  work: "vezo-slot-work",
  commute: "vezo-slot-commute",
  other: "border bg-card",
};

export interface CommitmentFailure {
  /** Rótulos dos dias/datas que o backend recusou (ex.: "Seg", "28/11"). */
  labels: string[];
  message: string;
  kind: "sleep" | "validation" | "other";
}

interface StepCommitmentsProps {
  commitments: CommitmentDraft[];
  defaultDateKey: string;
  onChange: (next: CommitmentDraft[]) => void;
  savedKeys: ReadonlySet<string>;
  failures: Record<string, CommitmentFailure>;
  /** Compromisso aberto no editor (estado elevado para o wizard bloquear "Continuar"). */
  editing: CommitmentDraft | null;
  onEditingChange: (draft: CommitmentDraft | null) => void;
  /** Anexos opcionais para envio ao finalizar o onboarding (até 5 arquivos). */
  attachments?: File[];
  onAttachmentsChange?: (next: File[]) => void;
}

function attachmentIcon(filename: string) {
  if (isImageFile(filename)) return ImageIcon;
  if (isAudioFile(filename)) return Mic;
  return FileText;
}

/** Etapa 3 — Compromissos fixos e compromissos pontuais com data. */
export function StepCommitments({
  commitments,
  defaultDateKey,
  onChange,
  savedKeys,
  failures,
  editing,
  onEditingChange: setEditing,
  attachments,
  onAttachmentsChange,
}: StepCommitmentsProps) {
  const isNew = editing ? !commitments.some((c) => c.id === editing.id) : false;
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [attachmentWarning, setAttachmentWarning] = useState<string | null>(null);

  function save(draft: CommitmentDraft) {
    onChange(
      isNew ? [...commitments, draft] : commitments.map((c) => (c.id === draft.id ? draft : c)),
    );
    setEditing(null);
  }

  function savedDays(commitment: CommitmentDraft): number[] {
    if (commitment.frequency !== "weekly") return [];
    return commitment.weekdays.filter((d) => savedKeys.has(occurrenceKey(commitment.id, d)));
  }

  function handleAttachmentsSelected(event: ChangeEvent<HTMLInputElement>) {
    const picked = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!onAttachmentsChange || !attachments || picked.length === 0) return;

    const next = [...attachments];
    const warnings: string[] = [];

    for (const file of picked) {
      if (next.some((existing) => existing.name === file.name)) {
        warnings.push(`"${file.name}" já está na lista.`);
        continue;
      }
      const validation = validateUploadFile(file, {
        existingFilenames: next.map((item) => item.name),
        maxFiles: MAX_ONBOARDING_FILES,
        limitReachedMessage: `Você pode anexar até ${MAX_ONBOARDING_FILES} arquivos no onboarding. Os demais podem ser enviados depois em Meus Arquivos.`,
      });
      if (!validation.ok) {
        warnings.push(`${file.name}: ${validation.message}`);
        if (validation.reason === "limit_reached") break;
        continue;
      }
      next.push(file);
    }

    onAttachmentsChange(next);
    setAttachmentWarning(warnings.length > 0 ? warnings.join(" ") : null);
  }

  function removeAttachment(filename: string) {
    if (!onAttachmentsChange || !attachments) return;
    onAttachmentsChange(attachments.filter((file) => file.name !== filename));
    setAttachmentWarning(null);
  }

  return (
    <div className="flex flex-col gap-5">
      <p className="text-base">
        Cadastre seus compromissos fixos da semana ou eventos pontuais com data (como provas e
        consultas). O Vezo nunca move esses horários e só sugere estudo nos espaços livres.
      </p>

      {commitments.length === 0 ? null : (
        <ul className="flex flex-col gap-2" aria-label="Compromissos cadastrados">
          {commitments.map((commitment) => {
            const allKeys = commitmentOccurrenceKeys(commitment);
            const saved = savedDays(commitment);
            const savedCount = allKeys.filter((k) => savedKeys.has(k)).length;
            const fullySaved = allKeys.length > 0 && savedCount === allKeys.length;
            const failure = failures[commitment.id];
            if (editing?.id === commitment.id) return null;
            return (
              <li
                key={commitment.id}
                className={cn(
                  "flex flex-col gap-2 rounded-lg p-3",
                  KIND_SLOT_CLASS[commitment.kind],
                  failure && "vezo-slot-conflict",
                )}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 flex-col gap-1">
                    <span className="flex flex-wrap items-center gap-1.5 text-xs font-medium">
                      <span aria-hidden>{KIND_ICON[commitment.kind]}</span>
                      <span>{KIND_LABEL[commitment.kind]}</span>
                      {commitment.modality !== "presencial" ? (
                        <span>· {MODALITY_LABELS[commitment.modality]}</span>
                      ) : null}
                      {commitment.modality !== "remoto" &&
                      formatBuffersLabel(
                        commitment.bufferBeforeMinutes,
                        commitment.bufferAfterMinutes,
                      ) ? (
                        <span>
                          ·{" "}
                          {formatBuffersLabel(
                            commitment.bufferBeforeMinutes,
                            commitment.bufferAfterMinutes,
                          )}
                        </span>
                      ) : null}
                      {commitment.allowOverlap ? <span>· Paralelo</span> : null}
                    </span>
                    <span className="line-clamp-2 font-semibold">{commitment.label}</span>
                    <span className="font-mono text-sm tabular-nums">
                      {formatCommitmentSchedule(commitment)} ·{" "}
                      <span className="whitespace-nowrap">
                        {commitment.startTime} – {commitment.endTime}
                      </span>
                    </span>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    {fullySaved ? (
                      <Badge variant="success">
                        <CheckCircle2 aria-hidden />
                        Salvo
                      </Badge>
                    ) : (
                      <>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          onClick={() => setEditing(commitment)}
                          aria-label={`Editar ${commitment.label}`}
                        >
                          <Pencil aria-hidden />
                        </Button>
                        {savedCount === 0 ? (
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            onClick={() => onChange(commitments.filter((c) => c.id !== commitment.id))}
                            aria-label={`Remover ${commitment.label}`}
                          >
                            <Trash2 aria-hidden />
                          </Button>
                        ) : null}
                      </>
                    )}
                  </div>
                </div>
                {saved.length > 0 && !fullySaved ? (
                  <p className="text-xs">
                    {formatWeekdays(saved)} já salvo(s). Alterações valem só para os dias restantes.
                  </p>
                ) : null}
                {failure ? (
                  <p className="flex items-start gap-2 text-sm font-medium" role="status">
                    <ShieldAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
                    <span>
                      {failure.labels.join(", ")}: {failure.message}
                    </span>
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}

      {editing ? (
        <CommitmentEditor
          key={editing.id}
          initial={editing}
          isNew={isNew}
          lockedWeekdays={savedDays(editing)}
          onSave={save}
          onCancel={() => setEditing(null)}
        />
      ) : (
        <div className="flex flex-col gap-2 sm:flex-row">
          <Button
            type="button"
            variant="outline"
            onClick={() => setEditing(emptyCommitment("class", defaultDateKey))}
          >
            <Plus aria-hidden />
            Adicionar compromisso
          </Button>
        </div>
      )}

      {savedKeys.size === 0 ? (
        <div className="flex flex-col gap-2 rounded-lg border border-dashed p-4">
          <p className="text-sm text-muted-foreground">
            Só quer testar o Vezo rapidamente? Carregue uma rotina de exemplo com trabalho, aulas,
            deslocamento e um compromisso pontual.
          </p>
          <Button
            type="button"
            variant="secondary"
            className="self-start"
            onClick={() => {
              onChange(exampleScenario(defaultDateKey));
              setEditing(null);
            }}
          >
            <Wand2 aria-hidden />
            {commitments.length > 0 ? "Substituir pelo cenário exemplo" : "Carregar cenário exemplo"}
          </Button>
        </div>
      ) : null}

      {attachments && onAttachmentsChange ? (
        <section
          aria-label="Anexar documentos acadêmicos (opcional)"
          className="flex flex-col gap-3 rounded-lg border bg-card p-4"
        >
          <div className="flex flex-col gap-1">
            <h3 className="text-sm font-semibold">
              Tem grade horária, edital ou plano de ensino? Anexe agora (opcional)
            </h3>
            <p className="text-xs text-muted-foreground">
              Envie até {MAX_ONBOARDING_FILES} arquivos (PDF, DOCX, TXT, imagem ou áudio; TXT até
              1 MB, DOCX até 3 MB, demais até 4 MB). Você pode pular esta parte e enviar depois no
              Chat.
            </p>
          </div>

          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept={ACCEPTED_EXTENSIONS}
            onChange={handleAttachmentsSelected}
            className="sr-only"
            aria-label="Selecionar arquivos acadêmicos opcionais"
          />

          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={attachments.length >= MAX_ONBOARDING_FILES}
            onClick={() => fileInputRef.current?.click()}
            className="min-h-11 self-start"
          >
            <Paperclip aria-hidden />
            {attachments.length > 0
              ? `Anexar mais (${attachments.length}/${MAX_ONBOARDING_FILES})`
              : "Anexar arquivos"}
          </Button>

          {attachmentWarning ? (
            <Alert variant="warning">
              <AlertDescription className="flex items-start justify-between gap-2 text-xs">
                <span>{attachmentWarning}</span>
                <button
                  type="button"
                  onClick={() => setAttachmentWarning(null)}
                  aria-label="Fechar aviso de arquivo"
                  className="shrink-0 rounded p-1 hover:bg-muted"
                >
                  <X aria-hidden className="size-3.5" />
                </button>
              </AlertDescription>
            </Alert>
          ) : null}

          {attachments.length > 0 ? (
            <ul
              className="flex flex-wrap gap-2"
              aria-label="Arquivos selecionados para envio"
            >
              {attachments.map((file) => {
                const Icon = attachmentIcon(file.name);
                return (
                  <li
                    key={file.name}
                    className="inline-flex max-w-full items-center gap-1.5 rounded-lg border bg-secondary/60 py-1 pr-1 pl-2.5 text-xs"
                  >
                    <Icon aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />
                    <span className="truncate font-medium">{file.name}</span>
                    <span className="shrink-0 font-mono text-muted-foreground tabular-nums">
                      ({formatFileSize(file.size)})
                    </span>
                    <button
                      type="button"
                      onClick={() => removeAttachment(file.name)}
                      aria-label={`Remover ${file.name}`}
                      className="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <X aria-hidden className="size-3.5" />
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

function CommitmentEditor({
  initial,
  isNew,
  lockedWeekdays,
  onSave,
  onCancel,
}: {
  initial: CommitmentDraft;
  isNew: boolean;
  lockedWeekdays: number[];
  onSave: (draft: CommitmentDraft) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  const [errors, setErrors] = useState<FieldErrors<CommitmentField>>({});
  const ids = {
    label: useId(),
    labelError: useId(),
    kindError: useId(),
    freqError: useId(),
    date: useId(),
    dateError: useId(),
    weekdaysError: useId(),
    modalityError: useId(),
    overlap: useId(),
    start: useId(),
    startError: useId(),
    end: useId(),
    endError: useId(),
    bufferBefore: useId(),
    bufferBeforeError: useId(),
    bufferAfter: useId(),
    bufferAfterError: useId(),
  };

  function patch(next: Partial<CommitmentDraft>) {
    const merged = { ...draft, ...next };
    setDraft(merged);
    // Revalida só os campos que já mostravam erro, para não "gritar" enquanto digita.
    if (hasErrors(errors)) {
      const fresh = validateCommitment(merged);
      setErrors(
        Object.fromEntries(
          Object.entries(fresh).filter(([field]) => field in errors),
        ) as FieldErrors<CommitmentField>,
      );
    }
  }

  function toggleDay(day: number) {
    if (lockedWeekdays.includes(day)) return;
    patch({
      weekdays: draft.weekdays.includes(day)
        ? draft.weekdays.filter((d) => d !== day)
        : [...draft.weekdays, day],
    });
  }

  function submit() {
    const found = validateCommitment(draft);
    setErrors(found);
    if (hasErrors(found)) {
      const first = found.label
        ? ids.label
        : found.dateKey
          ? ids.date
          : found.startTime
            ? ids.start
            : found.endTime
              ? ids.end
              : null;
      if (first) document.getElementById(first)?.focus();
      return;
    }
    onSave({ ...draft, label: draft.label.trim() });
  }

  return (
    <div
      role="group"
      aria-label={isNew ? "Novo compromisso" : "Editar compromisso"}
      className="flex flex-col gap-4 rounded-lg border bg-card p-4"
    >
      <h3 className="text-base font-semibold">{isNew ? "Novo compromisso" : "Editar compromisso"}</h3>

      <ChoiceGroup
        name={`kind-${initial.id}`}
        legend="Categoria"
        options={KIND_OPTIONS.map((option) => ({ ...option, icon: KIND_ICON[option.value] }))}
        value={draft.kind}
        onChange={(kind) =>
          patch({
            kind,
            ...(kind === "other" && draft.weekdays.length === 0 ? { frequency: "once" } : {}),
          })
        }
        errorId={ids.kindError}
        columns="two"
      />

      <div className="flex flex-col gap-2">
        <Label htmlFor={ids.label}>Nome</Label>
        <Input
          id={ids.label}
          value={draft.label}
          maxLength={200}
          placeholder={
            draft.kind === "other"
              ? "Ex.: Consulta médica ou Prova de Cálculo"
              : draft.kind === "work"
                ? "Ex.: Estágio ou Trabalho"
                : draft.kind === "commute"
                  ? "Ex.: Ônibus até a faculdade"
                  : "Ex.: Aula de Cálculo"
          }
          onChange={(event) => patch({ label: event.target.value })}
          aria-invalid={errors.label ? true : undefined}
          aria-describedby={errors.label ? ids.labelError : undefined}
          autoComplete="off"
        />
        <FieldMessage id={ids.labelError}>{errors.label}</FieldMessage>
      </div>

      {lockedWeekdays.length === 0 ? (
        <ChoiceGroup
          name={`freq-${initial.id}`}
          legend="Frequência"
          options={FREQUENCY_OPTIONS}
          value={draft.frequency}
          onChange={(frequency) => patch({ frequency })}
          errorId={ids.freqError}
          columns="two"
        />
      ) : null}

      {draft.frequency === "once" ? (
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.date}>Data</Label>
          <Input
            id={ids.date}
            type="date"
            value={draft.dateKey}
            onChange={(event) => patch({ dateKey: event.target.value })}
            aria-invalid={errors.dateKey ? true : undefined}
            aria-describedby={errors.dateKey ? ids.dateError : undefined}
          />
          <FieldMessage id={ids.dateError}>{errors.dateKey}</FieldMessage>
        </div>
      ) : (
        <fieldset
          className="flex flex-col gap-2"
          aria-describedby={errors.weekdays ? ids.weekdaysError : undefined}
        >
          <legend className="mb-1 text-sm font-medium">Dias da semana</legend>
          <div className="grid grid-cols-7 gap-1">
            {WEEKDAYS.map((day, index) => {
              const pressed = draft.weekdays.includes(index);
              const locked = lockedWeekdays.includes(index);
              return (
                <button
                  key={day.short}
                  type="button"
                  aria-pressed={pressed}
                  aria-label={`${day.long}${locked ? " (já salvo)" : ""}`}
                  disabled={locked}
                  onClick={() => toggleDay(index)}
                  className={cn(
                    "flex h-11 items-center justify-center rounded-lg border text-sm font-medium transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-60",
                    pressed
                      ? "border-primary bg-primary text-primary-foreground"
                      : "border-border bg-card hover:bg-muted",
                  )}
                >
                  {day.short}
                </button>
              );
            })}
          </div>
          <FieldMessage id={ids.weekdaysError}>{errors.weekdays}</FieldMessage>
        </fieldset>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.start}>Início</Label>
          <TimePickerField
            id={ids.start}
            label="Início"
            value={draft.startTime}
            onChange={(startTime) => patch({ startTime })}
            invalid={Boolean(errors.startTime)}
            describedBy={errors.startTime ? ids.startError : undefined}
          />
          <FieldMessage id={ids.startError}>{errors.startTime}</FieldMessage>
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor={ids.end}>Término</Label>
          <TimePickerField
            id={ids.end}
            label="Término"
            value={draft.endTime}
            onChange={(endTime) => patch({ endTime })}
            invalid={Boolean(errors.endTime)}
            describedBy={errors.endTime ? ids.endError : undefined}
          />
          <FieldMessage id={ids.endError}>{errors.endTime}</FieldMessage>
        </div>
      </div>

      <ChoiceGroup
        name={`modality-${initial.id}`}
        legend="Modalidade"
        description={
          draft.modality === "remoto"
            ? "Compromissos remotos não reservam tempo de deslocamento."
            : "Presencial e híbrido permitem informar o tempo de deslocamento de ida e volta."
        }
        options={MODALITY_OPTIONS.map((value) => ({ value, label: MODALITY_LABELS[value] }))}
        value={draft.modality}
        onChange={(modality) =>
          patch({
            modality,
            ...(modality === "remoto"
              ? { bufferBeforeMinutes: 0, bufferAfterMinutes: 0 }
              : {}),
          })
        }
        errorId={ids.modalityError}
      />

      {draft.modality !== "remoto" ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="flex flex-col gap-2">
            <Label htmlFor={ids.bufferBefore}>Deslocamento ida / antes (min)</Label>
            <Input
              id={ids.bufferBefore}
              type="number"
              min={0}
              max={180}
              value={draft.bufferBeforeMinutes}
              onChange={(event) => {
                const parsed = event.target.value === "" ? 0 : Number(event.target.value);
                patch({ bufferBeforeMinutes: Number.isNaN(parsed) ? 0 : parsed });
              }}
              aria-invalid={errors.bufferBeforeMinutes ? true : undefined}
              aria-describedby={
                errors.bufferBeforeMinutes ? ids.bufferBeforeError : undefined
              }
              className="font-mono tabular-nums"
            />
            <FieldMessage id={ids.bufferBeforeError}>
              {errors.bufferBeforeMinutes}
            </FieldMessage>
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor={ids.bufferAfter}>Deslocamento volta / depois (min)</Label>
            <Input
              id={ids.bufferAfter}
              type="number"
              min={0}
              max={180}
              value={draft.bufferAfterMinutes}
              onChange={(event) => {
                const parsed = event.target.value === "" ? 0 : Number(event.target.value);
                patch({ bufferAfterMinutes: Number.isNaN(parsed) ? 0 : parsed });
              }}
              aria-invalid={errors.bufferAfterMinutes ? true : undefined}
              aria-describedby={
                errors.bufferAfterMinutes ? ids.bufferAfterError : undefined
              }
              className="font-mono tabular-nums"
            />
            <FieldMessage id={ids.bufferAfterError}>
              {errors.bufferAfterMinutes}
            </FieldMessage>
          </div>
        </div>
      ) : null}

      <label
        htmlFor={ids.overlap}
        className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm has-[:checked]:border-primary has-[:checked]:bg-accent"
      >
        <input
          id={ids.overlap}
          type="checkbox"
          checked={draft.allowOverlap}
          onChange={(event) => patch({ allowOverlap: event.target.checked })}
          className="mt-0.5 size-5 shrink-0 accent-primary"
        />
        <span>
          <strong>Pode ocorrer em paralelo</strong> — permite coexistir com outro compromisso no
          mesmo horário sem gerar alerta de conflito.
        </span>
      </label>

      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancelar
        </Button>
        <Button type="button" onClick={submit}>
          {isNew ? "Adicionar à lista" : "Salvar alterações"}
        </Button>
      </div>
    </div>
  );
}
