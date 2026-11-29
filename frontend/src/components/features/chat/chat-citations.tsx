"use client";

import { Calendar, FileText, Image as ImageIcon, Mic } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type { CitationItem } from "@/types/api";

function humanSourceTitle(item: CitationItem): string {
  const lower = item.source.toLowerCase();
  if (lower === "minha_agenda_vezo.txt") {
    return "Minha Agenda";
  }
  const voiceMatch = item.source.match(/^nota_voz_\d{8}_(\d{2})(\d{2})\d{2}\./i);
  if (voiceMatch) {
    return `Nota de voz (${voiceMatch[1]}:${voiceMatch[2]})`;
  }
  return item.title || item.source;
}

function humanModality(item: CitationItem) {
  const lower = item.source.toLowerCase();
  if (lower === "minha_agenda_vezo.txt") {
    return {
      shortLabel: "Agenda sincronizada",
      detailLabel: "Espelho automático da sua Agenda",
      Icon: Calendar,
    };
  }
  if (item.task_type === "audio") {
    return {
      shortLabel: "Áudio",
      detailLabel: "Transcrição de áudio",
      Icon: Mic,
    };
  }
  if (item.task_type === "ocr") {
    return {
      shortLabel: "Imagem (OCR)",
      detailLabel: "Texto extraído de imagem",
      Icon: ImageIcon,
    };
  }
  if (lower.endsWith(".pdf")) {
    return {
      shortLabel: "PDF",
      detailLabel: "Documento PDF",
      Icon: FileText,
    };
  }
  return {
    shortLabel: "Texto",
    detailLabel: "Documento de texto",
    Icon: FileText,
  };
}

function humanLocator(pageOrTime: string | null): string | null {
  if (!pageOrTime) return null;
  const trimmed = pageOrTime.trim();
  if (!trimmed || trimmed === "documento" || trimmed === "imagem") return null;
  return trimmed;
}

export function formatCitationRef(sourceId: string, fallbackIndex: number): string {
  const match = sourceId.match(/^C(\d+)$/i);
  const num = match ? Number(match[1]) : fallbackIndex + 1;
  return `Fonte ${num}`;
}

export function ChatCitations({ citations }: { citations: CitationItem[] }) {
  const [selected, setSelected] = useState<{ item: CitationItem; refLabel: string } | null>(
    null,
  );
  if (citations.length === 0) return null;

  return (
    <>
      <div className="space-y-1.5" aria-label="Fontes consultadas">
        <p className="px-1 text-xs text-muted-foreground">
          Fontes consultadas (clique para ver o trecho original):
        </p>
        <div className="flex flex-wrap gap-2">
          {citations.map((citation, index) => {
            const { shortLabel, Icon } = humanModality(citation);
            const refLabel = formatCitationRef(citation.source_id, index);
            const title = humanSourceTitle(citation);
            const locator = humanLocator(citation.page_or_time);
            return (
              <Button
                type="button"
                variant="outline"
                size="sm"
                key={`${citation.source_id}-${citation.source}-${index}`}
                onClick={() => setSelected({ item: citation, refLabel })}
                className="h-auto min-h-10 max-w-full whitespace-normal break-words border-accent bg-accent/40 px-2.5 py-1.5 text-left text-accent-foreground"
                aria-label={`Ver trecho da ${refLabel}: ${title}`}
              >
                <Icon aria-hidden className="size-3.5 shrink-0" />
                <span className="font-medium">
                  {refLabel} · {title}
                </span>
                <span className="text-xs opacity-75">
                  ({shortLabel}
                  {locator ? ` · ${locator}` : ""})
                </span>
              </Button>
            );
          })}
        </div>
      </div>
      <Dialog
        open={selected !== null}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
      >
        <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="break-words">
              {selected ? humanSourceTitle(selected.item) : ""}
            </DialogTitle>
            <DialogDescription>
              Trecho literal utilizado para fundamentar a resposta.
            </DialogDescription>
          </DialogHeader>
          {selected ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="outline">{selected.refLabel}</Badge>
                <Badge variant="secondary">
                  {humanModality(selected.item).detailLabel}
                </Badge>
                {humanLocator(selected.item.page_or_time) && (
                  <Badge variant="outline">
                    {humanLocator(selected.item.page_or_time)}
                  </Badge>
                )}
                <span className="text-xs text-muted-foreground">
                  Relevância: {Math.round(Math.max(0, Math.min(1, selected.item.score)) * 100)}%
                </span>
              </div>
              <blockquote className="max-h-[50dvh] overflow-auto whitespace-pre-wrap break-words border-l-4 border-primary bg-muted p-3 text-sm leading-relaxed">
                {selected.item.text}
              </blockquote>
            </div>
          ) : null}
        </DialogContent>
      </Dialog>
    </>
  );
}
