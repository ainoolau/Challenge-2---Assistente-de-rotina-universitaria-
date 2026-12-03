"use client";

import {
  Check,
  Clock,
  Copy,
  Link2,
  Loader2,
  QrCode,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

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
import { api, isApiError } from "@/lib/api";
import { renderQrSvgData } from "@/lib/qrcode-svg";
import { cn } from "@/lib/utils";
import type { PairingCodeResponse } from "@/types/api";

interface DevicePairingDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSessionInvalidated?: () => void;
}

type CopyKind = "code" | "link" | null;

function formatCountdown(totalSeconds: number): string {
  const clamped = Math.max(0, totalSeconds);
  const minutes = Math.floor(clamped / 60);
  const seconds = clamped % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

async function copyText(value: string): Promise<boolean> {
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(value);
      return true;
    } catch {
      // Fallback abaixo para contextos sem permissão de clipboard (ex.: HTTP na LAN).
    }
  }
  if (typeof document === "undefined") return false;
  try {
    const textarea = document.createElement("textarea");
    textarea.value = value;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function DevicePairingDialog({
  open,
  onOpenChange,
  onSessionInvalidated,
}: DevicePairingDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? (
        <DevicePairingDialogContent
          onClose={() => onOpenChange(false)}
          onSessionInvalidated={onSessionInvalidated}
        />
      ) : null}
    </Dialog>
  );
}

function DevicePairingDialogContent({
  onClose,
  onSessionInvalidated,
}: {
  onClose: () => void;
  onSessionInvalidated?: () => void;
}) {
  const [pairing, setPairing] = useState<PairingCodeResponse | null>(null);
  const [deadlineMs, setDeadlineMs] = useState<number | null>(null);
  const [remainingSeconds, setRemainingSeconds] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<CopyKind>(null);
  const [copyError, setCopyError] = useState<string | null>(null);

  const requestSeqRef = useRef(0);
  const copyTimerRef = useRef<number | null>(null);

  const applyPairingResult = useCallback(
    (seq: number, promise: Promise<PairingCodeResponse>) => {
      promise
        .then((response) => {
          if (seq !== requestSeqRef.current) return;
          const ttl = Math.max(1, response.expires_in_seconds);
          setPairing(response);
          setDeadlineMs(Date.now() + ttl * 1000);
          setRemainingSeconds(ttl);
          setError(null);
        })
        .catch((err: unknown) => {
          if (seq !== requestSeqRef.current) return;
          if (isApiError(err) && (err.kind === "unauthorized" || err.kind === "forbidden")) {
            onClose();
            onSessionInvalidated?.();
            return;
          }
          setError(
            isApiError(err)
              ? err.message
              : "Não foi possível gerar um código agora. Tente novamente em instantes.",
          );
        })
        .finally(() => {
          if (seq === requestSeqRef.current) {
            setLoading(false);
          }
        });
    },
    [onClose, onSessionInvalidated],
  );

  // Gera automaticamente um código ao montar o conteúdo do modal.
  useEffect(() => {
    const seq = ++requestSeqRef.current;
    applyPairingResult(seq, api.sessions.createPairingCode());
    return () => {
      requestSeqRef.current += 1;
    };
  }, [applyPairingResult]);

  // Contador regressivo ao vivo ancorado no timestamp local de expiração.
  useEffect(() => {
    if (deadlineMs === null) return;
    const id = window.setInterval(() => {
      const secs = Math.max(0, Math.ceil((deadlineMs - Date.now()) / 1000));
      setRemainingSeconds(secs);
    }, 1000);
    return () => window.clearInterval(id);
  }, [deadlineMs]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  function handleRegenerate() {
    const seq = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    setCopied(null);
    setCopyError(null);
    applyPairingResult(seq, api.sessions.createPairingCode());
  }

  const pairUrl = useMemo(() => {
    if (!pairing || typeof window === "undefined") return "";
    return `${window.location.origin}${pairing.pair_path}`;
  }, [pairing]);

  const qrSvg = useMemo(() => {
    if (!pairUrl) return null;
    try {
      return renderQrSvgData(pairUrl);
    } catch {
      return null;
    }
  }, [pairUrl]);

  const isExpired = Boolean(pairing) && remainingSeconds <= 0;
  const isExpiringSoon = Boolean(pairing) && remainingSeconds > 0 && remainingSeconds <= 60;

  async function handleCopy(kind: Exclude<CopyKind, null>, value: string) {
    if (!value) return;
    setCopyError(null);
    const ok = await copyText(value);
    if (!ok) {
      setCopyError("Não foi possível copiar automaticamente. Selecione o código acima.");
      return;
    }
    setCopied(kind);
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => {
      setCopied(null);
      copyTimerRef.current = null;
    }, 2200);
  }

  return (
    <DialogContent className="max-h-[90dvh] overflow-y-auto overscroll-contain sm:max-w-md">
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <QrCode aria-hidden className="size-4 text-primary" />
          Conectar outro dispositivo
        </DialogTitle>
        <DialogDescription>
          Escaneie o QR Code com a câmera do outro aparelho ou abra{" "}
          <span translate="no" className="font-medium text-foreground">
            /conectar
          </span>{" "}
          e digite o código.
        </DialogDescription>
      </DialogHeader>

      <div className="flex flex-col items-center gap-4 py-1">
        {loading && !pairing ? (
          <div
            role="status"
            aria-live="polite"
            className="flex h-56 w-full flex-col items-center justify-center gap-2 rounded-xl border bg-muted/30"
          >
            <Loader2
              aria-hidden
              className="size-6 animate-spin text-primary motion-reduce:animate-none"
            />
            <p className="text-sm text-muted-foreground">Gerando código seguro…</p>
          </div>
        ) : null}

        {error ? (
          <Alert variant="destructive" className="w-full">
            <ShieldAlert aria-hidden />
            <AlertTitle>Não foi possível gerar o código</AlertTitle>
            <AlertDescription className="flex flex-col gap-2">
              <span>{error}</span>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="w-fit"
                disabled={loading}
                onClick={handleRegenerate}
              >
                <RefreshCw
                  aria-hidden
                  className={cn(loading && "animate-spin motion-reduce:animate-none")}
                />
                Tentar novamente
              </Button>
            </AlertDescription>
          </Alert>
        ) : null}

        {pairing ? (
          isExpired ? (
            <div className="flex w-full flex-col items-center gap-3 rounded-xl border border-dashed bg-muted/30 px-5 py-8 text-center">
              <div className="flex size-11 items-center justify-center rounded-full bg-warning-subtle text-warning-subtle-foreground">
                <Clock aria-hidden className="size-5" />
              </div>
              <div className="space-y-1">
                <p className="text-sm font-semibold text-foreground">Código expirado</p>
                <p className="text-xs text-muted-foreground">
                  Por segurança, cada código vale por 5 minutos e funciona apenas uma vez.
                </p>
              </div>
              <Button
                type="button"
                size="lg"
                className="mt-1 min-h-11"
                disabled={loading}
                onClick={handleRegenerate}
              >
                {loading ? (
                  <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
                ) : (
                  <RefreshCw aria-hidden />
                )}
                Gerar novo código
              </Button>
            </div>
          ) : (
            <>
              {qrSvg ? (
                <div className="rounded-xl border border-border bg-white p-3.5 shadow-xs">
                  <svg
                    role="img"
                    aria-label="QR Code para conectar outro dispositivo à sua rotina Vezo"
                    viewBox={qrSvg.viewBox}
                    width={208}
                    height={208}
                    shapeRendering="crispEdges"
                    className="block size-52"
                  >
                    <rect
                      width={qrSvg.viewBoxSize}
                      height={qrSvg.viewBoxSize}
                      fill={qrSvg.background}
                    />
                    <path d={qrSvg.pathData} fill={qrSvg.foreground} />
                  </svg>
                </div>
              ) : null}

              <div
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium",
                  isExpiringSoon
                    ? "border-warning/40 bg-warning-subtle text-warning-subtle-foreground"
                    : "border-border bg-muted/50 text-muted-foreground",
                )}
              >
                <Clock aria-hidden className="size-3.5 shrink-0" />
                <span>
                  Válido por{" "}
                  <span className="font-mono font-semibold tabular-nums text-foreground">
                    {formatCountdown(remainingSeconds)}
                  </span>
                </span>
              </div>

              <div className="flex w-full flex-col items-center gap-2 rounded-xl border bg-muted/30 px-4 py-3">
                <span className="text-xs text-muted-foreground">Código de uso único</span>
                <output
                  aria-label="Código de conexão"
                  translate="no"
                  className="select-all font-mono text-xl font-semibold tracking-[0.16em] text-foreground tabular-nums sm:text-2xl"
                >
                  {pairing.code}
                </output>
              </div>

              <div className="grid w-full grid-cols-1 gap-2 sm:grid-cols-2">
                <Button
                  type="button"
                  variant="default"
                  className="min-h-11"
                  onClick={() => void handleCopy("code", pairing.code)}
                >
                  {copied === "code" ? <Check aria-hidden /> : <Copy aria-hidden />}
                  {copied === "code" ? "Código copiado" : "Copiar código"}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-11"
                  disabled={!pairUrl}
                  onClick={() => void handleCopy("link", pairUrl)}
                >
                  {copied === "link" ? <Check aria-hidden /> : <Link2 aria-hidden />}
                  {copied === "link" ? "Link copiado" : "Copiar link"}
                </Button>
              </div>

              {copyError ? (
                <p role="alert" className="text-center text-xs text-destructive-subtle-foreground">
                  {copyError}
                </p>
              ) : null}

              <p className="text-center text-xs text-muted-foreground">
                O código funciona uma única vez. Não compartilhe com terceiros.
              </p>

              <p role="status" aria-live="polite" className="sr-only">
                {copied === "code"
                  ? "Código copiado para a área de transferência."
                  : copied === "link"
                    ? "Link de conexão copiado para a área de transferência."
                    : isExpiringSoon
                      ? "Atenção: o código expira em menos de 1 minuto."
                      : ""}
              </p>
            </>
          )
        ) : null}
      </div>

      <DialogFooter className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-between">
        {pairing && !isExpired ? (
          <Button
            type="button"
            variant="ghost"
            className="min-h-11"
            disabled={loading}
            onClick={handleRegenerate}
          >
            {loading ? (
              <Loader2 aria-hidden className="animate-spin" />
            ) : (
              <RefreshCw aria-hidden />
            )}
            Gerar novo código
          </Button>
        ) : (
          <span aria-hidden className="hidden sm:block" />
        )}
        <Button type="button" variant="outline" className="min-h-11" onClick={onClose}>
          Fechar
        </Button>
      </DialogFooter>
    </DialogContent>
  );
}
