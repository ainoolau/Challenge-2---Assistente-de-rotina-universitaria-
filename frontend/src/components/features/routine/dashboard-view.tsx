"use client";

import {
  AlertTriangle,
  CalendarDays,
  CalendarPlus,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Download,
  Loader2,
  MessageSquareText,
  Moon,
  MoreVertical,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  RefreshCw,
  Shuffle,
  Sparkles,
  X,
} from "lucide-react";
import Link from "next/link";
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";

import { ChatPanel } from "@/components/features/chat/chat-panel";
import { useSession } from "@/components/providers/session-provider";
import { EmptyState } from "@/components/states/empty-state";
import { ErrorState } from "@/components/states/error-state";
import { ScheduleSkeleton } from "@/components/states/loading-state";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError, api, isApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  Interval,
  OptimizeScheduleRequest,
  ProposedBlock,
  ReallocateScheduleRequest,
  ScheduleItemResponse,
  ScheduleListResponse,
  ScheduleProposalResponse,
  ScheduleSlot,
  StudyGoal,
} from "@/types/api";

import { GoalsPanel } from "./goals-panel";
import { ProposalReviewPanel } from "./proposal-review-panel";
import { ReallocateDialog } from "./reallocate-dialog";
import { ScheduleItemDialog, type ScheduleItemDraft } from "./schedule-item-dialog";
import {
  type RoutineViewMode,
  addDaysToKey,
  buildHorizonForDay,
  buildHorizonForRange,
  buildHorizonForWeek,
  buildPlanningHorizon,
  classifyConflictError,
  computeOccupiedMinutes,
  extractProposedBlocks,
  filterUpcomingFreeWindows,
  formatDayHeader,
  getDayLoad,
  getMonthGridKeys,
  getWeekKeys,
  groupByDateKey,
  isoToDateKey,
  itemHasConflict,
  toDateKey,
  toLocalTimeHHMM,
} from "./schedule-utils";
import {
  FreeWindowCard,
  ProposedDisruptionCard,
  ProposedSlotCard,
  ProtectedSleepCard,
  ScheduleSlotCard,
} from "./slot-card";

const VIEWS: readonly { value: RoutineViewMode; label: string }[] = [
  { value: "hoje", label: "Hoje" },
  { value: "semana", label: "Semana" },
  { value: "mes", label: "Mês" },
] as const;

const WEEKDAY_HEADERS = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"] as const;

type LastProposalRequest =
  | { type: "optimize"; payload: OptimizeScheduleRequest }
  | { type: "reallocate"; payload: ReallocateScheduleRequest };

type BannerFeedback = {
  variant: "success" | "warning" | "destructive";
  title: string;
  description: string;
};

type DayTimelineEntry =
  | { kind: "item"; startMs: number; key: string; item: ScheduleItemResponse }
  | { kind: "disruption"; startMs: number; key: string; slot: ScheduleSlot }
  | { kind: "proposed"; startMs: number; key: string; block: ProposedBlock }
  | { kind: "free"; startMs: number; key: string; window: Interval };

function buildDayTimeline(
  dayKey: string,
  items: ScheduleItemResponse[],
  disruptions: ScheduleSlot[],
  proposed: ProposedBlock[],
  free: Interval[],
  showFree: boolean,
): DayTimelineEntry[] {
  const entries: DayTimelineEntry[] = [
    ...items.map((item) => ({
      kind: "item" as const,
      startMs: new Date(item.start).getTime(),
      key: `item-${item.item_id}`,
      item,
    })),
    ...disruptions.map((slot, idx) => ({
      kind: "disruption" as const,
      startMs: new Date(slot.start).getTime(),
      key: `disrupt-${dayKey}-${idx}`,
      slot,
    })),
    ...proposed.map((block, idx) => ({
      kind: "proposed" as const,
      startMs: new Date(block.start).getTime(),
      key: `prop-${block.goal_id}-${dayKey}-${idx}`,
      block,
    })),
    ...(showFree
      ? free.map((win, idx) => ({
          kind: "free" as const,
          startMs: new Date(win.start).getTime(),
          key: `free-${dayKey}-${idx}`,
          window: win,
        }))
      : []),
  ];
  entries.sort((a, b) => a.startMs - b.startMs);
  return entries;
}

const DESKTOP_CHAT_STORAGE_KEY = "vezo:desktop-chat-open";
const DESKTOP_CHAT_PANEL_ID = "vezo-desktop-chat";

/**
 * Dashboard de Rotina (TASK-F1-05 / #48 + UX-06).
 * Desktop (>= 1024px): Rotina (~62%) + Chat (~38%) lado a lado, com painel do Chat
 * recolhível para expandir a agenda semanal em 7 colunas lado a lado (DOM–SAB).
 * Sem sessão: exibe card único centralizado de boas-vindas (sem duplicação).
 * Mobile (< 1024px): apenas a Rotina (layout 100% preservado); o chat fica na aba "Assistente".
 */
export function DashboardView() {
  const { state } = useSession();
  const [desktopChatOpen, setDesktopChatOpen] = useState(true);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(DESKTOP_CHAT_STORAGE_KEY);
      if (saved === "0") {
        // Sincroniza preferência salva do usuário após hidratação sem mismatch SSR.
        const sync = window.setTimeout(() => setDesktopChatOpen(false), 0);
        return () => window.clearTimeout(sync);
      }
    } catch {
      // Ambientes sem localStorage mantêm o painel aberto por padrão.
    }
  }, []);

  const toggleDesktopChat = useCallback(() => {
    setDesktopChatOpen((open) => {
      const next = !open;
      try {
        window.localStorage.setItem(DESKTOP_CHAT_STORAGE_KEY, next ? "1" : "0");
      } catch {
        // Ignora indisponibilidade de storage.
      }
      return next;
    });
  }, []);

  if (state.status === "anonymous") {
    return (
      <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center px-4 py-8 lg:py-12">
        <RoutinePanel desktopChatOpen={true} />
      </div>
    );
  }

  return (
    <div
      className={cn(
        "grid flex-1 grid-cols-1 gap-6 px-3.5 py-5 sm:px-4 sm:py-6 lg:gap-0 lg:p-0",
        desktopChatOpen
          ? "lg:grid-cols-[minmax(0,1fr)_minmax(22rem,38%)]"
          : "lg:grid-cols-1",
      )}
    >
      <RoutinePanel
        desktopChatOpen={desktopChatOpen}
        onToggleDesktopChat={toggleDesktopChat}
      />
      <aside
        id={DESKTOP_CHAT_PANEL_ID}
        aria-label="Assistente"
        aria-hidden={!desktopChatOpen}
        className={cn(
          "hidden min-w-0 bg-card lg:border-l lg:border-border",
          desktopChatOpen ? "lg:block" : "lg:hidden",
        )}
      >
        <div className="sticky top-16 flex h-[calc(100dvh-4rem)] flex-col overflow-hidden px-5 py-4">
          <ChatPanel
            className="min-h-0 flex-1"
            headerAction={
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={toggleDesktopChat}
                aria-expanded={desktopChatOpen}
                aria-controls={DESKTOP_CHAT_PANEL_ID}
                title="Recolher Assistente e expandir semana em 7 colunas"
                className="text-muted-foreground hover:text-foreground"
              >
                <PanelRightClose aria-hidden />
                Recolher
              </Button>
            }
          />
        </div>
      </aside>
    </div>
  );
}

function RoutinePanel({
  desktopChatOpen,
  onToggleDesktopChat,
}: {
  desktopChatOpen: boolean;
  onToggleDesktopChat?: () => void;
}) {
  const { state, refresh } = useSession();
  const todayFormatted = useTodayLabel();

  return (
    <section
      aria-labelledby="rotina-titulo"
      className={cn(
        "flex min-w-0 flex-col gap-4 sm:gap-5",
        desktopChatOpen ? "lg:px-8 lg:py-8" : "lg:px-6 lg:py-6 xl:px-8",
      )}
    >
      {state.status !== "authenticated" ? (
        <header className="flex flex-col gap-1">
          <h1 id="rotina-titulo" className="text-2xl font-semibold text-balance lg:text-3xl">
            Sua rotina
          </h1>
          <p className="min-h-5 text-sm text-muted-foreground first-letter:uppercase">
            {todayFormatted}
          </p>
        </header>
      ) : null}

      {state.status === "loading" ? <ScheduleSkeleton /> : null}

      {state.status === "error" ? (
        <ErrorState error={state.error} onRetry={() => void refresh()} />
      ) : null}

      {state.status === "anonymous" ? (
        <EmptyState
          icon={CalendarPlus}
          title="Vamos montar sua rotina"
          description="Informe aulas, trabalho e seu horário de sono. O Vezo protege seu descanso e sugere blocos de estudo."
          action={
            <Button asChild size="lg">
              <Link href="/onboarding">Configurar rotina</Link>
            </Button>
          }
        />
      ) : null}

      {state.status === "authenticated" ? (
        <AuthenticatedRoutine
          todayFormatted={todayFormatted}
          sessionTimezone={state.session.preferences.timezone}
          desktopChatOpen={desktopChatOpen}
          onToggleDesktopChat={onToggleDesktopChat}
          onSessionExpired={() => void refresh()}
        />
      ) : null}
    </section>
  );
}

function AuthenticatedRoutine({
  todayFormatted,
  sessionTimezone,
  desktopChatOpen,
  onToggleDesktopChat,
  onSessionExpired,
}: {
  todayFormatted: string;
  sessionTimezone: string;
  desktopChatOpen: boolean;
  onToggleDesktopChat?: () => void;
  onSessionExpired: () => void;
}) {
  const todayKey = useTodayKey(sessionTimezone);
  const nowMs = useNowMs();
  const actionsMenuId = useId();

  const [viewMode, setViewMode] = useState<RoutineViewMode>("semana");
  const [selectedDateKey, setSelectedDateKey] = useState<string | null>(null);
  const autoFocusedWeekRef = useRef(false);
  const anchorDateKey = selectedDateKey ?? todayKey;

  const [freeWindowsByView, setFreeWindowsByView] = useState<{
    hoje: boolean;
    semana: boolean;
  }>({ hoje: true, semana: false });
  const [actionsMenuOpen, setActionsMenuOpen] = useState(false);
  const actionsMenuRef = useRef<HTMLDivElement>(null);
  const actionsButtonRef = useRef<HTMLButtonElement>(null);
  const [focusedWeekDay, setFocusedWeekDay] = useState<string | "all">("all");

  const [schedule, setSchedule] = useState<ScheduleListResponse | null>(null);
  const [loadingSchedule, setLoadingSchedule] = useState(true);
  const [scheduleError, setScheduleError] = useState<ApiError | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  // Metas de estudo & Proposta pendente
  const [goals, setGoals] = useState<StudyGoal[]>([]);
  const [optimizing, setOptimizing] = useState(false);
  const [optimizeError, setOptimizeError] = useState<string | null>(null);
  const [pendingProposal, setPendingProposal] = useState<ScheduleProposalResponse | null>(null);
  const [lastRequest, setLastRequest] = useState<LastProposalRequest | null>(null);
  const [proposalBusy, setProposalBusy] = useState<
    "confirm" | "reject" | "recalculate" | null
  >(null);
  const [proposalError, setProposalError] = useState<ApiError | null>(null);
  const [excludedStudyDates, setExcludedStudyDates] = useState<string[]>([]);

  // Modais e feedback
  const [itemDialogOpen, setItemDialogOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<ScheduleItemResponse | null>(null);
  const [itemDraft, setItemDraft] = useState<ScheduleItemDraft>({
    dateKey: anchorDateKey,
    startTime: "09:00",
    endTime: "10:00",
  });
  const [reallocateOpen, setReallocateOpen] = useState(false);
  const [plannerSheetOpen, setPlannerSheetOpen] = useState(false);
  const [feedback, setFeedback] = useState<BannerFeedback | null>(null);
  const [exportingIcs, setExportingIcs] = useState(false);

  const timeZone = schedule?.preferences.timezone ?? sessionTimezone;

  const weekKeys = useMemo(() => getWeekKeys(anchorDateKey), [anchorDateKey]);
  const monthGrid = useMemo(() => getMonthGridKeys(anchorDateKey), [anchorDateKey]);

  const activeHorizon = useMemo<Interval>(() => {
    if (viewMode === "hoje") {
      return buildHorizonForDay(anchorDateKey, timeZone);
    }
    if (viewMode === "mes") {
      return buildHorizonForRange(monthGrid.days, timeZone);
    }
    return buildHorizonForWeek(weekKeys, timeZone);
  }, [viewMode, anchorDateKey, weekKeys, monthGrid.days, timeZone]);

  const planningWindow = useMemo(
    () => buildPlanningHorizon(weekKeys, timeZone),
    [weekKeys, timeZone],
  );

  // Carrega metas de estudo persistidas na sessão (sobrevivem ao reload).
  useEffect(() => {
    const controller = new AbortController();
    api.goals
      .list(controller.signal)
      .then((persisted) => {
        if (!controller.signal.aborted) {
          setGoals(persisted);
        }
      })
      .catch(() => {
        // Silencioso: falhas de sessão/rede já são tratadas no carregamento principal.
      });
    return () => controller.abort();
  }, [reloadTick]);

  // Carrega GET /schedule?horizon_start=...&horizon_end=...
  useEffect(() => {
    const controller = new AbortController();
    api.schedule
      .list(
        {
          horizon_start: activeHorizon.start,
          horizon_end: activeHorizon.end,
        },
        controller.signal,
      )
      .then((data) => {
        if (controller.signal.aborted) return;
        setSchedule(data);
        setScheduleError(null);
        setLoadingSchedule(false);

        // Ao abrir no fim da semana (ex.: sábado pós-onboarding) sem compromissos
        // restantes na semana atual, avança automaticamente para a próxima semana com eventos.
        if (!autoFocusedWeekRef.current && selectedDateKey === null && viewMode === "semana") {
          autoFocusedWeekRef.current = true;
          const tz = data.preferences.timezone ?? sessionTimezone;
          const currentWeek = getWeekKeys(todayKey);
          const weekEndKey = currentWeek[6] ?? todayKey;
          const itemKeys = data.items.map((item) => isoToDateKey(item.start, tz));
          const hasRemainingThisWeek = itemKeys.some(
            (k) => k >= todayKey && k <= weekEndKey,
          );
          if (!hasRemainingThisWeek) {
            const nextUpcoming = itemKeys
              .filter((k) => k > weekEndKey)
              .sort()[0];
            if (nextUpcoming) {
              setSelectedDateKey(nextUpcoming);
            }
          }
        }
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (isApiError(err) && err.kind === "unauthorized") {
          onSessionExpired();
          return;
        }
        setScheduleError(
          isApiError(err)
            ? err
            : new ApiError(0, "unknown", "Não foi possível carregar sua agenda."),
        );
        setLoadingSchedule(false);
      });

    return () => controller.abort();
  }, [
    activeHorizon.start,
    activeHorizon.end,
    reloadTick,
    onSessionExpired,
    selectedDateKey,
    sessionTimezone,
    todayKey,
    viewMode,
  ]);

  const triggerReload = useCallback(() => {
    setLoadingSchedule(true);
    setReloadTick((n) => n + 1);
  }, []);

  // Recarrega a agenda quando uma proposta é confirmada pelo chat lateral.
  useEffect(() => {
    window.addEventListener("vezo:schedule-updated", triggerReload);
    return () => window.removeEventListener("vezo:schedule-updated", triggerReload);
  }, [triggerReload]);

  // Fecha o menu ⋮ ao clicar fora ou pressionar Escape.
  useEffect(() => {
    if (!actionsMenuOpen) return;
    function handlePointerDown(event: PointerEvent) {
      if (
        actionsMenuRef.current &&
        !actionsMenuRef.current.contains(event.target as Node)
      ) {
        setActionsMenuOpen(false);
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setActionsMenuOpen(false);
        actionsButtonRef.current?.focus();
      }
    }
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [actionsMenuOpen]);

  const goalsById = useMemo(
    () => Object.fromEntries(goals.map((g) => [g.goal_id, g])),
    [goals],
  );

  // BUG-05: em rebalanceamento, exibe apenas blocos novos ou movidos como "Proposta"
  // (blocos mantidos sem alteração já aparecem como "Confirmado" na grade).
  const proposedBlocks = useMemo<ProposedBlock[]>(() => {
    if (!pendingProposal) return [];
    if (pendingProposal.rebalance) {
      const movedAsBlocks: ProposedBlock[] = pendingProposal.rebalance.diff.moved.map((m) => ({
        goal_id: m.goal_id,
        title: m.title,
        start: m.new_start,
        end: m.new_end,
      }));
      return [...pendingProposal.rebalance.diff.added, ...movedAsBlocks];
    }
    return extractProposedBlocks(pendingProposal.planning?.proposed_blocks, undefined);
  }, [pendingProposal]);

  const pendingDisruptions = useMemo<ScheduleSlot[]>(
    () =>
      pendingProposal && lastRequest?.type === "reallocate"
        ? (lastRequest.payload.disruptions ?? [])
        : [],
    [pendingProposal, lastRequest],
  );

  const itemsByDay = useMemo(
    () => groupByDateKey(schedule?.items ?? [], timeZone),
    [schedule?.items, timeZone],
  );

  const disruptionsByDay = useMemo(
    () => groupByDateKey(pendingDisruptions, timeZone),
    [pendingDisruptions, timeZone],
  );

  const proposedByDay = useMemo(
    () => groupByDateKey(proposedBlocks, timeZone),
    [proposedBlocks, timeZone],
  );

  const upcomingFreeWindows = useMemo(
    () => filterUpcomingFreeWindows(schedule?.free_windows ?? [], timeZone),
    [schedule?.free_windows, timeZone],
  );

  const freeWindowsByDay = useMemo(
    () => groupByDateKey(upcomingFreeWindows, timeZone),
    [upcomingFreeWindows, timeZone],
  );

  const goalDeadlinesByDay = useMemo(() => {
    const map: Record<string, StudyGoal[]> = {};
    for (const g of goals) {
      const k = isoToDateKey(g.deadline, timeZone);
      if (!map[k]) map[k] = [];
      map[k].push(g);
    }
    return map;
  }, [goals, timeZone]);

  function openCreateDialog(dateKey: string, startTime = "09:00", endTime = "10:00") {
    setEditingItem(null);
    setItemDraft({ dateKey, startTime, endTime, kind: "class", fixed: true });
    setItemDialogOpen(true);
  }

  function openCreateFromFreeWindow(win: Interval) {
    const dateKey = isoToDateKey(win.start, timeZone);
    const startTime = toLocalTimeHHMM(win.start, timeZone);
    const endTime = toLocalTimeHHMM(win.end, timeZone);
    openCreateDialog(dateKey, startTime, endTime);
  }

  function openEditDialog(item: ScheduleItemResponse) {
    setEditingItem(item);
    setItemDialogOpen(true);
  }

  async function handleAddGoal(goal: StudyGoal) {
    setGoals((prev) => [...prev, goal]);
    setOptimizeError(null);
    try {
      const saved = await api.goals.create(goal);
      setGoals((prev) => prev.map((g) => (g.goal_id === goal.goal_id ? saved : g)));
      window.dispatchEvent(new Event("vezo:goals-updated"));
      if (!plannerSheetOpen) {
        setFeedback({
          variant: "success",
          title: `Meta “${saved.title}” salva`,
          description:
            "Abra Planejar no topo para otimizar a semana e encaixar blocos de estudo nos seus horários livres.",
        });
      }
    } catch (err) {
      setGoals((prev) => prev.filter((g) => g.goal_id !== goal.goal_id));
      setOptimizeError(
        isApiError(err) ? err.message : "Não foi possível salvar a meta de estudo.",
      );
    }
  }

  async function handleRemoveGoal(goalId: string) {
    const previous = goals;
    setGoals((prev) => prev.filter((item) => item.goal_id !== goalId));
    try {
      await api.goals.remove(goalId);
      window.dispatchEvent(new Event("vezo:goals-updated"));
    } catch (err) {
      setGoals(previous);
      setOptimizeError(
        isApiError(err) ? err.message : "Não foi possível remover a meta de estudo.",
      );
    }
  }

  async function handleExportIcs() {
    setExportingIcs(true);
    setFeedback(null);
    let url: string | null = null;
    try {
      const { blob, filename } = await api.schedule.exportIcs();
      url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename ?? "vezo-agenda.ics";
      document.body.appendChild(link);
      link.click();
      link.remove();
      const blobUrl = url;
      url = null;
      // Adia o cleanup para navegadores assíncronos (Safari / iOS / Firefox).
      window.setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
      setFeedback({
        variant: "success",
        title: "Agenda exportada (.ics)",
        description:
          "Importe o arquivo no Google Agenda, Apple Calendar ou Outlook. É uma cópia: mudanças feitas lá não voltam para o Vezo.",
      });
    } catch (err) {
      if (url) URL.revokeObjectURL(url);
      if (isApiError(err) && err.kind === "unauthorized") {
        onSessionExpired();
        return;
      }
      setFeedback({
        variant: "warning",
        title: "Não foi possível exportar a agenda",
        description: isApiError(err) ? err.message : "Tente novamente em instantes.",
      });
    } finally {
      setExportingIcs(false);
    }
  }

  async function handleOptimizeWeek() {
    if (goals.length === 0) return;
    const freshWindow = buildPlanningHorizon(weekKeys, timeZone);
    if (freshWindow.isPastWeek) {
      setOptimizeError(
        "Esta semana já passou. Avance para a semana atual ou futura para otimizar.",
      );
      return;
    }
    setOptimizing(true);
    setOptimizeError(null);
    setProposalError(null);

    const request: OptimizeScheduleRequest = {
      horizon: freshWindow.horizon,
      study_goals: goals,
      excluded_dates: excludedStudyDates,
      spread_across_days: true,
    };

    try {
      const proposal = await api.schedule.optimize(request);
      setPendingProposal(proposal);
      setLastRequest({ type: "optimize", payload: request });
      setPlannerSheetOpen(false);
      setFeedback(null);
    } catch (err) {
      const apiErr = isApiError(err)
        ? err
        : new ApiError(0, "unknown", "Não foi possível otimizar a semana.");
      setOptimizeError(apiErr.message);
    } finally {
      setOptimizing(false);
    }
  }

  async function handleConfirmProposal() {
    if (!pendingProposal) return;
    setProposalBusy("confirm");
    setProposalError(null);

    try {
      const res = await api.schedule.confirmProposal(pendingProposal.proposal_id);
      setPendingProposal(null);
      setLastRequest(null);
      setFeedback({
        variant: "success",
        title: "Proposta aplicada na sua agenda",
        description: res.message,
      });
      triggerReload();
    } catch (err) {
      const apiErr = isApiError(err)
        ? err
        : new ApiError(0, "unknown", "Não foi possível confirmar a proposta.");
      setProposalError(apiErr);
      if (apiErr.kind === "conflict" && classifyConflictError(apiErr.message) === "version") {
        // Recarrega a agenda para refletir a nova schedule_version e permitir recalcular.
        triggerReload();
      }
    } finally {
      setProposalBusy(null);
    }
  }

  async function handleRejectProposal() {
    if (!pendingProposal) return;
    setProposalBusy("reject");
    setProposalError(null);

    try {
      await api.schedule.rejectProposal(pendingProposal.proposal_id);
      setPendingProposal(null);
      setLastRequest(null);
      setFeedback({
        variant: "warning",
        title: "Proposta descartada",
        description: "Sua agenda confirmada permaneceu intacta.",
      });
    } catch (err) {
      const apiErr = isApiError(err)
        ? err
        : new ApiError(0, "unknown", "Não foi possível descartar a proposta.");
      setProposalError(apiErr);
    } finally {
      setProposalBusy(null);
    }
  }

  function handleToggleExcludedDate(dateKey: string) {
    setExcludedStudyDates((prev) =>
      prev.includes(dateKey) ? prev.filter((d) => d !== dateKey) : [...prev, dateKey],
    );
  }

  async function handleRecalculateProposal() {
    if (!lastRequest) return;
    setProposalBusy("recalculate");
    setProposalError(null);

    try {
      if (pendingProposal) {
        try {
          await api.schedule.rejectProposal(pendingProposal.proposal_id);
        } catch {
          // Proposta anterior já resolvida ou expirada; segue gerando nova.
        }
      }
      const nextRequest: LastProposalRequest =
        lastRequest.type === "optimize"
          ? {
              type: "optimize",
              payload: {
                ...lastRequest.payload,
                excluded_dates: excludedStudyDates,
                spread_across_days: true,
              },
            }
          : lastRequest;
      const next =
        nextRequest.type === "optimize"
          ? await api.schedule.optimize(nextRequest.payload)
          : await api.schedule.reallocate(nextRequest.payload);
      setLastRequest(nextRequest);
      setPendingProposal(next);
      setFeedback(null);
    } catch (err) {
      setProposalError(
        isApiError(err)
          ? err
          : new ApiError(0, "unknown", "Não foi possível recalcular a proposta."),
      );
    } finally {
      setProposalBusy(null);
    }
  }

  function shiftPeriod(direction: -1 | 1) {
    if (viewMode === "hoje") {
      setSelectedDateKey(addDaysToKey(anchorDateKey, direction));
    } else if (viewMode === "semana") {
      setSelectedDateKey(addDaysToKey(anchorDateKey, direction * 7));
      setFocusedWeekDay("all");
    } else {
      const [y, m] = anchorDateKey.split("-").map(Number);
      const next = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1 + direction, 15));
      setSelectedDateKey(
        `${next.getUTCFullYear()}-${String(next.getUTCMonth() + 1).padStart(2, "0")}-01`,
      );
    }
  }

  function jumpToToday() {
    setSelectedDateKey(todayKey);
    setFocusedWeekDay("all");
  }

  if (loadingSchedule && !schedule) {
    return (
      <>
        <header className="flex flex-col gap-1">
          <h1 id="rotina-titulo" className="text-2xl font-semibold text-balance lg:text-3xl">
            Sua rotina
          </h1>
          <p className="min-h-5 text-sm text-muted-foreground first-letter:uppercase">
            {todayFormatted}
          </p>
        </header>
        <ScheduleSkeleton />
      </>
    );
  }

  if (scheduleError && !schedule) {
    return (
      <>
        <header className="flex flex-col gap-1">
          <h1 id="rotina-titulo" className="text-2xl font-semibold text-balance lg:text-3xl">
            Sua rotina
          </h1>
          <p className="min-h-5 text-sm text-muted-foreground first-letter:uppercase">
            {todayFormatted}
          </p>
        </header>
        <ErrorState error={scheduleError} onRetry={triggerReload} />
      </>
    );
  }

  if (!schedule) return null;

  const conflicts = schedule.input_conflicts;
  const visibleWeekKeys =
    focusedWeekDay === "all" ? weekKeys : weekKeys.filter((k) => k === focusedWeekDay);
  const weekRangeLabel = `${formatDayHeader(weekKeys[0]).dayMonth} – ${formatDayHeader(weekKeys[6]).dayMonth}`;
  const periodLabel =
    viewMode === "semana"
      ? `Semana ${weekRangeLabel}`
      : viewMode === "mes"
        ? monthGrid.monthLabel
        : formatDayHeader(anchorDateKey).fullLabel;
  const showFreeWindows =
    viewMode === "hoje" ? freeWindowsByView.hoje : freeWindowsByView.semana;
  const sleepStart = schedule.preferences.sleep_start.slice(0, 5);
  const sleepEnd = schedule.preferences.sleep_end.slice(0, 5);
  const isPlannerDesktop = !desktopChatOpen && focusedWeekDay === "all";

  function toggleFreeWindowsForActiveView() {
    if (viewMode === "mes") return;
    setFreeWindowsByView((prev) => ({
      ...prev,
      [viewMode]: !prev[viewMode],
    }));
  }

  return (
    <div className="flex min-w-0 flex-col gap-4 sm:gap-5">
      {/* Linha 1 do topo: título + data + CTA primário + menu ⋮ */}
      <header className="flex min-w-0 flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h1 id="rotina-titulo" className="text-2xl font-semibold text-balance lg:text-3xl">
            Sua rotina
          </h1>
          <p className="min-h-5 text-sm text-muted-foreground first-letter:uppercase">
            {todayFormatted}
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {onToggleDesktopChat ? (
            <Button
              type="button"
              variant={desktopChatOpen ? "outline" : "secondary"}
              onClick={onToggleDesktopChat}
              aria-expanded={desktopChatOpen}
              aria-controls={DESKTOP_CHAT_PANEL_ID}
              title={
                desktopChatOpen
                  ? "Recolher painel do Assistente e ver a semana em 7 colunas"
                  : "Reabrir painel lateral do Assistente Vezo"
              }
              className="hidden min-h-11 shrink-0 lg:inline-flex"
            >
              {desktopChatOpen ? (
                <>
                  <PanelRightClose aria-hidden />
                  Recolher chat
                </>
              ) : (
                <>
                  <PanelRightOpen aria-hidden />
                  Assistente
                </>
              )}
            </Button>
          ) : null}

          <Button
            type="button"
            variant="outline"
            onClick={() => setPlannerSheetOpen(true)}
            aria-expanded={plannerSheetOpen}
            title="Metas de estudo, Otimizar semana e Registrar imprevisto"
            className="min-h-11 shrink-0"
          >
            <Sparkles aria-hidden />
            <span>Planejar</span>
            {goals.length > 0 ? (
              <Badge className="bg-highlight px-1.5 font-mono text-[0.7rem] font-semibold text-highlight-foreground tabular-nums">
                {goals.length}
              </Badge>
            ) : null}
          </Button>

          <Button
            type="button"
            onClick={() => openCreateDialog(anchorDateKey)}
            className="min-h-11 shrink-0"
          >
            <Plus aria-hidden />
            Novo
          </Button>

          <div ref={actionsMenuRef} className="relative">
            <Button
              ref={actionsButtonRef}
              type="button"
              variant="outline"
              size="icon"
              className="size-11 shrink-0"
              aria-label="Mais ações da rotina"
              aria-haspopup="menu"
              aria-expanded={actionsMenuOpen}
              aria-controls={actionsMenuId}
              onClick={() => setActionsMenuOpen((open) => !open)}
            >
              <MoreVertical aria-hidden />
            </Button>

            {actionsMenuOpen ? (
              <div
                id={actionsMenuId}
                role="menu"
                aria-label="Ações da rotina"
                className="absolute right-0 top-full z-40 mt-1.5 w-60 rounded-lg border bg-popover p-1 text-popover-foreground shadow-md"
              >
                <button
                  type="button"
                  role="menuitem"
                  disabled={loadingSchedule}
                  onClick={() => {
                    setActionsMenuOpen(false);
                    triggerReload();
                  }}
                  className="flex min-h-11 w-full items-center gap-2.5 rounded-md px-3 py-2 text-left text-sm transition-colors hover:bg-muted focus-visible:bg-muted disabled:pointer-events-none disabled:opacity-50"
                >
                  <RefreshCw
                    aria-hidden
                    className={cn(
                      "size-4 shrink-0 text-muted-foreground",
                      loadingSchedule && "animate-spin motion-reduce:animate-none",
                    )}
                  />
                  <span>Atualizar</span>
                </button>

                <button
                  type="button"
                  role="menuitem"
                  disabled={exportingIcs || schedule.items.length === 0}
                  onClick={() => {
                    setActionsMenuOpen(false);
                    void handleExportIcs();
                  }}
                  className="flex min-h-11 w-full items-center gap-2.5 rounded-md px-3 py-2 text-left text-sm transition-colors hover:bg-muted focus-visible:bg-muted disabled:pointer-events-none disabled:opacity-50"
                >
                  {exportingIcs ? (
                    <Loader2
                      aria-hidden
                      className="size-4 shrink-0 animate-spin text-muted-foreground motion-reduce:animate-none"
                    />
                  ) : (
                    <Download aria-hidden className="size-4 shrink-0 text-muted-foreground" />
                  )}
                  <span>{exportingIcs ? "Exportando .ics…" : "Exportar .ics"}</span>
                </button>

                <div role="separator" className="my-1 h-px bg-border" />

                <button
                  type="button"
                  role="menuitemcheckbox"
                  aria-checked={viewMode === "mes" ? false : showFreeWindows}
                  disabled={viewMode === "mes"}
                  onClick={() => {
                    toggleFreeWindowsForActiveView();
                    setActionsMenuOpen(false);
                  }}
                  className="flex min-h-11 w-full items-center justify-between gap-2.5 rounded-md px-3 py-2 text-left text-sm transition-colors hover:bg-muted focus-visible:bg-muted disabled:pointer-events-none disabled:opacity-50"
                >
                  <span>Mostrar janelas livres</span>
                  <span
                    aria-hidden
                    className={cn(
                      "flex size-4 shrink-0 items-center justify-center rounded border",
                      viewMode !== "mes" && showFreeWindows
                        ? "border-primary bg-primary text-primary-foreground"
                        : "border-input bg-background",
                    )}
                  >
                    {viewMode !== "mes" && showFreeWindows ? <Check className="size-3" /> : null}
                  </span>
                </button>
              </div>
            ) : null}
          </div>
        </div>
      </header>

      {/* Feedback de ações (não duplica alerta warning quando ProposalReviewPanel está visível) */}
      {feedback && !(pendingProposal && feedback.variant === "warning") ? (
        <Alert variant={feedback.variant}>
          {feedback.variant === "success" ? (
            <CheckCircle2 aria-hidden />
          ) : (
            <AlertTriangle aria-hidden />
          )}
          <AlertTitle>{feedback.title}</AlertTitle>
          <AlertDescription className="flex min-w-0 items-start justify-between gap-2">
            <span className="min-w-0 break-words">{feedback.description}</span>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              className="shrink-0"
              onClick={() => setFeedback(null)}
              aria-label="Fechar aviso"
            >
              <X aria-hidden />
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      {/* Banner de erro ao recarregar mantendo dados anteriores visíveis */}
      {scheduleError ? <ErrorState error={scheduleError} onRetry={triggerReload} /> : null}

      {/* Banner acionável de conflitos pré-existentes (input_conflicts) */}
      {conflicts.length > 0 ? (
        <Alert variant="destructive">
          <AlertTriangle aria-hidden />
          <AlertTitle>
            {conflicts.length === 1
              ? "1 conflito entre compromissos fixos detectado"
              : `${conflicts.length} conflitos entre compromissos fixos detectados`}
          </AlertTitle>
          <AlertDescription className="flex min-w-0 flex-col gap-2.5">
            <p className="break-words">
              O Vezo <strong>nunca move compromissos fixos sozinho</strong>. Revise os horários
              sobrepostos ou rebalanceie seus blocos flexíveis.
            </p>
            <details className="group">
              <summary className="inline-flex min-h-11 cursor-pointer list-none items-center gap-1 text-xs font-medium underline underline-offset-4 select-none sm:min-h-8 [&::-webkit-details-marker]:hidden">
                <ChevronDown
                  aria-hidden
                  className="size-3.5 transition-transform motion-reduce:transition-none group-open:rotate-180"
                />
                Ver {conflicts.length} {conflicts.length === 1 ? "detalhe" : "detalhes"}
              </summary>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-xs">
                {conflicts.map((msg, idx) => (
                  <li key={idx} className="break-words">
                    {msg}
                  </li>
                ))}
              </ul>
            </details>
            <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
              <Button asChild size="sm" variant="outline" className="w-full sm:w-auto">
                <Link href="/chat">
                  <MessageSquareText aria-hidden />
                  Resolver no Assistente
                </Link>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                className="w-full sm:w-auto"
                onClick={() => setReallocateOpen(true)}
              >
                <Shuffle aria-hidden />
                Rebalancear blocos flexíveis
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      ) : null}

      {/* Card de revisão de proposta pendente (requires_confirmation=True) */}
      {pendingProposal ? (
        <ProposalReviewPanel
          proposal={pendingProposal}
          timeZone={timeZone}
          goalsById={goalsById}
          busyAction={proposalBusy}
          actionError={proposalError}
          onConfirm={() => void handleConfirmProposal()}
          onReject={() => void handleRejectProposal()}
          onRecalculate={lastRequest ? () => void handleRecalculateProposal() : undefined}
          weekKeys={weekKeys}
          excludedDates={excludedStudyDates}
          onToggleExcludedDate={handleToggleExcludedDate}
        />
      ) : null}

      {/* Linha 2 do topo: seletor Hoje | Semana | Mês + controles compactos < Hoje > */}
      <Tabs
        value={viewMode}
        onValueChange={(value) => setViewMode(value as RoutineViewMode)}
        className="min-w-0 gap-3.5"
      >
        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
          <TabsList
            aria-label="Período da agenda"
            className="grid h-auto w-full grid-cols-3 sm:inline-flex sm:w-fit"
          >
            {VIEWS.map((view) => (
              <TabsTrigger
                key={view.value}
                value={view.value}
                className="min-h-11 px-3 sm:min-h-9 sm:px-4"
              >
                {view.label}
              </TabsTrigger>
            ))}
          </TabsList>

          <div className="flex min-w-0 items-center justify-between gap-2 sm:justify-end">
            <span
              title={periodLabel}
              className="min-w-0 truncate text-sm font-medium text-foreground tabular-nums"
            >
              {periodLabel}
            </span>

            <div className="flex shrink-0 items-center gap-1">
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                onClick={() => shiftPeriod(-1)}
                aria-label="Período anterior"
                className="shrink-0"
              >
                <ChevronLeft aria-hidden />
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={jumpToToday}
                className="shrink-0 px-2.5"
              >
                Hoje
              </Button>
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                onClick={() => shiftPeriod(1)}
                aria-label="Próximo período"
                className="shrink-0"
              >
                <ChevronRight aria-hidden />
              </Button>
            </div>
          </div>
        </div>

        {/* ==================== VISÃO SEMANA ==================== */}
        <TabsContent value="semana" className="flex min-w-0 flex-col gap-3.5">
          {/* Seletor semanal de 7 dias (Dom a Sáb) em grade fixa */}
          <div className="flex min-w-0 flex-col gap-2">
            {focusedWeekDay !== "all" ? (
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="text-muted-foreground">
                  Filtrando {formatDayHeader(focusedWeekDay).weekdayShort} ·{" "}
                  {formatDayHeader(focusedWeekDay).dayMonth}
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  className="shrink-0 text-primary"
                  onClick={() => setFocusedWeekDay("all")}
                >
                  Ver todos (7)
                </Button>
              </div>
            ) : null}

            <div
              className="grid grid-cols-7 gap-1 sm:gap-1.5"
              role="group"
              aria-label="Filtrar dia da semana"
            >
              {weekKeys.map((dayKey) => {
                const header = formatDayHeader(dayKey);
                const dayItems = itemsByDay[dayKey] ?? [];
                const dayProposed = proposedByDay[dayKey] ?? [];
                const count = dayItems.length + dayProposed.length;
                const hasDayConflict = dayItems.some((item) => itemHasConflict(item, conflicts));
                const isToday = dayKey === todayKey;
                const isSelected = focusedWeekDay === dayKey;

                return (
                  <button
                    key={dayKey}
                    type="button"
                    aria-pressed={isSelected}
                    aria-label={`${header.weekdayShort} ${header.dayMonth}${isToday ? " (Hoje)" : ""}${count > 0 ? `, ${count} ${count === 1 ? "item" : "itens"}` : ""}`}
                    onClick={() =>
                      setFocusedWeekDay((prev) => (prev === dayKey ? "all" : dayKey))
                    }
                    className={cn(
                      "flex min-h-14 min-w-0 flex-col items-center justify-center gap-0.5 rounded-lg border px-0.5 py-1.5 text-center transition-colors focus-visible:outline-2 focus-visible:outline-ring",
                      isSelected
                        ? "border-primary bg-primary text-primary-foreground shadow-xs"
                        : isToday
                          ? "border-primary/70 bg-accent/60 text-foreground hover:bg-accent"
                          : "border-border bg-card text-foreground hover:bg-muted",
                    )}
                  >
                    <span
                      className={cn(
                        "truncate text-[0.68rem] font-medium capitalize leading-none sm:text-xs",
                        isSelected ? "text-primary-foreground/85" : "text-muted-foreground",
                      )}
                    >
                      {header.weekdayShort.slice(0, 3)}
                    </span>
                    <span className="font-mono text-xs font-semibold leading-tight tabular-nums sm:text-sm">
                      {header.dayNumber}
                    </span>
                    <span className="flex h-3 items-center justify-center gap-0.5">
                      {hasDayConflict ? (
                        <span
                          aria-hidden
                          className={cn(
                            "size-1.5 rounded-full",
                            isSelected ? "bg-primary-foreground" : "bg-destructive",
                          )}
                        />
                      ) : count > 0 ? (
                        <span
                          className={cn(
                            "rounded-full px-1 font-mono text-[0.625rem] leading-none font-semibold tabular-nums",
                            isSelected
                              ? "bg-primary-foreground/20 text-primary-foreground"
                              : "bg-primary/15 text-primary",
                          )}
                        >
                          {count}
                        </span>
                      ) : isToday ? (
                        <span
                          aria-hidden
                          className={cn(
                            "size-1.5 rounded-full",
                            isSelected ? "bg-primary-foreground" : "bg-primary",
                          )}
                        />
                      ) : null}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Grade semanal de cartões responsivos (Mobile inalterado; Desktop expandido = 7 colunas estilo Planner) */}
          <div
            className={cn(
              "min-w-0",
              isPlannerDesktop && "lg:overflow-x-auto lg:pb-1 xl:overflow-x-visible xl:pb-0",
            )}
          >
            <div
              className={cn(
                "grid min-w-0 gap-3",
                focusedWeekDay === "all"
                  ? isPlannerDesktop
                    ? "grid-cols-1 md:grid-cols-2 lg:min-w-[68rem] lg:grid-cols-7 lg:gap-2 xl:min-w-0 xl:gap-2.5"
                    : "grid-cols-1 md:grid-cols-2"
                  : "grid-cols-1",
              )}
            >
              {visibleWeekKeys.map((dayKey) => {
                const header = formatDayHeader(dayKey);
                const dayItems = itemsByDay[dayKey] ?? [];
                const dayDisruptions = disruptionsByDay[dayKey] ?? [];
                const dayProposed = proposedByDay[dayKey] ?? [];
                const dayFree = freeWindowsByDay[dayKey] ?? [];
                const totalMins = computeOccupiedMinutes(dayItems);
                const load = getDayLoad(totalMins);
                const isToday = dayKey === todayKey;
                const isPastDay = dayKey < todayKey;

                return (
                  <Card
                    key={dayKey}
                    className={cn(
                      "min-w-0 [--card-spacing:--spacing(3.5)] sm:[--card-spacing:--spacing(4)]",
                      isPlannerDesktop && "lg:h-full lg:[--card-spacing:--spacing(2.5)]",
                      isToday && "border-primary/60 ring-1 ring-primary/20",
                      isPastDay && "opacity-75",
                    )}
                  >
                    <CardHeader className={cn("pb-2", isPlannerDesktop && "lg:pb-1.5")}>
                      <div
                        className={cn(
                          "flex min-w-0 flex-wrap items-center justify-between gap-2",
                          isPlannerDesktop && "lg:flex-nowrap lg:gap-1",
                        )}
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          <CardTitle
                            className={cn(
                              "truncate text-sm font-semibold",
                              isPlannerDesktop && "lg:text-xs",
                            )}
                          >
                            {header.weekdayShort} ·{" "}
                            <span className="font-mono tabular-nums">{header.dayMonth}</span>
                          </CardTitle>
                          {isToday ? (
                            <Badge
                              className={cn(
                                "bg-highlight font-semibold text-highlight-foreground",
                                isPlannerDesktop && "lg:hidden",
                              )}
                            >
                              Hoje
                            </Badge>
                          ) : null}
                          {isPastDay ? (
                            <Badge
                              variant="outline"
                              className={isPlannerDesktop ? "lg:hidden" : undefined}
                            >
                              Passado
                            </Badge>
                          ) : null}
                        </div>

                        <div className="flex shrink-0 items-center gap-1.5">
                          {load.level === "intensa" || load.level === "sobrecarga" ? (
                            <Badge
                              variant={load.badgeVariant}
                              className={isPlannerDesktop ? "lg:hidden" : undefined}
                            >
                              {load.label}
                            </Badge>
                          ) : null}
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            onClick={() => openCreateDialog(dayKey)}
                            aria-label={`Adicionar compromisso em ${header.dayMonth}`}
                          >
                            <Plus aria-hidden />
                          </Button>
                        </div>
                      </div>

                      {isPlannerDesktop &&
                      (isToday ||
                        isPastDay ||
                        load.level === "intensa" ||
                        load.level === "sobrecarga") ? (
                        <div className="hidden flex-wrap items-center gap-1 pt-1 lg:flex">
                          {isToday ? (
                            <Badge className="h-4 bg-highlight px-1.5 text-[0.65rem] font-semibold text-highlight-foreground">
                              Hoje
                            </Badge>
                          ) : null}
                          {isPastDay ? (
                            <Badge variant="outline" className="h-4 px-1.5 text-[0.65rem]">
                              Passado
                            </Badge>
                          ) : null}
                          {load.level === "intensa" || load.level === "sobrecarga" ? (
                            <Badge
                              variant={load.badgeVariant}
                              className="h-4 px-1.5 text-[0.65rem]"
                            >
                              {load.label}
                            </Badge>
                          ) : null}
                        </div>
                      ) : null}
                    </CardHeader>

                    <CardContent
                      className={cn(
                        "flex min-w-0 flex-col gap-2",
                        isPlannerDesktop && "lg:gap-1.5",
                      )}
                    >
                      {(() => {
                        const timeline = buildDayTimeline(
                          dayKey,
                          dayItems,
                          dayDisruptions,
                          dayProposed,
                          dayFree,
                          showFreeWindows,
                        );
                        if (timeline.length === 0) {
                          return (
                            <p
                              className={cn(
                                "rounded-md border border-dashed px-3 py-3 text-center text-xs text-muted-foreground",
                                isPlannerDesktop && "lg:px-2 lg:py-4 lg:text-[0.72rem]",
                              )}
                            >
                              Sem compromissos neste dia.
                            </p>
                          );
                        }
                        return timeline.map((entry) => {
                          if (entry.kind === "item") {
                            return (
                              <ScheduleSlotCard
                                key={entry.key}
                                item={entry.item}
                                timeZone={timeZone}
                                hasConflict={itemHasConflict(entry.item, conflicts)}
                                isPast={
                                  nowMs > 0 && new Date(entry.item.end).getTime() <= nowMs
                                }
                                plannerDesktop={isPlannerDesktop}
                                onSelect={openEditDialog}
                              />
                            );
                          }
                          if (entry.kind === "disruption") {
                            return (
                              <ProposedDisruptionCard
                                key={entry.key}
                                slot={entry.slot}
                                timeZone={timeZone}
                                plannerDesktop={isPlannerDesktop}
                              />
                            );
                          }
                          if (entry.kind === "proposed") {
                            return (
                              <ProposedSlotCard
                                key={entry.key}
                                block={entry.block}
                                timeZone={timeZone}
                                plannerDesktop={isPlannerDesktop}
                              />
                            );
                          }
                          return (
                            <FreeWindowCard
                              key={entry.key}
                              window={entry.window}
                              timeZone={timeZone}
                              plannerDesktop={isPlannerDesktop}
                              onQuickAdd={openCreateFromFreeWindow}
                            />
                          );
                        });
                      })()}
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          </div>

          {/* Rodapé único discreto de sono protegido na Visão Semana */}
          <div
            role="region"
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slot-sleep/40 bg-slot-sleep-bg/60 px-3 py-2 text-xs text-slot-sleep-fg"
            aria-label={`Sono protegido todos os dias das ${sleepStart} às ${sleepEnd}`}
          >
            <span className="inline-flex flex-wrap items-center gap-1.5">
              <Moon aria-hidden className="size-3.5 shrink-0" />
              <span>
                Sono protegido todos os dias:{" "}
                <span className="font-mono font-semibold tabular-nums">
                  {sleepStart} – {sleepEnd}
                </span>
              </span>
            </span>
            <Link
              href="/ajustes"
              className="inline-flex min-h-11 shrink-0 items-center font-medium underline underline-offset-4 hover:opacity-80 sm:min-h-8"
            >
              Ajustar
            </Link>
          </div>
        </TabsContent>

        {/* ==================== VISÃO HOJE ==================== */}
        <TabsContent value="hoje" className="flex min-w-0 flex-col gap-3">
          {(() => {
            const dayItems = itemsByDay[anchorDateKey] ?? [];
            const dayDisruptions = disruptionsByDay[anchorDateKey] ?? [];
            const dayProposed = proposedByDay[anchorDateKey] ?? [];
            const dayFree = freeWindowsByDay[anchorDateKey] ?? [];
            const totalMins = computeOccupiedMinutes(dayItems);
            const load = getDayLoad(totalMins);

            return (
              <Card className="min-w-0 [--card-spacing:--spacing(3.5)] sm:[--card-spacing:--spacing(4)]">
                <CardHeader className="pb-3">
                  <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
                    <CardTitle className="min-w-0 break-words text-base">
                      {formatDayHeader(anchorDateKey).fullLabel}
                    </CardTitle>
                    <Badge variant={load.badgeVariant}>{load.label}</Badge>
                  </div>
                </CardHeader>

                <CardContent className="flex min-w-0 flex-col gap-2.5">
                  {(() => {
                    const timeline = buildDayTimeline(
                      anchorDateKey,
                      dayItems,
                      dayDisruptions,
                      dayProposed,
                      dayFree,
                      showFreeWindows,
                    );
                    if (timeline.length === 0) {
                      return (
                        <EmptyState
                          icon={CalendarDays}
                          title="Dia livre"
                          description="Nenhum compromisso registrado nesta data. Use o botão abaixo para agendar."
                          action={
                            <Button
                              type="button"
                              onClick={() => openCreateDialog(anchorDateKey)}
                            >
                              <Plus aria-hidden />
                              Adicionar compromisso
                            </Button>
                          }
                        />
                      );
                    }
                    return timeline.map((entry) => {
                      if (entry.kind === "item") {
                        return (
                          <ScheduleSlotCard
                            key={entry.key}
                            item={entry.item}
                            timeZone={timeZone}
                            hasConflict={itemHasConflict(entry.item, conflicts)}
                            isPast={
                              nowMs > 0 && new Date(entry.item.end).getTime() <= nowMs
                            }
                            onSelect={openEditDialog}
                          />
                        );
                      }
                      if (entry.kind === "disruption") {
                        return (
                          <ProposedDisruptionCard
                            key={entry.key}
                            slot={entry.slot}
                            timeZone={timeZone}
                          />
                        );
                      }
                      if (entry.kind === "proposed") {
                        return (
                          <ProposedSlotCard
                            key={entry.key}
                            block={entry.block}
                            timeZone={timeZone}
                          />
                        );
                      }
                      return (
                        <FreeWindowCard
                          key={entry.key}
                          window={entry.window}
                          timeZone={timeZone}
                          onQuickAdd={openCreateFromFreeWindow}
                        />
                      );
                    });
                  })()}

                  <div className="pt-2">
                    <ProtectedSleepCard preferences={schedule.preferences} />
                  </div>
                </CardContent>
              </Card>
            );
          })()}
        </TabsContent>

        {/* ==================== VISÃO MÊS ==================== */}
        <TabsContent value="mes" className="flex min-w-0 flex-col gap-3">
          <Card className="min-w-0 [--card-spacing:--spacing(3.5)] sm:[--card-spacing:--spacing(4)]">
            <CardHeader className="pb-3">
              <CardTitle className="text-base">{monthGrid.monthLabel}</CardTitle>
            </CardHeader>
            <CardContent className="px-2 sm:px-(--card-spacing)">
              <div className="grid grid-cols-7 gap-1 text-center text-[0.7rem] font-semibold text-muted-foreground sm:text-xs">
                {WEEKDAY_HEADERS.map((label) => (
                  <div key={label} className="min-w-0 truncate py-1">
                    {label}
                  </div>
                ))}
              </div>
              <div className="mt-1 grid grid-cols-7 gap-1">
                {monthGrid.days.map((dayKey) => {
                  const inMonth = dayKey.startsWith(monthGrid.currentMonthPrefix);
                  const isToday = dayKey === todayKey;
                  const isPastDay = dayKey < todayKey;
                  const dayItems = itemsByDay[dayKey] ?? [];
                  const dayProposed = proposedByDay[dayKey] ?? [];
                  const dayDeadlines = goalDeadlinesByDay[dayKey] ?? [];
                  const hasDayConflict =
                    !isPastDay && dayItems.some((item) => itemHasConflict(item, conflicts));

                  const ariaParts: string[] = [
                    `${formatDayHeader(dayKey).fullLabel}${isToday ? " (Hoje)" : ""}`,
                  ];
                  if (dayItems.length > 0) {
                    ariaParts.push(
                      `${dayItems.length} ${dayItems.length === 1 ? "compromisso" : "compromissos"}`,
                    );
                  }
                  if (dayProposed.length > 0) {
                    ariaParts.push(
                      `${dayProposed.length} ${dayProposed.length === 1 ? "proposta" : "propostas"}`,
                    );
                  }
                  if (dayDeadlines.length > 0) {
                    ariaParts.push(`Prazo: ${dayDeadlines.map((g) => g.title).join(", ")}`);
                  }
                  if (hasDayConflict) {
                    ariaParts.push("Conflito detectado");
                  }
                  if (ariaParts.length === 1) {
                    ariaParts.push("Sem compromissos");
                  }

                  return (
                    <button
                      key={dayKey}
                      type="button"
                      aria-label={ariaParts.join(", ")}
                      onClick={() => {
                        setSelectedDateKey(dayKey);
                        setViewMode("hoje");
                      }}
                      className={cn(
                        "flex min-h-12 min-w-0 flex-col items-center justify-between rounded-md border p-1.5 text-center transition-colors hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring sm:min-h-14",
                        !inMonth && "opacity-45",
                        inMonth && isPastDay && "opacity-75",
                        isToday && "border-primary bg-accent/50",
                        hasDayConflict && "border-destructive",
                      )}
                    >
                      <span className="font-mono text-xs font-semibold tabular-nums">
                        {dayKey.slice(8, 10)}
                      </span>
                      <span
                        aria-hidden
                        className="flex h-2 items-center justify-center gap-1"
                      >
                        {dayItems.length > 0 ? (
                          <span
                            className={cn(
                              "size-1.5 rounded-full",
                              isPastDay ? "bg-muted-foreground/60" : "bg-slot-class",
                            )}
                          />
                        ) : null}
                        {dayProposed.length > 0 ? (
                          <span className="size-1.5 rounded-full bg-slot-study-proposed" />
                        ) : null}
                        {dayDeadlines.length > 0 ? (
                          <span className="size-1.5 rounded-full bg-warning" />
                        ) : null}
                        {hasDayConflict ? (
                          <span className="size-1.5 rounded-full bg-destructive" />
                        ) : null}
                      </span>
                    </button>
                  );
                })}
              </div>

              <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t pt-2.5 text-xs text-muted-foreground">
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden className="size-1.5 rounded-full bg-slot-class" />
                  Compromisso
                </span>
                {proposedBlocks.length > 0 ? (
                  <span className="inline-flex items-center gap-1.5">
                    <span aria-hidden className="size-1.5 rounded-full bg-slot-study-proposed" />
                    Proposta
                  </span>
                ) : null}
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden className="size-1.5 rounded-full bg-warning" />
                  Prazo / meta
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden className="size-1.5 rounded-full bg-destructive" />
                  Conflito
                </span>
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {/* Drawer de Metas de estudo, Otimização e Imprevistos (acessível direto do topo) */}
      <Sheet open={plannerSheetOpen} onOpenChange={setPlannerSheetOpen}>
        <SheetContent
          side="right"
          className="data-[side=right]:w-full gap-0 overflow-y-auto overscroll-contain sm:data-[side=right]:max-w-md pt-[env(safe-area-inset-top)] pb-[calc(1rem+env(safe-area-inset-bottom))]"
        >
          <SheetHeader className="border-b pb-3 pr-12">
            <SheetTitle className="flex items-center gap-2">
              <Sparkles aria-hidden className="size-4 text-primary" />
              Metas &amp; Otimização
            </SheetTitle>
            <SheetDescription>
              Cadastre metas de estudo ou entregas para o Vezo distribuir nos seus espaços livres,
              ou registre um imprevisto sem mover compromissos fixos.
            </SheetDescription>
          </SheetHeader>
          <div className="p-4">
            <GoalsPanel
              embedded
              goals={goals}
              timeZone={timeZone}
              anchorDateKey={anchorDateKey}
              isPastWeek={planningWindow.isPastWeek}
              optimizing={optimizing}
              optimizeError={optimizeError}
              onAddGoal={(goal) => void handleAddGoal(goal)}
              onRemoveGoal={(goalId) => void handleRemoveGoal(goalId)}
              onOptimize={() => void handleOptimizeWeek()}
              onOpenReallocate={() => {
                setPlannerSheetOpen(false);
                setReallocateOpen(true);
              }}
            />
          </div>
        </SheetContent>
      </Sheet>

      {/* Modal CRUD de Compromissos e Metas de Estudo */}
      <ScheduleItemDialog
        open={itemDialogOpen}
        onOpenChange={setItemDialogOpen}
        preferences={schedule.preferences}
        editingItem={editingItem}
        editingRule={
          editingItem?.rule_id
            ? (schedule.rules?.find((rule) => rule.rule_id === editingItem.rule_id) ?? null)
            : null
        }
        initialDraft={itemDraft}
        onAddGoal={(goal) => void handleAddGoal(goal)}
        onSaved={(msg) => {
          setFeedback({
            variant: "success",
            title: "Agenda atualizada",
            description: msg,
          });
          triggerReload();
        }}
      />

      {/* Modal de Rebalanceamento / Simulação de Imprevisto */}
      <ReallocateDialog
        open={reallocateOpen}
        onOpenChange={setReallocateOpen}
        preferences={schedule.preferences}
        horizon={planningWindow.horizon}
        defaultDateKey={anchorDateKey < todayKey ? todayKey : anchorDateKey}
        studyGoals={goals}
        onProposalReady={(proposal, req) => {
          setPendingProposal(proposal);
          setLastRequest({ type: "reallocate", payload: req });
          setProposalError(null);
          setFeedback(null);
        }}
      />
    </div>
  );
}

const noopSubscribe = () => () => {};
const formatToday = () =>
  new Intl.DateTimeFormat("pt-BR", { weekday: "long", day: "numeric", month: "long" }).format(
    new Date(),
  );

/** Data de hoje no fuso do navegador; vazio no prerender (evita divergência de hidratação). */
function useTodayLabel(): string {
  return useSyncExternalStore(noopSubscribe, formatToday, () => "");
}

function useTodayKey(timeZone: string): string {
  return useSyncExternalStore(
    noopSubscribe,
    () => toDateKey(new Date(), timeZone),
    () => "2026-11-23",
  );
}

function useNowMs(): number {
  const [nowMs, setNowMs] = useState(0);
  useEffect(() => {
    const sync = () => setNowMs(Date.now());
    const init = window.setTimeout(sync, 0);
    const interval = window.setInterval(sync, 60_000);
    return () => {
      window.clearTimeout(init);
      window.clearInterval(interval);
    };
  }, []);
  return nowMs;
}
