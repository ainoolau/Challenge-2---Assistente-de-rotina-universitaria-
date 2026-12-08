"use client";

import {
  ArrowUp,
  CalendarPlus,
  ChevronDown,
  FileText,
  Info,
  Loader2,
  MessageSquareText,
  ShieldCheck,
  Target,
  X,
} from "lucide-react";
import Link from "next/link";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import { ONBOARDING_UPLOADED_FILES_KEY } from "@/components/features/onboarding/onboarding-model";
import {
  addDaysToKey,
  buildPlanningHorizon,
  getWeekKeys,
  toDateKey,
} from "@/components/features/routine/schedule-utils";
import { useSession } from "@/components/providers/session-provider";
import { EmptyState } from "@/components/states/empty-state";
import { ErrorState } from "@/components/states/error-state";
import { PageSkeleton } from "@/components/states/loading-state";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { api, isApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  ChatHistoryMessage,
  ChatQueryRequest,
  ChatQueryResponse,
  ChatScope,
  DocumentItem,
  ScheduleImportProposalResponse,
  StudyGoal,
} from "@/types/api";

import { ChatCitations } from "./chat-citations";
import {
  ChatComposerMediaActions,
  ChatDocuments,
  ChatDocumentsStatus,
  useChatDocuments,
} from "./chat-documents";
import { ChatImportProposal } from "./chat-import-proposal";
import { ChatProposal } from "./chat-proposal";

type DisplayMessage = ChatHistoryMessage & {
  response?: ChatQueryResponse;
  wantsPlanning?: boolean;
  importProposal?: ScheduleImportProposalResponse;
};

const DEMO_SUGGESTIONS = [
  "Quais são as regras de frequência e bolsa da residência?",
  "Marca revisão de Cálculo amanhã das 14h às 15h",
  "Organize minhas metas de estudo desta semana",
];

const PRIVATE_SUGGESTIONS = [
  "Quais prazos e regras principais aparecem nos arquivos que enviei?",
  "Marca consulta no dentista amanhã das 08h às 09h",
  "Organize minhas metas de estudo desta semana",
];

const PRE_LLM_THRESHOLD_GAP = "Evidência abaixo do limiar pré-LLM";

function formatGapLabel(item: string): string {
  if (item === PRE_LLM_THRESHOLD_GAP) {
    return "Os documentos disponíveis não tiveram correspondência suficiente para responder com segurança.";
  }
  return item;
}

function isRedundantAbstentionNote(item: string): boolean {
  const normalized = item.trim().toLowerCase();
  return (
    item === PRE_LLM_THRESHOLD_GAP ||
    normalized.includes("evidência abaixo do limiar") ||
    normalized.includes("evidencias insuficientes") ||
    normalized.includes("evidências insuficientes") ||
    normalized.includes("não encontrei informações suficientes")
  );
}

function readOnboardingUploadedFiles(): string[] {
  try {
    if (typeof window === "undefined") return [];
    const raw = window.sessionStorage.getItem(ONBOARDING_UPLOADED_FILES_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is string => typeof item === "string" && item.trim().length > 0,
    );
  } catch {
    return [];
  }
}

function writeOnboardingUploadedFiles(filenames: string[]): void {
  try {
    if (typeof window === "undefined") return;
    if (filenames.length === 0) {
      window.sessionStorage.removeItem(ONBOARDING_UPLOADED_FILES_KEY);
    } else {
      window.sessionStorage.setItem(
        ONBOARDING_UPLOADED_FILES_KEY,
        JSON.stringify(filenames),
      );
    }
  } catch {
    // Ignora falhas de storage em modo privado/restrito.
  }
}

/**
 * Remove as seções em texto bruto (Limitações / Proposta em ISO) anexadas para o CLI
 * quando os cards estruturados correspondentes já estão renderizados no Chat, e troca
 * marcações técnicas `[C1: arquivo.ext]` por rótulos legíveis `(Fonte 1)`.
 */
function formatAssistantText(
  content: string,
  response?: ChatQueryResponse,
): string {
  let cleaned = content;
  if (response) {
    if (response.planning && response.proposal_id) {
      cleaned = cleaned.replace(
        /\n\nProposta de estudo \(não aplicada; requer confirmação\):[\s\S]*$/,
        "",
      );
    }
    if (response.limitations.length > 0) {
      cleaned = cleaned.replace(/\n\nLimitações:[\s\S]*$/, "");
    }
  }
  cleaned = cleaned.replace(/\[C(\d+):\s*[^\]]+\]/g, "(Fonte $1)");
  return cleaned.trim() || content;
}

const SAFE_FAILURE =
  "Nenhuma resposta foi inventada e nenhuma alteração foi feita na sua agenda.";
const MAX_QUESTION_LENGTH = 4000;
const CHAR_COUNT_VISIBLE_THRESHOLD = Math.floor(MAX_QUESTION_LENGTH * 0.8);

const QUESTION_START_RE =
  /^\s*(qual|quais|quando|como|onde|por\s+que|porque|quanto|quantos|quantas|confere|conferir|o\s+que)\b/i;

const SCHEDULE_EDIT_COMMAND_RE =
  /\b(adicion[ae]|adicionar|marc[ae]|marcar|agend[ae]|agendar|cadastr[ae]|cadastrar|coloc[ae]|colocar|registr[ae]|registrar|desmarc[ae]|desmarcar|cancel[ae]|cancelar|remov[ae]|remover|apag[ae]|apagar|tir[ae]|tirar|exclu[ia]|excluir|mud[ae]|mudar|alter[ae]|alterar|remarc[ae]|remarcar|troc[ae]|trocar|mov[ae]|mover|pass[ae]\s+(?:minha|meu|a|o)\b|extra[ií][ae]?|extrair|import[ae]|importar|captur[ae]|capturar|pux[ae]|puxar)/i;

const PRIVATE_DOC_SCHEDULE_HINT_RE =
  /\b(sou\s+[ao]\s+\w+|meu\s+nome|escala|grade|plano\s+de\s+ensino|minha\s+rotina|meus\s+plant[oõ]es|minhas\s+aulas|minhas\s+provas)\b/i;

function isScheduleEditCommand(text: string, hasPrivateDocuments = false): boolean {
  const trimmed = text.trim();
  if (!trimmed || QUESTION_START_RE.test(trimmed)) return false;
  if (
    trimmed.endsWith("?") &&
    !/\b(pode|poderia|consegue|d[aá]\s+para|da\s+pra)\b/i.test(trimmed)
  ) {
    return false;
  }
  if (SCHEDULE_EDIT_COMMAND_RE.test(trimmed)) return true;
  if (
    hasPrivateDocuments &&
    PRIVATE_DOC_SCHEDULE_HINT_RE.test(trimmed) &&
    /\b(agenda|rotina|hor[aá]rio|plant[aã]o|plant[oõ]es|escala|aulas?|provas?|turnos?)\b/i.test(
      trimmed,
    )
  ) {
    return true;
  }
  return false;
}

const PLANNING_INTENT_RE =
  /\b(otimiz\w*|planej\w*|reorgani\w*|remanej\w*|encaix\w*|aloc\w*|distribu\w*|cronograma|blocos?\s+de\s+estudo|minha\s+semana|minhas?\s+metas?|minhas?\s+demandas?|hor[aá]rios?\s+de\s+estudo)\b/i;

function isPlanningQuestion(text: string): boolean {
  return PLANNING_INTENT_RE.test(text);
}

function buildActivePlanningHorizon(timeZone: string) {
  const now = new Date();
  const todayKey = toDateKey(now, timeZone);
  const current = buildPlanningHorizon(getWeekKeys(todayKey), timeZone, now);
  if (!current.isPastWeek) return current.horizon;
  const nextWeek = buildPlanningHorizon(
    getWeekKeys(addDaysToKey(todayKey, 7)),
    timeZone,
    now,
  );
  return nextWeek.horizon;
}

function failureText(error: unknown): string {
  if (isApiError(error)) {
    if (error.kind === "unavailable") {
      return `O assistente está temporariamente indisponível. Tente novamente em instantes. ${SAFE_FAILURE}`;
    }
    if (error.kind === "network") {
      return `Não foi possível conectar ao Vezo. ${SAFE_FAILURE}`;
    }
    return `${error.message} ${SAFE_FAILURE}`;
  }
  return `Não foi possível enviar a mensagem. ${SAFE_FAILURE}`;
}

interface ChatMessageProps {
  message: DisplayMessage;
  scope: ChatScope;
  documentsCount: number;
  goalsCount: number;
  goalsById: Record<string, StudyGoal>;
  timeZone: string;
  optimizingDirect: boolean;
  onDirectOptimize: (messageId: string) => void;
  onSwitchScope: (scope: ChatScope) => void;
  onQuickAsk: (prompt: string) => void;
  onSessionExpired: () => void;
}

function ChatMessage({
  message,
  scope,
  documentsCount,
  goalsCount,
  goalsById,
  timeZone,
  optimizingDirect,
  onDirectOptimize,
  onSwitchScope,
  onQuickAsk,
  onSessionExpired,
}: ChatMessageProps) {
  const isAssistant = message.role === "assistant";
  const response = message.response;
  const abstained = message.abstained === true || response?.status === "abstained";
  const limitations = response?.limitations ?? [];
  const gaps = response?.gaps ?? [];
  const conflicts = response?.input_conflicts ?? [];
  const visibleGaps = abstained
    ? gaps.filter((item) => !isRedundantAbstentionNote(item))
    : gaps;
  const visibleLimitations = abstained
    ? limitations.filter((item) => !isRedundantAbstentionNote(item))
    : limitations;
  const hasDetailNotes =
    visibleGaps.length > 0 ||
    visibleLimitations.length > 0 ||
    conflicts.length > 0;
  const canOfferDirectPlan =
    isAssistant &&
    abstained &&
    message.wantsPlanning === true &&
    goalsCount > 0 &&
    !response?.planning;

  return (
    <article
      className={cn(
        "flex flex-col gap-2",
        isAssistant ? "items-start" : "items-end",
      )}
    >
      <span className="px-1 text-xs font-medium text-muted-foreground">
        {isAssistant ? "Vezo" : "Você"}
      </span>
      <div
        className={cn(
          "w-fit max-w-full rounded-xl border p-3 text-sm leading-relaxed break-words",
          isAssistant
            ? "bg-card text-card-foreground"
            : "bg-secondary text-secondary-foreground",
        )}
      >
        {abstained && (
          <div className="mb-2 flex items-center gap-2 rounded-md bg-warning-subtle p-2 text-warning-subtle-foreground">
            <ShieldCheck aria-hidden className="size-4 shrink-0" />
            <span className="font-medium">
              Abstenção segura: evidências insuficientes para responder com segurança.
            </span>
          </div>
        )}
        <p className="whitespace-pre-wrap">
          {isAssistant ? formatAssistantText(message.content, response) : message.content}
        </p>
        {abstained && (
          <div className="mt-2.5 space-y-2 border-t pt-2 text-xs text-muted-foreground">
            <p>
              {scope === "private" && documentsCount === 0
                ? "Você ainda não enviou arquivos pessoais. Anexe um PDF, foto nítida de grade ou áudio na barra abaixo, ou consulte o Acervo Demo."
                : "O Vezo não é um chat genérico: ele responde apenas com base nos documentos disponíveis, na sua agenda e nas suas metas de estudo."}
            </p>
            <div className="flex flex-wrap gap-1.5">
              {scope === "private" && documentsCount === 0 ? (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="min-h-11 text-xs"
                  onClick={() => onSwitchScope("demo")}
                >
                  Usar Acervo Demo
                </Button>
              ) : (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="min-h-11 text-xs"
                  onClick={() =>
                    onQuickAsk(
                      scope === "private"
                        ? PRIVATE_SUGGESTIONS[0]
                        : DEMO_SUGGESTIONS[0],
                    )
                  }
                >
                  Ver exemplo documental
                </Button>
              )}
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-11 text-xs"
                onClick={() => onQuickAsk("Organize minhas metas de estudo desta semana")}
              >
                Organizar minha semana
              </Button>
            </div>
          </div>
        )}
        {canOfferDirectPlan && (
          <div className="mt-3">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={optimizingDirect}
              onClick={() => onDirectOptimize(message.message_id)}
            >
              <CalendarPlus aria-hidden />
              {optimizingDirect
                ? "Calculando horários…"
                : "Sugerir horários direto da minha rotina"}
            </Button>
          </div>
        )}
      </div>
      {isAssistant && (
        <div className="w-full space-y-2">
          <ChatCitations citations={message.citations} />
          {hasDetailNotes && (
            <details className="group rounded-lg border border-warning bg-warning-subtle px-3 py-1 text-sm text-warning-subtle-foreground">
              <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 font-medium [&::-webkit-details-marker]:hidden">
                <span>Lacunas, limitações e conflitos</span>
                <ChevronDown
                  aria-hidden
                  className="size-4 shrink-0 transition-transform motion-reduce:transition-none group-open:rotate-180"
                />
              </summary>
              <ul className="mt-1 mb-2 list-disc space-y-1 pl-5">
                {visibleGaps.map((item, index) => (
                  <li key={`gap-${index}`}>{formatGapLabel(item)}</li>
                ))}
                {visibleLimitations.map((item, index) => (
                  <li key={`lim-${index}`}>{item}</li>
                ))}
                {conflicts.map((item, index) => (
                  <li key={`con-${index}`}>{item}</li>
                ))}
              </ul>
            </details>
          )}
          {/* Histórico não inclui `planning`; prévia disponível na resposta atual. */}
          {response?.planning && response.proposal_id && (
            <ChatProposal
              key={response.proposal_id}
              proposal={response.planning}
              proposalId={response.proposal_id}
              goalsById={goalsById}
              timeZone={timeZone}
              onSessionExpired={onSessionExpired}
            />
          )}
          {message.importProposal && (
            <ChatImportProposal
              key={
                message.importProposal.proposal_id ??
                `chat-import-${message.message_id}`
              }
              proposal={message.importProposal}
              timeZone={timeZone}
              onSessionExpired={onSessionExpired}
            />
          )}
          {!response?.planning && message.proposal_id && (
            <p className="rounded-md border border-dashed p-2 text-xs text-muted-foreground">
              <Info aria-hidden className="mr-1 inline size-3.5" />
              Sugestão vinculada a esta conversa. A prévia detalhada não fica salva no
              histórico; consulte sua rotina antes de aplicar qualquer alteração.
            </p>
          )}
        </div>
      )}
    </article>
  );
}

interface AuthenticatedChatProps {
  timeZone: string;
  onSessionExpired: () => void;
}

function AuthenticatedChat({
  timeZone,
  onSessionExpired,
}: AuthenticatedChatProps) {
  const [scope, setScope] = useState<ChatScope>("demo");
  const scopeTouchedRef = useRef(false);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [docsTick, setDocsTick] = useState(0);
  const [onboardingFiles, setOnboardingFiles] = useState<string[]>(() =>
    readOnboardingUploadedFiles(),
  );
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyTick, setHistoryTick] = useState(0);
  const [goals, setGoals] = useState<StudyGoal[]>([]);
  const [goalsLoaded, setGoalsLoaded] = useState(false);
  const [goalsTick, setGoalsTick] = useState(0);
  const [noGoalsQuestion, setNoGoalsQuestion] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [pending, setPending] = useState(false);
  const [optimizingDirect, setOptimizingDirect] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [retryQuestion, setRetryQuestion] = useState<string | null>(null);
  const [stage, setStage] = useState(0);
  const logRef = useRef<HTMLDivElement>(null);
  const inFlight = useRef(false);
  const localMsgSeq = useRef(0);

  const goalsById = useMemo(
    () => Object.fromEntries(goals.map((goal) => [goal.goal_id, goal])),
    [goals],
  );

  const retryHistory = useCallback(() => {
    setHistoryLoading(true);
    setHistoryError(null);
    setHistoryTick((count) => count + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    api.chat
      .history(controller.signal)
      .then((history) => {
        if (controller.signal.aborted) return;
        setMessages(history);
        setHistoryError(null);
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (isApiError(error) && error.kind === "unauthorized") {
          onSessionExpired();
          return;
        }
        setHistoryError(failureText(error));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setHistoryLoading(false);
        }
      });
    return () => controller.abort();
  }, [historyTick, onSessionExpired]);

  useEffect(() => {
    const controller = new AbortController();
    api.goals
      .list(controller.signal)
      .then((persisted) => {
        if (controller.signal.aborted) return;
        setGoals(persisted);
        setGoalsLoaded(true);
        if (persisted.length > 0) {
          setNoGoalsQuestion(null);
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (isApiError(error) && error.kind === "unauthorized") {
          onSessionExpired();
          return;
        }
        setGoalsLoaded(true);
      });
    return () => controller.abort();
  }, [goalsTick, onSessionExpired]);

  const handleScopeChange = useCallback((next: ChatScope) => {
    scopeTouchedRef.current = true;
    setScope(next);
  }, []);

  const handleDocumentsUpdated = useCallback(() => {
    setDocsTick((count) => count + 1);
  }, []);

  const docsController = useChatDocuments({
    onScopeChange: handleScopeChange,
    documents,
    onUploaded: handleDocumentsUpdated,
    onSessionExpired,
    disabled: pending,
  });

  useEffect(() => {
    const controller = new AbortController();
    api.documents
      .list(controller.signal)
      .then((list) => {
        if (controller.signal.aborted) return;
        setDocuments(list);
        if (!scopeTouchedRef.current && list.length > 0) {
          setScope("private");
        }
        const availableNames = new Set(list.map((doc) => doc.filename));
        setOnboardingFiles((prev) => {
          if (prev.length === 0) return prev;
          const remaining = prev.filter((name) => availableNames.has(name));
          if (remaining.length !== prev.length) {
            writeOnboardingUploadedFiles(remaining);
          }
          return remaining;
        });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (isApiError(error) && (error.kind === "unauthorized" || error.kind === "forbidden")) {
          onSessionExpired();
        }
      });
    return () => controller.abort();
  }, [docsTick, onSessionExpired]);

  useEffect(() => {
    const handleGoalsSync = () => {
      setGoalsTick((count) => count + 1);
    };
    window.addEventListener("vezo:goals-updated", handleGoalsSync);
    window.addEventListener("vezo:schedule-updated", handleGoalsSync);
    return () => {
      window.removeEventListener("vezo:goals-updated", handleGoalsSync);
      window.removeEventListener("vezo:schedule-updated", handleGoalsSync);
    };
  }, []);

  useEffect(() => {
    if (!pending) return;
    const interval = window.setInterval(
      () => setStage((current) => Math.min(2, current + 1)),
      1800,
    );
    return () => window.clearInterval(interval);
  }, [pending]);

  useEffect(() => {
    const container = logRef.current;
    if (!container) return;
    const prefersReducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    container.scrollTo({
      top: container.scrollHeight,
      behavior: prefersReducedMotion ? "auto" : "smooth",
    });
  }, [messages, pending]);

  async function handleExtractOnboardingFile(filename: string) {
    handleScopeChange("private");
    const extracted = await docsController.extractSchedule(filename);
    if (extracted) {
      setOnboardingFiles((prev) => {
        const next = prev.filter((name) => name !== filename);
        writeOnboardingUploadedFiles(next);
        return next;
      });
    }
  }

  function handleDismissOnboardingShortcut() {
    setOnboardingFiles([]);
    writeOnboardingUploadedFiles([]);
  }

  async function send(value: string, options?: { skipGoalCheck?: boolean }) {
    const normalized = value.trim();
    if (
      inFlight.current ||
      normalized.length < 5 ||
      normalized.length > MAX_QUESTION_LENGTH
    ) {
      return;
    }

    const isScheduleEdit = isScheduleEditCommand(normalized, documents.length > 0);
    const wantsPlanning = !isScheduleEdit && isPlanningQuestion(normalized);
    let currentGoals = goals;
    if (wantsPlanning && !goalsLoaded) {
      try {
        currentGoals = await api.goals.list();
        setGoals(currentGoals);
        setGoalsLoaded(true);
      } catch (error: unknown) {
        if (isApiError(error) && error.kind === "unauthorized") {
          onSessionExpired();
          return;
        }
      }
    }

    if (wantsPlanning && currentGoals.length === 0 && !options?.skipGoalCheck) {
      setNoGoalsQuestion(normalized);
      setSendError(null);
      setRetryQuestion(null);
      return;
    }

    setNoGoalsQuestion(null);
    inFlight.current = true;
    setPending(true);
    setStage(0);
    setSendError(null);
    setRetryQuestion(null);
    setQuestion("");

    const now = new Date().toISOString();
    localMsgSeq.current += 1;
    const temporaryUser: DisplayMessage = {
      message_id: `local-user-${localMsgSeq.current}`,
      role: "user",
      content: normalized,
      abstained: null,
      citations: [],
      proposal_id: null,
      created_at: now,
    };
    setMessages((items) => [...items, temporaryUser]);

    if (isScheduleEdit) {
      try {
        const importProposal = await api.schedule.extractFromMessage(normalized);
        localMsgSeq.current += 1;
        const reply: DisplayMessage = {
          message_id: `local-import-${localMsgSeq.current}`,
          role: "assistant",
          content: importProposal.summary,
          abstained: false,
          citations: [],
          proposal_id: importProposal.proposal_id,
          created_at: new Date().toISOString(),
          importProposal,
        };
        setMessages((items) => [...items, reply]);
      } catch (error: unknown) {
        setMessages((items) =>
          items.filter((item) => item.message_id !== temporaryUser.message_id),
        );
        if (isApiError(error) && error.kind === "unauthorized") {
          onSessionExpired();
          return;
        }
        setSendError(failureText(error));
        setRetryQuestion(normalized);
        setQuestion(normalized);
      } finally {
        inFlight.current = false;
        setPending(false);
      }
      return;
    }

    const payload: ChatQueryRequest = {
      scope,
      question: normalized,
      include_session_schedule: true,
    };
    if (wantsPlanning && currentGoals.length > 0) {
      payload.horizon = buildActivePlanningHorizon(timeZone);
      payload.study_goals = currentGoals;
    }

    try {
      const response = await api.chat.query(payload);
      const reply: DisplayMessage = {
        message_id: `local-answer-${response.run_id}`,
        role: "assistant",
        content: response.answer,
        abstained: response.abstained,
        citations: response.citations,
        proposal_id: response.proposal_id,
        created_at: new Date().toISOString(),
        response,
        wantsPlanning,
      };
      setMessages((items) => [...items, reply]);
    } catch (error: unknown) {
      setMessages((items) =>
        items.filter((item) => item.message_id !== temporaryUser.message_id),
      );
      if (isApiError(error) && error.kind === "unauthorized") {
        onSessionExpired();
        return;
      }
      setSendError(failureText(error));
      setRetryQuestion(normalized);
      setQuestion(normalized);
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  async function handleDirectOptimize(sourceMessageId: string) {
    if (optimizingDirect || goals.length === 0) return;
    setOptimizingDirect(true);
    setSendError(null);
    try {
      const result = await api.schedule.optimize({
        horizon: buildActivePlanningHorizon(timeZone),
        study_goals: goals,
        spread_across_days: true,
      });
      if (!result.planning) return;
      setMessages((items) =>
        items.map((item) =>
          item.message_id === sourceMessageId
            ? {
                ...item,
                proposal_id: result.proposal_id,
                response: item.response
                  ? {
                      ...item.response,
                      planning: result.planning,
                      proposal_id: result.proposal_id,
                    }
                  : undefined,
              }
            : item,
        ),
      );
    } catch (error: unknown) {
      if (isApiError(error) && error.kind === "unauthorized") {
        onSessionExpired();
        return;
      }
      setSendError(failureText(error));
    } finally {
      setOptimizingDirect(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void send(question);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      void send(question);
    }
  }

  const valid =
    question.trim().length >= 5 && question.trim().length <= MAX_QUESTION_LENGTH;
  const showCharCount = question.length >= CHAR_COUNT_VISIBLE_THRESHOLD;
  const stages = ["Pesquisando documentos", "Planejando", "Validando"];
  const activeSuggestions =
    scope === "private" ? PRIVATE_SUGGESTIONS : DEMO_SUGGESTIONS;
  const primaryOnboardingFile = onboardingFiles[0] ?? null;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2.5 lg:gap-3">
      <ChatDocuments
        scope={scope}
        onScopeChange={handleScopeChange}
        documents={documents}
        controller={docsController}
        onSessionExpired={onSessionExpired}
        timeZone={timeZone}
      />
      {primaryOnboardingFile && (
        <div
          role="region"
          aria-label="Atalho para arquivo enviado no onboarding"
          className="flex shrink-0 items-center justify-between gap-1.5 rounded-lg border border-border bg-accent/40 px-2 py-1 text-xs"
        >
          <div className="flex min-w-0 flex-1 items-center gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={docsController.busy}
              onClick={() => void handleExtractOnboardingFile(primaryOnboardingFile)}
              className="h-auto min-h-11 min-w-0 flex-1 justify-start gap-1.5 px-1.5 py-1 text-left text-xs font-medium text-foreground hover:bg-accent sm:min-h-9"
            >
              {docsController.extractingFile === primaryOnboardingFile ? (
                <Loader2
                  aria-hidden
                  className="size-3.5 shrink-0 animate-spin text-primary motion-reduce:animate-none"
                />
              ) : (
                <CalendarPlus aria-hidden className="size-3.5 shrink-0 text-primary" />
              )}
              <span title={primaryOnboardingFile} className="truncate">
                {docsController.extractingFile === primaryOnboardingFile
                  ? `Extraindo horários de ${primaryOnboardingFile}…`
                  : `Extrair horários de ${primaryOnboardingFile}`}
              </span>
            </Button>
            {onboardingFiles.length > 1 && (
              <Button
                type="button"
                size="xs"
                variant="outline"
                disabled={docsController.recording}
                onClick={() => {
                  handleScopeChange("private");
                  docsController.openManager();
                }}
                className="shrink-0"
                aria-label={`Ver mais ${onboardingFiles.length - 1} arquivos enviados no onboarding`}
              >
                +{onboardingFiles.length - 1}
              </Button>
            )}
          </div>
          <Button
            type="button"
            size="icon-xs"
            variant="ghost"
            onClick={handleDismissOnboardingShortcut}
            aria-label="Fechar atalho de extração"
            className="shrink-0 text-muted-foreground hover:text-foreground"
          >
            <X aria-hidden className="size-3.5" />
          </Button>
        </div>
      )}
      {historyLoading && <PageSkeleton label="Carregando conversa…" />}
      {historyError && (
        <Alert variant="destructive" className="shrink-0">
          <AlertTitle>Não foi possível carregar o histórico</AlertTitle>
          <AlertDescription>{historyError}</AlertDescription>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-2 w-fit"
            onClick={retryHistory}
          >
            Tentar novamente
          </Button>
        </Alert>
      )}
      <div
        ref={logRef}
        role="log"
        aria-live="polite"
        aria-label="Mensagens do chat"
        className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto overscroll-contain rounded-lg border bg-muted/30 p-3"
      >
        {!historyLoading && messages.length === 0 && !historyError && (
          <div className="my-auto flex flex-col gap-3">
            <div className="flex flex-col gap-2.5 rounded-lg border bg-card p-3.5 text-left">
              <div className="flex items-center gap-2">
                <MessageSquareText aria-hidden className="size-4 shrink-0 text-primary" />
                <p className="text-sm font-semibold">O que o Assistente Vezo faz</p>
              </div>
              <ul className="space-y-1.5 text-xs text-muted-foreground sm:text-sm">
                <li className="flex items-start gap-2">
                  <FileText aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" />
                  <span>
                    <strong className="text-foreground">Dúvidas em documentos:</strong> consulta
                    editais, grades, prints e áudios mostrando a fonte exata.
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <CalendarPlus aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" />
                  <span>
                    <strong className="text-foreground">Alterações na agenda:</strong> adiciona,
                    remarca ou remove compromissos por texto ou arquivo, sempre com sua confirmação.
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <Target aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" />
                  <span>
                    <strong className="text-foreground">Plano de estudos:</strong> distribui suas
                    metas nos horários livres protegendo sono e compromissos fixos.
                  </span>
                </li>
              </ul>
              <p className="border-t pt-2 text-xs text-muted-foreground">
                O Vezo não é um chat genérico: para perguntas fora dos seus documentos e rotina
                (como assuntos do dia a dia), ele prefere se abster a inventar resposta.
              </p>
            </div>
            <div className="flex flex-wrap gap-2" aria-label="Sugestões de perguntas">
              {activeSuggestions.map((suggestion) => (
                <Button
                  key={suggestion}
                  type="button"
                  size="sm"
                  variant="outline"
                  className="h-auto min-h-11 max-w-full bg-card py-2 whitespace-normal text-left"
                  disabled={pending}
                  onClick={() => void send(suggestion)}
                >
                  {suggestion}
                </Button>
              ))}
            </div>
          </div>
        )}
        {messages.map((message) => (
          <ChatMessage
            key={message.message_id}
            message={message}
            scope={scope}
            documentsCount={documents.length}
            goalsCount={goals.length}
            goalsById={goalsById}
            timeZone={timeZone}
            optimizingDirect={optimizingDirect}
            onDirectOptimize={(id) => void handleDirectOptimize(id)}
            onSwitchScope={handleScopeChange}
            onQuickAsk={(prompt) => void send(prompt)}
            onSessionExpired={onSessionExpired}
          />
        ))}
        {pending && (
          <div
            role="status"
            className="flex items-center gap-2 text-sm text-muted-foreground"
          >
            <span
              aria-hidden="true"
              className="size-2 animate-pulse rounded-full bg-primary motion-reduce:animate-none"
            />
            {stages[stage]}…
          </div>
        )}
      </div>
      {noGoalsQuestion && (
        <Alert variant="warning" className="shrink-0">
          <AlertTitle>Cadastre ao menos uma meta para planejar</AlertTitle>
          <AlertDescription className="space-y-2">
            <p>
              Para o Vezo sugerir horários de estudo na sua semana, adicione primeiro
              uma entrega, prova ou estudo no painel de Rotina.
            </p>
            <div className="flex flex-wrap gap-2 pt-1">
              <Button asChild size="sm" variant="outline">
                <Link href="/">Ir para Rotina</Link>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={pending}
                onClick={() => void send(noGoalsQuestion, { skipGoalCheck: true })}
              >
                Enviar pergunta mesmo assim
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      )}
      {sendError && (
        <Alert variant="destructive" className="shrink-0">
          <AlertTitle>Não foi possível concluir a pergunta</AlertTitle>
          <AlertDescription>{sendError}</AlertDescription>
          {retryQuestion && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="mt-2 w-fit"
              disabled={pending}
              onClick={() => void send(retryQuestion)}
            >
              Tentar novamente
            </Button>
          )}
        </Alert>
      )}
      <ChatDocumentsStatus controller={docsController} />
      <form onSubmit={submit} className="shrink-0 space-y-1">
        <label htmlFor="vezo-chat-input" className="sr-only">
          Sua pergunta
        </label>
        <div className="rounded-xl border bg-card p-1.5 transition-colors focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/50">
          <textarea
            id="vezo-chat-input"
            name="question"
            autoComplete="off"
            value={question}
            onChange={(event) => {
              setQuestion(event.target.value);
              if (noGoalsQuestion) setNoGoalsQuestion(null);
            }}
            onKeyDown={onKeyDown}
            rows={2}
            maxLength={MAX_QUESTION_LENGTH}
            disabled={pending}
            placeholder={
              scope === "private"
                ? "Pergunte sobre seus arquivos, ajuste a agenda ou planeje estudos…"
                : "Pergunte sobre o Acervo Demo, ajuste a agenda ou planeje estudos…"
            }
            aria-describedby="vezo-chat-hint"
            className="max-h-36 min-h-11 w-full resize-none bg-transparent px-2 pt-1.5 pb-1 text-base outline-none placeholder:text-muted-foreground sm:text-sm"
          />
          <div className="flex items-center justify-between gap-2 px-1 pt-0.5">
            <ChatComposerMediaActions controller={docsController} />
            <div className="flex items-center gap-2">
              {question.trim().length > 0 && question.trim().length < 5 && (
                <span aria-live="polite" className="text-xs text-muted-foreground">
                  Mínimo de 5 caracteres
                </span>
              )}
              {showCharCount && (
                <span
                  className={cn(
                    "text-xs tabular-nums",
                    question.length >= MAX_QUESTION_LENGTH
                      ? "font-medium text-destructive"
                      : "text-muted-foreground",
                  )}
                >
                  {question.length}/{MAX_QUESTION_LENGTH}
                </span>
              )}
              <Button
                type="submit"
                size="icon-sm"
                disabled={!valid || pending || historyLoading}
                aria-label={pending ? "Enviando pergunta…" : "Enviar pergunta"}
              >
                {pending ? (
                  <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />
                ) : (
                  <ArrowUp aria-hidden />
                )}
              </Button>
            </div>
          </div>
        </div>
        <p id="vezo-chat-hint" className="sr-only">
          Pressione Enter para enviar ou Shift+Enter para nova linha. Mínimo de 5 caracteres.
        </p>
      </form>
    </div>
  );
}

export function ChatPanel({
  className,
  headingAs = "h2",
  headerAction,
}: {
  className?: string;
  headingAs?: "h1" | "h2";
  headerAction?: ReactNode;
}) {
  const { state, refresh } = useSession();
  const handleSessionExpired = useCallback(() => {
    void refresh();
  }, [refresh]);
  const Heading = headingAs;

  return (
    <section
      aria-labelledby="chat-titulo"
      className={cn("flex min-h-0 min-w-0 flex-col gap-2.5 lg:gap-3", className)}
    >
      <header className="flex shrink-0 flex-col gap-0.5">
        <div className="flex min-w-0 items-center justify-between gap-2">
          <Heading id="chat-titulo" className="text-lg font-semibold text-balance sm:text-xl">
            Assistente Vezo
          </Heading>
          {headerAction ? <div className="shrink-0">{headerAction}</div> : null}
        </div>
        <p className="text-xs text-muted-foreground sm:text-sm">
          Responde com fontes dos documentos e organiza sua rotina com sua confirmação.
        </p>
      </header>
      {state.status === "loading" && <PageSkeleton label="Verificando sessão…" />}
      {state.status === "error" && (
        <ErrorState error={state.error} onRetry={handleSessionExpired} />
      )}
      {state.status === "anonymous" && (
        <EmptyState
          icon={MessageSquareText}
          title="Configure sua rotina primeiro"
          description="O assistente usa sua agenda e preferências de sono para sugerir horários."
          action={
            <Button asChild>
              <Link href="/onboarding">Configurar rotina</Link>
            </Button>
          }
        />
      )}
      {state.status === "authenticated" && (
        <AuthenticatedChat
          timeZone={state.session.preferences.timezone}
          onSessionExpired={handleSessionExpired}
        />
      )}
    </section>
  );
}
