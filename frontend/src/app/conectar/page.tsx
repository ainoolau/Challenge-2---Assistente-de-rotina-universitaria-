"use client";

import {
  ArrowLeft,
  CheckCircle2,
  Info,
  Link2,
  Loader2,
  ShieldAlert,
  Smartphone,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore, type FormEvent } from "react";

import { useSession } from "@/components/providers/session-provider";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { isApiError } from "@/lib/api";

const EMPTY_SUBSCRIBE = () => () => {};

function normalizeCodeChars(raw: string): string {
  return raw.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 12);
}

function formatPairingCode(raw: string): string {
  const clean = normalizeCodeChars(raw);
  const parts = clean.match(/.{1,4}/g);
  return parts ? parts.join("-") : "";
}

function detectDefaultDeviceLabel(): string {
  if (typeof navigator === "undefined") return "Computador";
  const ua = navigator.userAgent || "";
  if (/iPhone/i.test(ua)) return "iPhone";
  if (/iPad/i.test(ua)) return "iPad";
  if (/Android/i.test(ua)) return /Mobile/i.test(ua) ? "Celular Android" : "Tablet Android";
  if (/Macintosh|Mac OS X/i.test(ua)) return "Mac";
  if (/Windows/i.test(ua)) return "Notebook Windows";
  if (/Linux/i.test(ua)) return "Computador Linux";
  return "Dispositivo conectado";
}

function extractCodeFromHash(hash: string): string {
  const raw = hash.startsWith("#") ? hash.slice(1) : hash;
  if (!raw) return "";
  const params = new URLSearchParams(raw);
  const paramCode = params.get("code");
  if (paramCode) return formatPairingCode(paramCode);
  return "";
}

export default function ConectarPage() {
  const { state, linkSession } = useSession();
  const router = useRouter();

  const detectedDeviceLabel = useSyncExternalStore(
    EMPTY_SUBSCRIBE,
    detectDefaultDeviceLabel,
    () => "",
  );

  const [code, setCode] = useState("");
  const [customDeviceLabel, setCustomDeviceLabel] = useState<string | null>(null);
  const [prefilledFromLink, setPrefilledFromLink] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const deviceLabel = customDeviceLabel ?? detectedDeviceLabel;

  useEffect(() => {
    if (typeof window === "undefined") return;
    const hash = window.location.hash;
    if (!hash) return;

    const extracted = extractCodeFromHash(hash);
    // Remove imediatamente o fragmento `#code=...` do histórico do navegador.
    window.history.replaceState(null, "", window.location.pathname);

    if (!extracted) return;
    let cancelled = false;
    queueMicrotask(() => {
      if (cancelled) return;
      setCode(extracted);
      setPrefilledFromLink(true);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const rawCode = normalizeCodeChars(code);
  const alreadyAuthenticated =
    state.status === "authenticated" && state.session.preferences.consent_accepted;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    if (rawCode.length < 12) {
      setError("Digite os 12 caracteres do código exibido no outro dispositivo.");
      document.getElementById("pairing-code")?.focus();
      return;
    }

    setSubmitting(true);
    setError(null);

    try {
      await linkSession(code, deviceLabel.trim() || undefined);
      router.replace("/");
    } catch (err) {
      if (isApiError(err)) {
        if (err.status === 401) {
          setError(
            "Código inválido, já utilizado ou expirado. Gere um novo código em Ajustes no outro dispositivo.",
          );
        } else if (err.status === 429) {
          setError(
            err.message ||
              "Muitas tentativas em sequência. Aguarde alguns instantes antes de tentar novamente.",
          );
        } else {
          setError(err.message);
        }
      } else {
        setError("Não foi possível conectar agora. Verifique sua conexão e tente novamente.");
      }
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-md flex-col gap-6 px-4 pt-7 pb-10 lg:py-12">
      <header className="flex flex-col gap-1.5">
        <div className="flex items-center gap-2 text-primary">
          <Smartphone aria-hidden className="size-5" />
          <span className="text-sm font-medium">Acesso em outro dispositivo</span>
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-balance lg:text-3xl">
          Conectar sua rotina
        </h1>
        <p className="text-sm text-muted-foreground">
          Use o código temporário gerado em{" "}
          <span className="font-medium text-foreground">Ajustes</span> no aparelho onde sua rotina
          já está salva.
        </p>
      </header>

      {alreadyAuthenticated ? (
        <Alert>
          <Info aria-hidden />
          <AlertTitle>Este navegador já está conectado</AlertTitle>
          <AlertDescription className="flex flex-col gap-2">
            <span>
              Conectar um novo código substituirá a sessão ativa apenas neste navegador.
            </span>
            <Button asChild size="sm" variant="outline" className="w-fit">
              <Link href="/">Voltar para minha rotina</Link>
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Confirmar conexão</CardTitle>
          <CardDescription>
            O código vale por 5 minutos e pode ser usado apenas uma vez.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={(e) => void handleSubmit(e)} className="flex flex-col gap-5" noValidate>
            {prefilledFromLink ? (
              <Alert variant="success">
                <CheckCircle2 aria-hidden />
                <AlertTitle>Código preenchido pelo QR Code</AlertTitle>
                <AlertDescription>
                  Revise o código abaixo e toque em Conectar minha rotina para concluir.
                </AlertDescription>
              </Alert>
            ) : null}

            <div className="flex flex-col gap-2">
              <Label htmlFor="pairing-code">Código de conexão</Label>
              <Input
                id="pairing-code"
                name="code"
                type="text"
                inputMode="text"
                autoComplete="one-time-code"
                autoCapitalize="characters"
                autoCorrect="off"
                spellCheck={false}
                placeholder="XXXX-XXXX-XXXX"
                maxLength={14}
                value={code}
                onChange={(e) => {
                  setCode(formatPairingCode(e.target.value));
                  if (error) setError(null);
                }}
                aria-invalid={Boolean(error)}
                aria-describedby={error ? "pairing-code-help pairing-code-error" : "pairing-code-help"}
                disabled={submitting}
                className="h-12 text-center font-mono text-lg tracking-[0.16em] uppercase tabular-nums"
              />
              <p id="pairing-code-help" className="text-xs text-muted-foreground">
                Você pode colar ou digitar com ou sem hífens.
              </p>
            </div>

            <div className="flex flex-col gap-2">
              <Label htmlFor="device-label">
                Nome deste dispositivo{" "}
                <span className="font-normal text-muted-foreground">(opcional)</span>
              </Label>
              <Input
                id="device-label"
                name="device_label"
                type="text"
                autoComplete="off"
                maxLength={80}
                placeholder="Ex.: Celular, Notebook da faculdade…"
                value={deviceLabel}
                onChange={(e) => setCustomDeviceLabel(e.target.value)}
                disabled={submitting}
              />
              <p className="text-xs text-muted-foreground">
                Ajuda você a identificar este aparelho na lista de dispositivos em Ajustes.
              </p>
            </div>

            {error ? (
              <Alert id="pairing-code-error" variant="destructive">
                <ShieldAlert aria-hidden />
                <AlertTitle>Não foi possível conectar</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            ) : null}

            <Button type="submit" size="lg" className="min-h-11 w-full" disabled={submitting}>
              {submitting ? (
                <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
              ) : (
                <Link2 aria-hidden />
              )}
              {submitting ? "Conectando sua rotina…" : "Conectar minha rotina"}
            </Button>
          </form>
        </CardContent>
      </Card>

      <div className="flex items-center justify-center">
        <Button asChild variant="ghost" className="min-h-11 text-muted-foreground">
          <Link href={alreadyAuthenticated ? "/" : "/onboarding"}>
            <ArrowLeft aria-hidden />
            {alreadyAuthenticated
              ? "Voltar para minha rotina"
              : "Ainda não usa o Vezo? Configurar nova rotina"}
          </Link>
        </Button>
      </div>
    </div>
  );
}
