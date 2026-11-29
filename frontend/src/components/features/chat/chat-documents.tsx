"use client";

import {
  CalendarPlus,
  FileText,
  Image as ImageIcon,
  Loader2,
  Mic,
  Paperclip,
  RefreshCw,
  Square,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, isApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  ChatScope,
  DocumentItem,
  DocumentUploadResponse,
  ScheduleImportProposalResponse,
} from "@/types/api";

import { ChatImportProposal } from "./chat-import-proposal";

const ACCEPTED_EXTENSIONS =
  ".pdf,.txt,.docx,.png,.jpg,.jpeg,.ogg,.mp3,.wav,.webm,.m4a";
const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const MAX_RECORDING_SECONDS = 120;

const AUDIO_CANDIDATES: ReadonlyArray<{ mime: string; ext: string }> = [
  { mime: "audio/webm;codecs=opus", ext: "webm" },
  { mime: "audio/webm", ext: "webm" },
  { mime: "audio/ogg;codecs=opus", ext: "ogg" },
  { mime: "audio/ogg", ext: "ogg" },
  { mime: "audio/mp4", ext: "m4a" },
];

function pickRecordingFormat(): { mime: string; ext: string } {
  if (typeof MediaRecorder === "undefined") {
    return { mime: "audio/webm", ext: "webm" };
  }
  for (const candidate of AUDIO_CANDIDATES) {
    if (MediaRecorder.isTypeSupported(candidate.mime)) {
      return candidate;
    }
  }
  return { mime: "", ext: "webm" };
}

function formatTimer(seconds: number): string {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function buildVoiceFilename(ext: string): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  return `nota_voz_${stamp}.${ext}`;
}

function docIcon(filename: string) {
  const lower = filename.toLowerCase();
  if (/\.(png|jpe?g)$/.test(lower)) return ImageIcon;
  if (/\.(ogg|mp3|wav|webm|m4a)$/.test(lower)) return Mic;
  return FileText;
}

interface ChatDocumentsProps {
  scope: ChatScope;
  onScopeChange: (scope: ChatScope) => void;
  documents: DocumentItem[];
  onUploaded: (result: DocumentUploadResponse) => void;
  onSessionExpired: () => void;
  timeZone?: string;
  disabled?: boolean;
}

export function ChatDocuments({
  scope,
  onScopeChange,
  documents,
  onUploaded,
  onSessionExpired,
  timeZone = "America/Sao_Paulo",
  disabled = false,
}: ChatDocumentsProps) {
  const [uploading, setUploading] = useState(false);
  const [uploadLabel, setUploadLabel] = useState("Processando arquivo…");
  const [extractingFile, setExtractingFile] = useState<string | null>(null);
  const [importProposal, setImportProposal] =
    useState<ScheduleImportProposalResponse | null>(null);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [notice, setNotice] = useState<{
    variant: "success" | "warning" | "destructive";
    text: string;
  } | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const cancelledRef = useRef(false);

  const stopTracks = () => {
    mediaStreamRef.current?.getTracks().forEach((track) => track.stop());
    mediaStreamRef.current = null;
  };

  useEffect(() => {
    return () => {
      cancelledRef.current = true;
      if (
        mediaRecorderRef.current &&
        mediaRecorderRef.current.state !== "inactive"
      ) {
        mediaRecorderRef.current.stop();
      }
      stopTracks();
    };
  }, []);

  useEffect(() => {
    if (!recording) return;
    const interval = window.setInterval(() => {
      setRecordSeconds((current) => {
        const next = current + 1;
        if (next >= MAX_RECORDING_SECONDS) {
          if (
            mediaRecorderRef.current &&
            mediaRecorderRef.current.state === "recording"
          ) {
            mediaRecorderRef.current.stop();
          }
        }
        return next;
      });
    }, 1000);
    return () => window.clearInterval(interval);
  }, [recording]);

  async function uploadFile(file: File, label: string) {
    if (file.size === 0) {
      setNotice({ variant: "warning", text: "O arquivo selecionado está vazio." });
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setNotice({
        variant: "warning",
        text: "O arquivo ultrapassa o limite de 10 MB.",
      });
      return;
    }
    setUploading(true);
    setUploadLabel(label);
    setNotice(null);
    try {
      const result = await api.documents.upload(file);
      onScopeChange("private");
      onUploaded(result);
      setNotice({
        variant: "success",
        text: result.unchanged
          ? `"${result.filename}" já estava salvo em Meus Documentos.`
          : `"${result.filename}" processado e salvo em Meus Documentos (${result.chunks} ${result.chunks === 1 ? "trecho" : "trechos"}).`,
      });
    } catch (error: unknown) {
      if (isApiError(error) && error.kind === "unauthorized") {
        onSessionExpired();
        return;
      }
      setNotice({
        variant: "destructive",
        text: isApiError(error)
          ? error.message
          : "Não foi possível processar o arquivo. Tente novamente.",
      });
    } finally {
      setUploading(false);
    }
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const isAudio = /\.(ogg|mp3|wav|webm|m4a)$/i.test(file.name);
    const isImage = /\.(png|jpe?g)$/i.test(file.name);
    const label = isAudio
      ? "Transcrevendo áudio…"
      : isImage
        ? "Extraindo texto da imagem…"
        : "Processando documento…";
    void uploadFile(file, label);
  }

  async function startRecording() {
    if (recording || uploading || disabled) return;
    setNotice(null);
    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setNotice({
        variant: "warning",
        text: "A gravação direta requer localhost ou conexão segura (HTTPS). Você ainda pode usar “Enviar arquivo” para mandar um áudio, PDF ou imagem.",
      });
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const format = pickRecordingFormat();
      const recorder = format.mime
        ? new MediaRecorder(stream, { mimeType: format.mime })
        : new MediaRecorder(stream);

      mediaStreamRef.current = stream;
      mediaRecorderRef.current = recorder;
      audioChunksRef.current = [];
      cancelledRef.current = false;

      recorder.ondataavailable = (ev: BlobEvent) => {
        if (ev.data.size > 0) {
          audioChunksRef.current.push(ev.data);
        }
      };

      recorder.onstop = () => {
        setRecording(false);
        stopTracks();
        if (cancelledRef.current) {
          audioChunksRef.current = [];
          return;
        }
        const blobType = recorder.mimeType || format.mime || "audio/webm";
        const ext = blobType.includes("ogg")
          ? "ogg"
          : blobType.includes("mp4") || blobType.includes("m4a")
            ? "m4a"
            : format.ext;
        const blob = new Blob(audioChunksRef.current, { type: blobType });
        audioChunksRef.current = [];
        if (blob.size === 0) {
          setNotice({
            variant: "warning",
            text: "Nenhum som foi captado. Tente gravar novamente.",
          });
          return;
        }
        const file = new File([blob], buildVoiceFilename(ext), {
          type: blobType,
        });
        void uploadFile(file, "Transcrevendo sua nota de voz…");
      };

      recorder.start();
      setRecordSeconds(0);
      setRecording(true);
    } catch {
      stopTracks();
      setNotice({
        variant: "warning",
        text: "Permissão de microfone negada ou indisponível. Libere o microfone no navegador ou use “Enviar arquivo”.",
      });
    }
  }

  function stopAndSaveRecording() {
    cancelledRef.current = false;
    if (
      mediaRecorderRef.current &&
      mediaRecorderRef.current.state === "recording"
    ) {
      mediaRecorderRef.current.stop();
    }
  }

  function cancelRecording() {
    cancelledRef.current = true;
    if (
      mediaRecorderRef.current &&
      mediaRecorderRef.current.state !== "inactive"
    ) {
      mediaRecorderRef.current.stop();
    } else {
      stopTracks();
      setRecording(false);
    }
  }

  async function handleExtractSchedule(filename: string) {
    if (busy || extractingFile) return;
    setExtractingFile(filename);
    setNotice(null);
    setImportProposal(null);
    try {
      const proposal = await api.documents.extractSchedule(filename);
      setImportProposal(proposal);
    } catch (error: unknown) {
      if (isApiError(error) && error.kind === "unauthorized") {
        onSessionExpired();
        return;
      }
      setNotice({
        variant: "destructive",
        text: isApiError(error)
          ? error.message
          : "Não foi possível extrair horários deste documento. Tente novamente.",
      });
    } finally {
      setExtractingFile(null);
    }
  }

  const busy = uploading || recording || extractingFile !== null || disabled;

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          role="group"
          aria-label="Base documental consultada no chat"
          className="inline-flex rounded-lg border bg-secondary p-0.5"
        >
          <button
            type="button"
            onClick={() => onScopeChange("demo")}
            aria-pressed={scope === "demo"}
            className={cn(
              "min-h-10 rounded-md px-3 text-xs font-medium transition-colors",
              scope === "demo"
                ? "bg-card text-foreground shadow-xs"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            Acervo Demo
          </button>
          <button
            type="button"
            onClick={() => onScopeChange("private")}
            aria-pressed={scope === "private"}
            className={cn(
              "min-h-10 rounded-md px-3 text-xs font-medium transition-colors",
              scope === "private"
                ? "bg-card text-foreground shadow-xs"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            Meus Documentos ({documents.length})
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <input
            ref={fileInputRef}
            type="file"
            accept={ACCEPTED_EXTENSIONS}
            onChange={handleFileChange}
            className="sr-only"
            aria-label="Enviar PDF, imagem, texto ou áudio"
          />
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() => fileInputRef.current?.click()}
            title="Enviar PDF, imagem (grade/print), texto, DOCX ou áudio"
          >
            <Paperclip aria-hidden className="size-3.5" />
            Enviar arquivo
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() => void startRecording()}
            title="Gravar nota de voz diretamente pelo microfone"
          >
            <Mic aria-hidden className="size-3.5" />
            Gravar áudio
          </Button>
        </div>
      </div>

      {recording && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-destructive bg-destructive-subtle px-3 py-2 text-xs text-destructive-subtle-foreground"
        >
          <div className="flex items-center gap-2 font-medium">
            <span className="size-2.5 animate-pulse rounded-full bg-destructive" />
            <span>Gravando nota de voz…</span>
            <time className="font-mono">{formatTimer(recordSeconds)}</time>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="destructive"
              onClick={stopAndSaveRecording}
            >
              <Square aria-hidden className="size-3" />
              Parar e salvar
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={cancelRecording}
              aria-label="Cancelar gravação"
            >
              <X aria-hidden className="size-3.5" />
              Cancelar
            </Button>
          </div>
        </div>
      )}

      {uploading && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border bg-muted/50 px-3 py-2 text-xs text-muted-foreground"
        >
          <Loader2 aria-hidden className="size-3.5 animate-spin text-primary" />
          <span>{uploadLabel}</span>
        </div>
      )}

      {notice && (
        <Alert variant={notice.variant}>
          <AlertDescription className="text-xs">{notice.text}</AlertDescription>
        </Alert>
      )}

      {scope === "private" && (
        <div className="space-y-1.5 rounded-lg border bg-muted/30 px-2.5 py-1.5 text-xs sm:space-y-2 sm:px-3 sm:py-2">
          <div className="flex items-center gap-1.5 text-muted-foreground">
            <RefreshCw aria-hidden className="size-3 shrink-0 text-primary" />
            <span>
              Agenda sincronizada automaticamente nas buscas deste modo.
            </span>
          </div>
          {documents.length > 0 ? (
            <div className="space-y-1.5">
              <span className="block font-medium text-muted-foreground">
                Seus arquivos na sessão:
              </span>
              <div className="flex flex-wrap items-center gap-2">
                {documents.map((doc) => {
                  const Icon = docIcon(doc.filename);
                  const isExtracting = extractingFile === doc.filename;
                  return (
                    <div
                      key={doc.filename}
                      className="inline-flex max-w-full flex-wrap items-center gap-1 rounded-md border bg-card px-2 py-1"
                    >
                      <Badge
                        variant="secondary"
                        className="max-w-full gap-1 truncate"
                      >
                        <Icon aria-hidden className="size-3 shrink-0" />
                        <span className="truncate">{doc.filename}</span>
                      </Badge>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        disabled={busy}
                        onClick={() => void handleExtractSchedule(doc.filename)}
                        className="h-7 gap-1 px-2 text-xs"
                        title={`Extrair horários ou ajustes de ${doc.filename} para a Agenda (com confirmação)`}
                      >
                        {isExtracting ? (
                          <Loader2 aria-hidden className="size-3 animate-spin" />
                        ) : (
                          <CalendarPlus aria-hidden className="size-3" />
                        )}
                        {isExtracting ? "Extraindo…" : "Extrair para agenda"}
                      </Button>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : (
            <p className="hidden text-muted-foreground sm:block">
              Nenhum documento enviado ainda. Use <strong>Enviar arquivo</strong>{" "}
              (PDF, print de grade, TXT, DOCX ou áudio) ou{" "}
              <strong>Gravar áudio</strong> para conversar sobre seus próprios
              materiais e extrair horários para a agenda.
            </p>
          )}
        </div>
      )}

      {scope === "private" && importProposal && (
        <ChatImportProposal
          key={
            importProposal.proposal_id ??
            `${importProposal.filename}-${importProposal.status}`
          }
          proposal={importProposal}
          timeZone={timeZone}
          onSessionExpired={onSessionExpired}
          onDismiss={() => setImportProposal(null)}
        />
      )}
    </div>
  );
}
