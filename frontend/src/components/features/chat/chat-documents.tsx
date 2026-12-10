"use client";

import {
  CalendarPlus,
  FileText,
  FolderOpen,
  Image as ImageIcon,
  Loader2,
  Mic,
  Paperclip,
  Square,
  Trash2,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ChangeEvent,
} from "react";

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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, isApiError } from "@/lib/api";
import {
  ACCEPTED_EXTENSIONS,
  MAX_PRIVATE_DOCUMENTS,
  isAudioFile,
  isImageFile,
  validateUploadFile,
} from "@/lib/file-validation";
import { cn } from "@/lib/utils";
import type {
  ChatScope,
  DocumentItem,
  DocumentUploadResponse,
  ScheduleImportProposalResponse,
} from "@/types/api";

import { ChatImportProposal } from "./chat-import-proposal";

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
  if (isImageFile(filename)) return ImageIcon;
  if (isAudioFile(filename)) return Mic;
  return FileText;
}

export interface DocumentNotice {
  variant: "success" | "warning" | "destructive";
  text: string;
}

export interface UseChatDocumentsOptions {
  onScopeChange: (scope: ChatScope) => void;
  documents: DocumentItem[];
  onUploaded: (result?: DocumentUploadResponse) => void;
  onSessionExpired: () => void;
  disabled?: boolean;
}

export interface ChatDocumentsController {
  fileInputId: string;
  uploading: boolean;
  uploadLabel: string;
  extractingFile: string | null;
  removingFile: string | null;
  filesSheetOpen: boolean;
  setFilesSheetOpen: (open: boolean) => void;
  importProposal: ScheduleImportProposalResponse | null;
  setImportProposal: (proposal: ScheduleImportProposalResponse | null) => void;
  recording: boolean;
  recordSeconds: number;
  notice: DocumentNotice | null;
  busy: boolean;
  openFilePicker: () => void;
  handleFileChange: (event: ChangeEvent<HTMLInputElement>) => void;
  startRecording: () => Promise<void>;
  stopAndSaveRecording: () => void;
  cancelRecording: () => void;
  extractSchedule: (filename: string, userInstruction?: string) => Promise<boolean>;
  extractInstruction: string;
  setExtractInstruction: (value: string) => void;
  removeDocument: (filename: string) => Promise<void>;
  openManager: () => void;
  dismissNotice: () => void;
}

export function useChatDocuments({
  onScopeChange,
  documents,
  onUploaded,
  onSessionExpired,
  disabled = false,
}: UseChatDocumentsOptions): ChatDocumentsController {
  const [uploading, setUploading] = useState(false);
  const [uploadLabel, setUploadLabel] = useState("Processando arquivo…");
  const [extractingFile, setExtractingFile] = useState<string | null>(null);
  const [extractInstruction, setExtractInstruction] = useState("");
  const [removingFile, setRemovingFile] = useState<string | null>(null);
  const [filesSheetOpen, setFilesSheetOpen] = useState(false);
  const [importProposal, setImportProposal] =
    useState<ScheduleImportProposalResponse | null>(null);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [notice, setNotice] = useState<DocumentNotice | null>(null);

  const fileInputId = useId();
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const monitorIntervalRef = useRef<number | null>(null);
  const maxAudioPeakRef = useRef(0);
  const audioMonitorReadyRef = useRef(false);
  const recordStartedAtRef = useRef(0);
  const audioChunksRef = useRef<Blob[]>([]);
  const cancelledRef = useRef(false);

  const busy =
    uploading ||
    recording ||
    extractingFile !== null ||
    removingFile !== null ||
    disabled;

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

  const uploadFile = useCallback(
    async (file: File, label: string) => {
      const validation = validateUploadFile(file, {
        existingFilenames: documents.map((doc) => doc.filename),
        maxFiles: MAX_PRIVATE_DOCUMENTS,
      });
      if (!validation.ok) {
        setNotice({ variant: "warning", text: validation.message });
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
            ? `“${result.filename}” já estava salvo em Meus Arquivos.`
            : `“${result.filename}” salvo em Meus Arquivos (${result.chunks} ${result.chunks === 1 ? "trecho" : "trechos"}).`,
        });
      } catch (error: unknown) {
        if (
          isApiError(error) &&
          (error.kind === "unauthorized" || error.kind === "forbidden")
        ) {
          onSessionExpired();
          return;
        }
        setNotice({
          variant:
            isApiError(error) && error.kind === "validation"
              ? "warning"
              : "destructive",
          text: isApiError(error)
            ? error.message
            : "Não foi possível processar o arquivo. Tente novamente.",
        });
      } finally {
        setUploading(false);
      }
    },
    [documents, onScopeChange, onSessionExpired, onUploaded],
  );

  const handleFileChange = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (!file) return;
      const label = isAudioFile(file.name)
        ? "Transcrevendo áudio…"
        : isImageFile(file.name)
          ? "Verificando e extraindo texto da imagem…"
          : "Processando documento…";
      void uploadFile(file, label);
    },
    [uploadFile],
  );

  const startRecording = useCallback(async () => {
    if (recording || uploading || disabled) return;
    setNotice(null);
    if (documents.length >= MAX_PRIVATE_DOCUMENTS) {
      setNotice({
        variant: "warning",
        text: `Limite de ${MAX_PRIVATE_DOCUMENTS} arquivos na sessão atingido. Remova um arquivo antigo em Gerenciar antes de gravar.`,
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
        text: "A gravação direta requer conexão segura (HTTPS). Você ainda pode anexar um áudio, PDF ou imagem pelo ícone de clipe.",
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
          (window as unknown as { webkitAudioContext?: typeof AudioContext })
            .webkitAudioContext;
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
        text: "Permissão de microfone negada ou indisponível. Libere o microfone no navegador ou anexe um arquivo de áudio.",
      });
    }
  }, [disabled, documents.length, recording, stopTracks, uploadFile, uploading]);

  const stopAndSaveRecording = useCallback(() => {
    cancelledRef.current = false;
    if (
      mediaRecorderRef.current &&
      mediaRecorderRef.current.state === "recording"
    ) {
      mediaRecorderRef.current.stop();
    }
  }, []);

  const cancelRecording = useCallback(() => {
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
  }, [stopTracks]);

  const extractSchedule = useCallback(
    async (filename: string, userInstruction?: string): Promise<boolean> => {
      if (busy || extractingFile) return false;
      setExtractingFile(filename);
      setNotice(null);
      setImportProposal(null);
      try {
        const effectiveInstruction = (userInstruction ?? extractInstruction).trim();
        const proposal = await api.documents.extractSchedule(
          filename,
          effectiveInstruction || undefined,
        );
        setFilesSheetOpen(false);
        setImportProposal(proposal);
        return true;
      } catch (error: unknown) {
        if (
          isApiError(error) &&
          (error.kind === "unauthorized" || error.kind === "forbidden")
        ) {
          onSessionExpired();
          return false;
        }
        setNotice({
          variant: "destructive",
          text: isApiError(error)
            ? error.message
            : "Não foi possível extrair horários deste documento. Tente novamente.",
        });
        return false;
      } finally {
        setExtractingFile(null);
      }
    },
    [busy, extractInstruction, extractingFile, onSessionExpired],
  );

  const removeDocument = useCallback(
    async (filename: string) => {
      if (busy || removingFile) return;
      setRemovingFile(filename);
      setNotice(null);
      try {
        const res = await api.documents.remove(filename);
        setImportProposal((current) =>
          current?.filename === filename ? null : current,
        );
        onUploaded();
        setNotice({
          variant: "success",
          text: res.message,
        });
      } catch (error: unknown) {
        if (
          isApiError(error) &&
          (error.kind === "unauthorized" || error.kind === "forbidden")
        ) {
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
    },
    [busy, onSessionExpired, onUploaded, removingFile],
  );

  const openFilePicker = useCallback(() => {
    const input = document.getElementById(fileInputId);
    if (input instanceof HTMLInputElement) {
      input.click();
    }
  }, [fileInputId]);

  const openManager = useCallback(() => {
    setFilesSheetOpen(true);
  }, []);

  const dismissNotice = useCallback(() => {
    setNotice(null);
  }, []);

  return {
    fileInputId,
    uploading,
    uploadLabel,
    extractingFile,
    removingFile,
    filesSheetOpen,
    setFilesSheetOpen,
    importProposal,
    setImportProposal,
    recording,
    recordSeconds,
    notice,
    busy,
    openFilePicker,
    handleFileChange,
    startRecording,
    stopAndSaveRecording,
    cancelRecording,
    extractSchedule,
    extractInstruction,
    setExtractInstruction,
    removeDocument,
    openManager,
    dismissNotice,
  };
}

interface ChatDocumentsProps {
  scope: ChatScope;
  onScopeChange: (scope: ChatScope) => void;
  documents: DocumentItem[];
  controller: ChatDocumentsController;
  onSessionExpired: () => void;
  timeZone?: string;
}

/**
 * Barra superior compacta do chat em 1 única linha (`Acervo Demo | Meus Arquivos (N)` + `Gerenciar`)
 * e modais de gerenciamento e revisão de extração de agenda.
 */
export function ChatDocuments({
  scope,
  onScopeChange,
  documents,
  controller,
  onSessionExpired,
  timeZone = "America/Sao_Paulo",
}: ChatDocumentsProps) {
  return (
    <div className="shrink-0">
      <input
        id={controller.fileInputId}
        type="file"
        accept={ACCEPTED_EXTENSIONS}
        onChange={controller.handleFileChange}
        className="sr-only"
        aria-label="Enviar PDF, imagem, texto ou áudio"
      />

      <div className="flex items-center justify-between gap-2">
        <div
          role="group"
          aria-label="Base documental consultada no chat"
          className="inline-flex min-w-0 rounded-lg border bg-secondary p-0.5"
        >
          <button
            type="button"
            onClick={() => onScopeChange("demo")}
            aria-pressed={scope === "demo"}
            className={cn(
              "min-h-11 rounded-md px-2.5 text-xs font-medium whitespace-nowrap transition-colors sm:px-3",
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
              "min-h-11 rounded-md px-2.5 text-xs font-medium whitespace-nowrap transition-colors sm:px-3",
              scope === "private"
                ? "bg-card text-foreground shadow-xs"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            Meus Arquivos (<span className="tabular-nums">{documents.length}</span>)
          </button>
        </div>

        <Button
          type="button"
          size="sm"
          variant={documents.length > 0 ? "secondary" : "ghost"}
          disabled={controller.recording}
          className="min-h-11 shrink-0 px-2.5 text-xs sm:px-3"
          onClick={controller.openManager}
          aria-label={`Gerenciar Meus Arquivos (${documents.length} de ${MAX_PRIVATE_DOCUMENTS})`}
        >
          <FolderOpen aria-hidden className="size-4" />
          <span>Gerenciar</span>
        </Button>
      </div>

      {/* Modal dedicado para gerenciar Meus Arquivos (Extrair / Remover) sem bloquear o chat */}
      <Dialog
        open={controller.filesSheetOpen}
        onOpenChange={controller.setFilesSheetOpen}
      >
        <DialogContent className="flex max-h-[85dvh] flex-col overflow-hidden overscroll-contain sm:max-w-xl">
          <DialogHeader className="shrink-0 border-b pb-3">
            <DialogTitle className="tabular-nums">
              Meus Arquivos ({documents.length} de {MAX_PRIVATE_DOCUMENTS})
            </DialogTitle>
            <DialogDescription>
              PDF, DOCX, TXT, imagem com texto legível ou áudio falado · até 4&nbsp;MB (TXT
              1&nbsp;MB, DOCX 3&nbsp;MB) · PDF máx. 25 páginas · áudio máx. 2&nbsp;min.
            </DialogDescription>
          </DialogHeader>

          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain pt-1 pr-1">
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-11 flex-1"
                disabled={controller.busy}
                onClick={controller.openFilePicker}
              >
                <Paperclip aria-hidden className="size-4" />
                Enviar arquivo
              </Button>
              <Button
                type="button"
                variant="outline"
                className="min-h-11 flex-1"
                disabled={controller.busy}
                onClick={() => {
                  controller.setFilesSheetOpen(false);
                  void controller.startRecording();
                }}
              >
                <Mic aria-hidden className="size-4" />
                Gravar áudio
              </Button>
            </div>

            {controller.uploading && (
              <div
                role="status"
                className="flex items-center gap-2 rounded-lg border bg-muted/50 px-3 py-2 text-xs text-muted-foreground"
              >
                <Loader2
                  aria-hidden
                  className="size-3.5 animate-spin text-primary motion-reduce:animate-none"
                />
                <span>{controller.uploadLabel}</span>
              </div>
            )}

            {controller.notice && (
              <Alert variant={controller.notice.variant}>
                <AlertDescription className="flex items-start justify-between gap-2 text-xs">
                  <span>{controller.notice.text}</span>
                  <button
                    type="button"
                    onClick={controller.dismissNotice}
                    aria-label="Fechar aviso"
                    className="inline-flex size-8 shrink-0 items-center justify-center rounded hover:bg-muted pointer-coarse:size-11"
                  >
                    <X aria-hidden className="size-3.5" />
                  </button>
                </AlertDescription>
              </Alert>
            )}

            {documents.length === 0 ? (
              <div className="rounded-lg border border-dashed p-5 text-center text-sm text-muted-foreground">
                Nenhum arquivo enviado nesta sessão. Envie um edital, grade horária, print de aviso
                ou áudio para consultar no chat ou extrair compromissos para a agenda.
              </div>
            ) : (
              <div className="space-y-3">
                <div className="space-y-1.5 rounded-lg border bg-muted/30 p-3">
                  <Label
                    htmlFor={`${controller.fileInputId}-extract-hint`}
                    className="text-xs font-medium"
                  >
                    Filtro / instrução para extração (opcional)
                  </Label>
                  <Input
                    id={`${controller.fileInputId}-extract-hint`}
                    value={controller.extractInstruction}
                    onChange={(e) => controller.setExtractInstruction(e.target.value)}
                    maxLength={600}
                    placeholder="Ex.: Eu sou a Maria; manhã 07h–13h, tarde 13h–19h…"
                    className="h-10 text-sm"
                  />
                  <p className="text-xs text-muted-foreground">
                    Útil para escalas com vários nomes ou para informar o horário de cada turno
                    antes de clicar em <strong>Extrair para agenda</strong>.
                  </p>
                </div>
                <ul className="space-y-2" aria-label="Lista de arquivos enviados">
                {documents.map((doc) => {
                  const Icon = docIcon(doc.filename);
                  const isExtracting = controller.extractingFile === doc.filename;
                  const isRemoving = controller.removingFile === doc.filename;
                  return (
                    <li
                      key={doc.filename}
                      className="flex flex-col gap-2 rounded-lg border bg-card p-3 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <Badge variant="secondary" className="max-w-full gap-1.5 truncate py-1">
                          <Icon aria-hidden className="size-3.5 shrink-0" />
                          <span title={doc.filename} className="truncate">
                            {doc.filename}
                          </span>
                        </Badge>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={controller.busy}
                          onClick={() => void controller.extractSchedule(doc.filename)}
                          className="min-h-11 flex-1 gap-1.5 sm:flex-none"
                        >
                          {isExtracting ? (
                            <Loader2
                              aria-hidden
                              className="size-4 animate-spin motion-reduce:animate-none"
                            />
                          ) : (
                            <CalendarPlus aria-hidden className="size-4" />
                          )}
                          {isExtracting ? "Extraindo…" : "Extrair para agenda"}
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          disabled={controller.busy}
                          onClick={() => void controller.removeDocument(doc.filename)}
                          aria-label={`Remover ${doc.filename}`}
                          className="min-h-11 text-destructive-subtle-foreground hover:bg-destructive-subtle"
                        >
                          {isRemoving ? (
                            <Loader2
                              aria-hidden
                              className="size-4 animate-spin motion-reduce:animate-none"
                            />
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
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>

      {/* Modal rolável para revisão de proposta extraída de arquivo (nunca corta no mobile) */}
      <Dialog
        open={controller.importProposal !== null}
        onOpenChange={(open) => {
          if (!open) controller.setImportProposal(null);
        }}
      >
        <DialogContent className="flex max-h-[90dvh] flex-col overflow-hidden overscroll-contain sm:max-w-xl">
          <DialogHeader className="shrink-0">
            <DialogTitle>Revisar sugestão para sua agenda</DialogTitle>
            <DialogDescription className="sr-only">
              Revise os compromissos detectados antes de confirmar a inclusão na sua agenda.
            </DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain pr-1">
            {controller.importProposal ? (
              <ChatImportProposal
                key={
                  controller.importProposal.proposal_id ??
                  `${controller.importProposal.filename}-${controller.importProposal.status}`
                }
                proposal={controller.importProposal}
                timeZone={timeZone}
                onSessionExpired={onSessionExpired}
                onDismiss={() => controller.setImportProposal(null)}
              />
            ) : null}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

/**
 * Feedback contextual de gravação, upload ou aviso renderizado acima do composer
 * (fica oculto quando não há atividade e não duplica o feedback dentro do modal Gerenciar).
 */
export function ChatDocumentsStatus({
  controller,
}: {
  controller: ChatDocumentsController;
}) {
  if (controller.filesSheetOpen) return null;
  if (!controller.recording && !controller.uploading && !controller.notice) {
    return null;
  }

  return (
    <div className="shrink-0 space-y-2">
      {controller.recording && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-destructive bg-destructive-subtle px-3 py-2 text-xs text-destructive-subtle-foreground"
        >
          <div className="flex items-center gap-2 font-medium">
            <span
              aria-hidden="true"
              className="size-2.5 animate-pulse rounded-full bg-destructive motion-reduce:animate-none"
            />
            <span>Gravando nota de voz (máx. 2&nbsp;min)…</span>
            <time className="font-mono tabular-nums">
              {formatTimer(controller.recordSeconds)}
            </time>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="destructive"
              className="min-h-9 pointer-coarse:min-h-11"
              onClick={controller.stopAndSaveRecording}
            >
              <Square aria-hidden className="size-3.5" />
              Parar e salvar
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="min-h-9 pointer-coarse:min-h-11"
              onClick={controller.cancelRecording}
              aria-label="Cancelar gravação"
            >
              <X aria-hidden className="size-4" />
              Cancelar
            </Button>
          </div>
        </div>
      )}

      {controller.uploading && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border bg-muted/50 px-3 py-2 text-xs text-muted-foreground"
        >
          <Loader2
            aria-hidden
            className="size-3.5 animate-spin text-primary motion-reduce:animate-none"
          />
          <span>{controller.uploadLabel}</span>
        </div>
      )}

      {controller.notice && (
        <Alert variant={controller.notice.variant}>
          <AlertDescription className="flex items-start justify-between gap-2 text-xs">
            <span>{controller.notice.text}</span>
            <button
              type="button"
              onClick={controller.dismissNotice}
              aria-label="Fechar aviso"
              className="inline-flex size-8 shrink-0 items-center justify-center rounded hover:bg-muted pointer-coarse:size-11"
            >
              <X aria-hidden className="size-3.5" />
            </button>
          </AlertDescription>
        </Alert>
      )}
    </div>
  );
}

/**
 * Controles compactos de anexo (`Paperclip`) e áudio (`Mic`) integrados na barra do composer.
 */
export function ChatComposerMediaActions({
  controller,
}: {
  controller: ChatDocumentsController;
}) {
  return (
    <div className="flex items-center gap-1">
      <Button
        type="button"
        size="icon-sm"
        variant="ghost"
        disabled={controller.busy}
        className="text-muted-foreground hover:text-foreground"
        onClick={controller.openFilePicker}
        aria-label="Anexar arquivo"
        title="Enviar PDF, print de grade, DOCX, TXT ou áudio (até 4 MB)"
      >
        <Paperclip aria-hidden className="size-4" />
      </Button>
      <Button
        type="button"
        size="icon-sm"
        variant={controller.recording ? "destructive" : "ghost"}
        disabled={controller.recording ? false : controller.busy}
        className={cn(
          !controller.recording && "text-muted-foreground hover:text-foreground",
        )}
        onClick={() => {
          if (controller.recording) {
            controller.stopAndSaveRecording();
          } else {
            void controller.startRecording();
          }
        }}
        aria-label={
          controller.recording ? "Parar e salvar gravação" : "Gravar áudio"
        }
        title={
          controller.recording
            ? "Parar e salvar nota de voz"
            : "Gravar nota de voz diretamente pelo microfone (até 2 min)"
        }
      >
        {controller.recording ? (
          <Square aria-hidden className="size-3.5" />
        ) : (
          <Mic aria-hidden className="size-4" />
        )}
      </Button>
    </div>
  );
}
