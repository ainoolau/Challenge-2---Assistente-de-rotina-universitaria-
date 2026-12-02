"use client";

import {
  CalendarPlus,
  FileText,
  FolderOpen,
  Image as ImageIcon,
  Loader2,
  Mic,
  Paperclip,
  RefreshCw,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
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

const MAX_BYTES_BY_EXT: Record<string, number> = {
  ".txt": 1 * 1024 * 1024,
  ".docx": 3 * 1024 * 1024,
  ".pdf": 4 * 1024 * 1024,
  ".png": 4 * 1024 * 1024,
  ".jpg": 4 * 1024 * 1024,
  ".jpeg": 4 * 1024 * 1024,
  ".ogg": 4 * 1024 * 1024,
  ".mp3": 4 * 1024 * 1024,
  ".wav": 4 * 1024 * 1024,
  ".webm": 4 * 1024 * 1024,
  ".m4a": 4 * 1024 * 1024,
};

const MAX_PRIVATE_DOCUMENTS = 10;
const MIN_RECORDING_SECONDS = 1;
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

function getFileExtension(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot >= 0 ? filename.slice(dot).toLowerCase() : "";
}

function formatLimitMB(bytes: number): string {
  const mb = bytes / (1024 * 1024);
  return Number.isInteger(mb) ? `${mb} MB` : `${mb.toFixed(1)} MB`;
}

interface ChatDocumentsProps {
  scope: ChatScope;
  onScopeChange: (scope: ChatScope) => void;
  documents: DocumentItem[];
  onUploaded: (result?: DocumentUploadResponse) => void;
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
  const [removingFile, setRemovingFile] = useState<string | null>(null);
  const [filesSheetOpen, setFilesSheetOpen] = useState(false);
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
  const audioContextRef = useRef<AudioContext | null>(null);
  const monitorIntervalRef = useRef<number | null>(null);
  const maxAudioPeakRef = useRef(0);
  const audioMonitorReadyRef = useRef(false);
  const recordStartedAtRef = useRef(0);
  const audioChunksRef = useRef<Blob[]>([]);
  const cancelledRef = useRef(false);

  const stopAudioMonitor = useCallback(() => {
    if (monitorIntervalRef.current !== null) {
      window.clearInterval(monitorIntervalRef.current);
      monitorIntervalRef.current = null;
    }
    if (audioContextRef.current) {
      void audioContextRef.current.close().catch(() => {});
      audioContextRef.current = null;
    }
  }, []);

  const stopTracks = useCallback(() => {
    stopAudioMonitor();
    mediaStreamRef.current?.getTracks().forEach((track) => track.stop());
    mediaStreamRef.current = null;
  }, [stopAudioMonitor]);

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
  }, [stopTracks]);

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
    const ext = getFileExtension(file.name);
    const maxBytes = MAX_BYTES_BY_EXT[ext];
    if (!maxBytes) {
      setNotice({
        variant: "warning",
        text: "Formato não suportado. Envie PDF, DOCX, TXT, imagem (PNG/JPG) ou áudio (MP3/OGG/WAV/M4A/WEBM).",
      });
      return;
    }
    if (file.size === 0) {
      setNotice({ variant: "warning", text: "O arquivo selecionado está vazio." });
      return;
    }
    if (file.size > maxBytes) {
      setNotice({
        variant: "warning",
        text: `Este arquivo ultrapassa o limite de ${formatLimitMB(maxBytes)} para ${ext.toUpperCase()}. Envie uma versão menor ou apenas as páginas necessárias.`,
      });
      return;
    }
    const alreadyExists = documents.some((doc) => doc.filename === file.name);
    if (!alreadyExists && documents.length >= MAX_PRIVATE_DOCUMENTS) {
      setNotice({
        variant: "warning",
        text: `Limite de ${MAX_PRIVATE_DOCUMENTS} arquivos na sessão atingido. Remova um arquivo antigo em Meus Arquivos para enviar outro.`,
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
          ? `"${result.filename}" já estava salvo em Meus Arquivos.`
          : `"${result.filename}" processado e salvo em Meus Arquivos (${result.chunks} ${result.chunks === 1 ? "trecho" : "trechos"}).`,
      });
    } catch (error: unknown) {
      if (isApiError(error) && (error.kind === "unauthorized" || error.kind === "forbidden")) {
        onSessionExpired();
        return;
      }
      setNotice({
        variant: isApiError(error) && error.kind === "validation" ? "warning" : "destructive",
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
        ? "Verificando e extraindo texto da imagem…"
        : "Processando documento…";
    void uploadFile(file, label);
  }

  async function startRecording() {
    if (recording || uploading || disabled) return;
    setNotice(null);
    if (documents.length >= MAX_PRIVATE_DOCUMENTS) {
      setNotice({
        variant: "warning",
        text: `Limite de ${MAX_PRIVATE_DOCUMENTS} arquivos na sessão atingido. Remova um arquivo antigo em Meus Arquivos antes de gravar.`,
      });
      return;
    }
    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setNotice({
        variant: "warning",
        text: "A gravação direta requer conexão segura (HTTPS). Você ainda pode usar “Enviar” para mandar um áudio, PDF ou imagem.",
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
      maxAudioPeakRef.current = 0;
      audioMonitorReadyRef.current = false;
      recordStartedAtRef.current = Date.now();

      // Monitor discreto de amplitude para detectar microfone mudo antes do upload.
      try {
        const AudioCtx =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
        if (AudioCtx) {
          const ctx = new AudioCtx();
          const source = ctx.createMediaStreamSource(stream);
          const analyser = ctx.createAnalyser();
          analyser.fftSize = 1024;
          source.connect(analyser);
          const data = new Float32Array(analyser.fftSize);
          audioContextRef.current = ctx;
          audioMonitorReadyRef.current = true;
          monitorIntervalRef.current = window.setInterval(() => {
            analyser.getFloatTimeDomainData(data);
            for (let i = 0; i < data.length; i += 1) {
              const amp = Math.abs(data[i] ?? 0);
              if (amp > maxAudioPeakRef.current) {
                maxAudioPeakRef.current = amp;
              }
            }
          }, 120);
        }
      } catch {
        audioMonitorReadyRef.current = false;
      }

      recorder.ondataavailable = (ev: BlobEvent) => {
        if (ev.data.size > 0) {
          audioChunksRef.current.push(ev.data);
        }
      };

      recorder.onstop = () => {
        const elapsedSeconds = (Date.now() - recordStartedAtRef.current) / 1000;
        const observedPeak = maxAudioPeakRef.current;
        const monitorReady = audioMonitorReadyRef.current;
        setRecording(false);
        stopTracks();
        if (cancelledRef.current) {
          audioChunksRef.current = [];
          return;
        }
        if (elapsedSeconds < MIN_RECORDING_SECONDS) {
          audioChunksRef.current = [];
          setNotice({
            variant: "warning",
            text: "A gravação foi curta demais (menos de 1 segundo). Fale perto do microfone e tente novamente.",
          });
          return;
        }
        if (monitorReady && observedPeak < 0.012) {
          audioChunksRef.current = [];
          setNotice({
            variant: "warning",
            text: "Não identificamos fala clara neste áudio. Verifique o microfone e grave novamente em local silencioso.",
          });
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
        text: "Permissão de microfone negada ou indisponível. Libere o microfone no navegador ou use “Enviar”.",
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
      setFilesSheetOpen(false);
      setImportProposal(proposal);
    } catch (error: unknown) {
      if (isApiError(error) && (error.kind === "unauthorized" || error.kind === "forbidden")) {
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

  async function handleRemoveDocument(filename: string) {
    if (busy || removingFile) return;
    setRemovingFile(filename);
    setNotice(null);
    try {
      const res = await api.documents.remove(filename);
      if (importProposal?.filename === filename) {
        setImportProposal(null);
      }
      onUploaded();
      setNotice({
        variant: "success",
        text: res.message,
      });
    } catch (error: unknown) {
      if (isApiError(error) && (error.kind === "unauthorized" || error.kind === "forbidden")) {
        onSessionExpired();
        return;
      }
      setNotice({
        variant: "destructive",
        text: isApiError(error)
          ? error.message
          : "Não foi possível remover o arquivo agora. Tente novamente.",
      });
    } finally {
      setRemovingFile(null);
    }
  }

  const busy =
    uploading ||
    recording ||
    extractingFile !== null ||
    removingFile !== null ||
    disabled;

  return (
    <div className="shrink-0 space-y-2">
      {/* Barra compacta superior: não cresce com o número de arquivos (zero corte no mobile). */}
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
              "min-h-11 rounded-md px-3 text-xs font-medium transition-colors",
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
              "min-h-11 rounded-md px-3 text-xs font-medium transition-colors",
              scope === "private"
                ? "bg-card text-foreground shadow-xs"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            Meus Arquivos ({documents.length})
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
            className="min-h-11 px-3"
            onClick={() => fileInputRef.current?.click()}
            title="Enviar PDF, print de grade, DOCX, TXT ou áudio (até 4 MB)"
          >
            <Paperclip aria-hidden className="size-4" />
            <span className="hidden sm:inline">Enviar arquivo</span>
            <span className="sm:hidden">Enviar</span>
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy}
            className="min-h-11 px-3"
            onClick={() => void startRecording()}
            title="Gravar nota de voz diretamente pelo microfone (até 2 min)"
          >
            <Mic aria-hidden className="size-4" />
            <span className="hidden sm:inline">Gravar áudio</span>
            <span className="sm:hidden">Áudio</span>
          </Button>
          <Button
            type="button"
            size="sm"
            variant={documents.length > 0 ? "secondary" : "ghost"}
            disabled={recording}
            className="min-h-11 px-3"
            onClick={() => setFilesSheetOpen(true)}
            aria-label={`Gerenciar Meus Arquivos (${documents.length} de ${MAX_PRIVATE_DOCUMENTS})`}
          >
            <FolderOpen aria-hidden className="size-4" />
            <span>
              Arquivos ({documents.length}/{MAX_PRIVATE_DOCUMENTS})
            </span>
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
            <span>Gravando nota de voz (máx. 2 min)…</span>
            <time className="font-mono">{formatTimer(recordSeconds)}</time>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="destructive"
              className="min-h-11"
              onClick={stopAndSaveRecording}
            >
              <Square aria-hidden className="size-3.5" />
              Parar e salvar
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="min-h-11"
              onClick={cancelRecording}
              aria-label="Cancelar gravação"
            >
              <X aria-hidden className="size-4" />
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
          <AlertDescription className="flex items-start justify-between gap-2 text-xs">
            <span>{notice.text}</span>
            <button
              type="button"
              onClick={() => setNotice(null)}
              aria-label="Fechar aviso"
              className="shrink-0 rounded p-1 hover:bg-muted"
            >
              <X aria-hidden className="size-3.5" />
            </button>
          </AlertDescription>
        </Alert>
      )}

      {scope === "private" && (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <RefreshCw aria-hidden className="size-3 shrink-0 text-primary" />
          <span>
            {documents.length > 0
              ? `Agenda sincronizada + ${documents.length} ${documents.length === 1 ? "arquivo pronto" : "arquivos prontos"} para consulta e extração.`
              : "Agenda sincronizada. Envie um PDF, print de grade ou nota de voz em Enviar/Áudio (até 4 MB)."}
          </span>
        </p>
      )}

      {/* Modal dedicado para gerenciar Meus Arquivos (Extrair / Remover) sem bloquear o chat */}
      <Dialog open={filesSheetOpen} onOpenChange={setFilesSheetOpen}>
        <DialogContent className="flex max-h-[85dvh] flex-col overflow-hidden sm:max-w-xl">
          <DialogHeader className="shrink-0 border-b pb-3">
            <DialogTitle>
              Meus Arquivos ({documents.length} de {MAX_PRIVATE_DOCUMENTS})
            </DialogTitle>
            <DialogDescription>
              PDF, DOCX, TXT, imagem com texto legível ou áudio falado · até 4 MB (TXT 1 MB, DOCX
              3 MB) · PDF máx. 25 páginas · áudio máx. 2 min.
            </DialogDescription>
          </DialogHeader>

          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto pt-1 pr-1">
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-11 flex-1"
                disabled={busy}
                onClick={() => fileInputRef.current?.click()}
              >
                <Paperclip aria-hidden className="size-4" />
                Enviar arquivo
              </Button>
              <Button
                type="button"
                variant="outline"
                className="min-h-11 flex-1"
                disabled={busy}
                onClick={() => {
                  setFilesSheetOpen(false);
                  void startRecording();
                }}
              >
                <Mic aria-hidden className="size-4" />
                Gravar áudio
              </Button>
            </div>

            {documents.length === 0 ? (
              <div className="rounded-lg border border-dashed p-5 text-center text-sm text-muted-foreground">
                Nenhum arquivo enviado nesta sessão. Envie um edital, grade horária, print de aviso
                ou áudio para consultar no chat ou extrair compromissos para a agenda.
              </div>
            ) : (
              <ul className="space-y-2" aria-label="Lista de arquivos enviados">
                {documents.map((doc) => {
                  const Icon = docIcon(doc.filename);
                  const isExtracting = extractingFile === doc.filename;
                  const isRemoving = removingFile === doc.filename;
                  return (
                    <li
                      key={doc.filename}
                      className="flex flex-col gap-2 rounded-lg border bg-card p-3 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <Badge variant="secondary" className="max-w-full gap-1.5 truncate py-1">
                          <Icon aria-hidden className="size-3.5 shrink-0" />
                          <span className="truncate">{doc.filename}</span>
                        </Badge>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={busy}
                          onClick={() => void handleExtractSchedule(doc.filename)}
                          className="min-h-11 flex-1 gap-1.5 sm:flex-none"
                        >
                          {isExtracting ? (
                            <Loader2 aria-hidden className="size-4 animate-spin" />
                          ) : (
                            <CalendarPlus aria-hidden className="size-4" />
                          )}
                          {isExtracting ? "Extraindo…" : "Extrair para agenda"}
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          disabled={busy}
                          onClick={() => void handleRemoveDocument(doc.filename)}
                          aria-label={`Remover ${doc.filename}`}
                          className="min-h-11 text-destructive-subtle-foreground hover:bg-destructive-subtle"
                        >
                          {isRemoving ? (
                            <Loader2 aria-hidden className="size-4 animate-spin" />
                          ) : (
                            <Trash2 aria-hidden className="size-4" />
                          )}
                          Remover
                        </Button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </DialogContent>
      </Dialog>

      {/* Modal rolável para revisão de proposta extraída de arquivo (nunca corta no mobile) */}
      <Dialog
        open={importProposal !== null}
        onOpenChange={(open) => {
          if (!open) setImportProposal(null);
        }}
      >
        <DialogContent className="flex max-h-[90dvh] flex-col overflow-hidden sm:max-w-xl">
          <DialogHeader className="shrink-0">
            <DialogTitle>Revisar sugestão para sua agenda</DialogTitle>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto pr-1">
            {importProposal ? (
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
            ) : null}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
