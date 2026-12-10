/**
 * Validação compartilhada de arquivos para upload (Chat e Onboarding).
 *
 * Limites alinhados ao backend (`src/api/`):
 * - TXT: até 1 MB
 * - DOCX: até 3 MB
 * - PDF, imagens (PNG/JPG/JPEG) e áudios (OGG/MP3/WAV/WEBM/M4A): até 4 MB
 */

export const ACCEPTED_EXTENSIONS =
  ".pdf,.txt,.docx,.png,.jpg,.jpeg,.ogg,.mp3,.wav,.webm,.m4a";

export const MAX_BYTES_BY_EXT: Readonly<Record<string, number>> = {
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

export const MAX_PRIVATE_DOCUMENTS = 10;
export const MAX_ONBOARDING_FILES = 5;

export function getFileExtension(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot >= 0 ? filename.slice(dot).toLowerCase() : "";
}

export function isImageFile(filename: string): boolean {
  return /\.(png|jpe?g)$/i.test(filename);
}

export function isAudioFile(filename: string): boolean {
  return /\.(ogg|mp3|wav|webm|m4a)$/i.test(filename);
}

export function formatLimitMB(bytes: number): string {
  const mb = bytes / (1024 * 1024);
  return Number.isInteger(mb) ? `${mb} MB` : `${mb.toFixed(1)} MB`;
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${Math.round(kb)} KB`;
  const mb = kb / 1024;
  return `${mb.toFixed(1).replace(".", ",")} MB`;
}

export type FileValidationResult =
  | { ok: true; ext: string; maxBytes: number }
  | {
      ok: false;
      reason: "unsupported_type" | "empty" | "too_large" | "limit_reached";
      message: string;
    };

export interface ValidateUploadFileOptions {
  existingFilenames?: readonly string[];
  maxFiles?: number;
  limitReachedMessage?: string;
}

export function validateUploadFile(
  file: Pick<File, "name" | "size">,
  options: ValidateUploadFileOptions = {},
): FileValidationResult {
  const ext = getFileExtension(file.name);
  const maxBytes = MAX_BYTES_BY_EXT[ext];
  if (!maxBytes) {
    return {
      ok: false,
      reason: "unsupported_type",
      message:
        "Formato não suportado. Envie PDF, DOCX, TXT, imagem (PNG/JPG) ou áudio (MP3/OGG/WAV/M4A/WEBM).",
    };
  }
  if (file.size === 0) {
    return {
      ok: false,
      reason: "empty",
      message: "O arquivo selecionado está vazio.",
    };
  }
  if (file.size > maxBytes) {
    return {
      ok: false,
      reason: "too_large",
      message: `Este arquivo ultrapassa o limite de ${formatLimitMB(maxBytes)} para ${ext.toUpperCase()}. Envie uma versão menor ou apenas as páginas necessárias.`,
    };
  }
  if (options.maxFiles !== undefined && options.existingFilenames) {
    const alreadyExists = options.existingFilenames.includes(file.name);
    if (!alreadyExists && options.existingFilenames.length >= options.maxFiles) {
      return {
        ok: false,
        reason: "limit_reached",
        message:
          options.limitReachedMessage ??
          `Limite de ${options.maxFiles} arquivos na sessão atingido. Remova um arquivo antigo em Meus Arquivos para enviar outro.`,
      };
    }
  }
  return { ok: true, ext, maxBytes };
}
