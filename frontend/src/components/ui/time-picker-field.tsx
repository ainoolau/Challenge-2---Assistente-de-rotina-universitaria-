"use client";

import { useMemo } from "react";

import { cn } from "@/lib/utils";

const HOURS = Array.from({ length: 24 }, (_, idx) => String(idx).padStart(2, "0"));
const BASE_MINUTES = Array.from({ length: 12 }, (_, idx) =>
  String(idx * 5).padStart(2, "0"),
);

const selectBaseClass =
  "h-11 min-w-0 flex-1 rounded-lg border border-input bg-card px-2.5 font-mono text-base tabular-nums text-foreground outline-none transition-colors focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 dark:bg-input/30";

function splitHHMM(value: string): { hour: string; minute: string } {
  const match = /^(\d{2}):(\d{2})/.exec(value.trim());
  if (!match) return { hour: "", minute: "" };
  return { hour: match[1] ?? "", minute: match[2] ?? "" };
}

interface TimePickerFieldProps {
  /** ID aplicado ao seletor de hora (permite `<Label htmlFor={id}>` e foco em erros). */
  id: string;
  /** Rótulo descritivo do campo (ex.: "Início", "Dormir às") para acessibilidade. */
  label: string;
  /** Valor no formato `"HH:MM"` ou `""`. */
  value: string;
  onChange: (next: string) => void;
  invalid?: boolean;
  describedBy?: string;
  disabled?: boolean;
  className?: string;
}

/**
 * Seletor acessível de horário em 2 controles (Hora + Minuto de 5 em 5 min).
 *
 * Substitui `<input type="time">` nativo para eliminar o corte do botão "Definir"
 * no relógio do Android/Chrome, evitar auto-zoom no iOS (`text-base`) e suportar
 * horários universitários reais (ex.: 08:00–09:50, 19:00–20:40).
 */
export function TimePickerField({
  id,
  label,
  value,
  onChange,
  invalid,
  describedBy,
  disabled,
  className,
}: TimePickerFieldProps) {
  const { hour, minute } = splitHHMM(value);

  const minuteOptions = useMemo(() => {
    if (minute && !BASE_MINUTES.includes(minute)) {
      return [...BASE_MINUTES, minute].sort();
    }
    return BASE_MINUTES;
  }, [minute]);

  function handleHourChange(nextHour: string) {
    if (!nextHour) {
      onChange("");
      return;
    }
    onChange(`${nextHour}:${minute || "00"}`);
  }

  function handleMinuteChange(nextMinute: string) {
    if (!nextMinute) {
      if (!hour) {
        onChange("");
      } else {
        onChange(`${hour}:00`);
      }
      return;
    }
    onChange(`${hour || "08"}:${nextMinute}`);
  }

  return (
    <div className={cn("flex items-center gap-1.5", className)}>
      <select
        id={id}
        value={hour}
        disabled={disabled}
        onChange={(event) => handleHourChange(event.target.value)}
        aria-label={`${label} — hora`}
        aria-invalid={invalid ? true : undefined}
        aria-describedby={describedBy}
        className={selectBaseClass}
      >
        <option value="">HH</option>
        {HOURS.map((h) => (
          <option key={h} value={h}>
            {h}h
          </option>
        ))}
      </select>
      <span aria-hidden className="shrink-0 font-mono text-sm text-muted-foreground">
        :
      </span>
      <select
        id={`${id}-min`}
        value={minute}
        disabled={disabled}
        onChange={(event) => handleMinuteChange(event.target.value)}
        aria-label={`${label} — minuto`}
        aria-invalid={invalid ? true : undefined}
        aria-describedby={describedBy}
        className={selectBaseClass}
      >
        <option value="">MM</option>
        {minuteOptions.map((m) => (
          <option key={m} value={m}>
            {m}
          </option>
        ))}
      </select>
    </div>
  );
}
