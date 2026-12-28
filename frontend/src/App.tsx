import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  cancelConversation,
  clearConversation,
  createConversation,
  deleteConversation,
  endConversation,
  getConversation,
  getSettings,
  listConversations,
  listWorkspaceFiles,
  putSettings,
  renameConversation,
  sendPresence,
  streamMessage,
} from "./api";
import { useAuth } from "./auth";
import { BrowserPanel } from "./components/BrowserPanel";
import { ChatView } from "./components/ChatView";
import { Composer } from "./components/Composer";
import { LoginPage } from "./components/LoginPage";
import { ModelSelect } from "./components/ModelSelect";
import { SettingsPanel } from "./components/SettingsPanel";
import { Sidebar } from "./components/Sidebar";
import { StatusBar, TurnNotice } from "./components/StatusBar";
import { WorkspacePanel } from "./components/WorkspacePanel";
import { timelineFromDetail } from "./timeline";
import type { StreamEvent, TimelineItem } from "./types";

const headerButton =
  "rounded-lg px-2.5 py-1.5 text-sm whitespace-nowrap text-muted enabled:hover:bg-raised enabled:hover:text-paper disabled:opacity-40";

const PRESENCE_INTERVAL_MS = 20_000;

export default function App() {
  const { username, loading, logout } = useAuth();
  const queryClient = useQueryClient();
  const [activeId, setActiveId] = useState<string | null>(null);
  // The chat on screen, for stream events that arrive after switching chats.
  const activeIdRef = useRef(activeId);
  activeIdRef.current = activeId;
  // Replies being streamed to this page, by chat id.
  const [liveItems, setLiveItems] = useState<Record<string, TimelineItem[]>>({});
  const [stepsUsed, setStepsUsed] = useState(0);
  const [liveContext, setLiveContext] = useState<{
    tokens: number;
    estimated: boolean;
  } | null>(null);
  const [budgetHit, setBudgetHit] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // How far /ralph is, shown while it works.
  const [progress, setProgress] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [ending, setEnding] = useState(false);
  const [workspaceOpen, setWorkspaceOpen] = useState(false);
  const [browserOpen, setBrowserOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  const conversationsQuery = useQuery({
    queryKey: ["conversations"],
    queryFn: listConversations,
    enabled: Boolean(username),
  });

  const conversationQuery = useQuery({
    queryKey: ["conversation", activeId],
    queryFn: () => getConversation(activeId!),
    enabled: Boolean(username && activeId),
    // Follow a reply that started before this page was opened.
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
  });

  const settingsQuery = useQuery({
    queryKey: ["settings"],
    queryFn: getSettings,
    enabled: Boolean(username),
  });

  const filesQuery = useQuery({
    queryKey: ["workspace-files"],
    queryFn: listWorkspaceFiles,
    enabled: Boolean(username),
  });

  const storedItems = useMemo(
    () => (conversationQuery.data ? timelineFromDetail(conversationQuery.data) : []),
    [conversationQuery.data],
  );
  const streamed = activeId ? liveItems[activeId] : undefined;
  const items = streamed ?? storedItems;
  const runningInBackground = !streamed && Boolean(conversationQuery.data?.running);
  const running = Boolean(streamed) || runningInBackground;
  const lastItem = items.at(-1);
  const runningTool =
    running && lastItem?.kind === "tool" && lastItem.card.running ? lastItem.card.name : null;

  useEffect(() => {
    if (!username) return;
    const report = () => {
      // A missed call is fine; the next one makes up for it.
      sendPresence().catch(() => undefined);
    };
    report();
    const timer = setInterval(report, PRESENCE_INTERVAL_MS);
    // Browsers slow timers down in hidden tabs, so also report on return.
    document.addEventListener("visibilitychange", report);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", report);
    };
  }, [username]);

  useEffect(() => {
    if (!runningInBackground) return;
    // Runs when the background reply ends: it may have changed these.
    return () => {
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
      void queryClient.invalidateQueries({ queryKey: ["workspace-files"] });
    };
  }, [runningInBackground, queryClient]);

  const createMutation = useMutation({
    mutationFn: createConversation,
    onSuccess: async (conversation) => {
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      setActiveId(conversation.id);
      setLiveContext(null);
      setNotice(null);
      setError(null);
    },
  });

  // The model is a user setting, so it applies to every chat from the next message on.
  const modelMutation = useMutation({
    mutationFn: async (model: string) => {
      const current = await getSettings();
      return putSettings({ ...current, model });
    },
    onSuccess: (next) => {
      setError(null);
      queryClient.setQueryData(["settings"], next);
    },
    onError: (err) => setError(err instanceof Error ? err.message : "Could not change the model"),
  });

  if (loading) {
    return <div className="flex h-full items-center justify-center text-muted">Loading…</div>;
  }
  if (!username) {
    return <LoginPage />;
  }

  async function openConversation(id: string) {
    setActiveId(id);
    setError(null);
    setNotice(null);
    setProgress(null);
    setBudgetHit(false);
    setStepsUsed(0);
    setLiveContext(null);
  }

  //Handle Send Messages Front
  async function handleSend(content: string) {
    if (content === "/end") {
      setError(null);
      setNotice(activeId ? null : "There is no open chat to end.");
      await handleEnd();
      return;
    }
    if (content === "/clear") {
      await handleClear();
      return;
    }

    let conversationId = activeId;
    if (!conversationId) {
      const created = await createConversation();
      conversationId = created.id;
      setActiveId(created.id);
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
    }

    const chatId = conversationId;
    const onScreen = () => activeIdRef.current === chatId;
    activeIdRef.current = chatId;
    const showItems = (next: TimelineItem[]) =>
      setLiveItems((current) => ({ ...current, [chatId]: next }));

    setError(null);
    setNotice(null);
    setProgress(null);
    setBudgetHit(false);
    setStepsUsed(0);
    setLiveContext(null);

    let nextItems: TimelineItem[] = [...items, { kind: "user", content }];
    showItems(nextItems);

    try {
      await streamMessage(chatId, content, (event: StreamEvent) => {
        if (event.type === "tool_call" && event.call_id && event.name) {
          nextItems = [
            ...nextItems,
            {
              kind: "tool",
              card: {
                call_id: event.call_id,
                name: event.name,
                args: event.args ?? {},
                running: true,
              },
            },
          ];
          showItems(nextItems);
        } else if (event.type === "tool_result" && event.call_id) {
          nextItems = nextItems.map((item) =>
            item.kind === "tool" && item.card.call_id === event.call_id
              ? {
                  kind: "tool",
                  card: {
                    ...item.card,
                    result: event.result,
                    duration_ms: event.duration_ms,
                    running: false,
                  },
                }
              : item,
          );
          showItems(nextItems);
        } else if (event.type === "assistant_message" && event.content) {
          nextItems = [...nextItems, { kind: "assistant", content: event.content }];
          showItems(nextItems);
        } else if (event.type === "ralph_continuation" && event.content) {
          nextItems = [...nextItems, { kind: "user", content: event.content }];
          showItems(nextItems);
          if (onScreen()) setProgress(event.message ?? null);
        } else if (!onScreen()) {
          // The rest is shown around the chat, which is now a different one.
        } else if (event.type === "budget_hit") {
          setBudgetHit(true);
        } else if (event.type === "context_usage") {
          setLiveContext({
            tokens: event.prompt_tokens ?? 0,
            estimated: Boolean(event.estimated),
          });
        } else if (event.type === "turn_finished") {
          setStepsUsed(event.steps_used ?? 0);
        } else if (event.type === "error") {
          setError(event.message ?? "Turn failed");
        } else if (event.type === "notice" && event.message) {
          setNotice(event.message);
        }
      });
    } catch (err) {
      if (onScreen()) setError(err instanceof Error ? err.message : "Turn failed");
    } finally {
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      await queryClient.invalidateQueries({ queryKey: ["conversation", chatId] });
      await queryClient.invalidateQueries({ queryKey: ["workspace-files"] });
      setLiveItems(({ [chatId]: _finished, ...others }) => others);
      if (onScreen()) setLiveContext(null);
    }
  }

  async function handleStop() {
    if (!activeId) return;
    try {
      await cancelConversation(activeId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not stop the turn");
    }
  }

  async function handleClear() {
    setError(null);
    setNotice(null);
    if (!activeId || items.length === 0) {
      setNotice("There is nothing to clear.");
      return;
    }
    const question =
      "Delete all messages in this chat? This cannot be undone. Files, memory and skills stay.";
    if (!window.confirm(question)) return;
    const chatId = activeId;
    try {
      await clearConversation(chatId);
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      await queryClient.invalidateQueries({ queryKey: ["conversation", chatId] });
      if (activeIdRef.current !== chatId) return;
      setBudgetHit(false);
      setStepsUsed(0);
      setLiveContext(null);
      setNotice("Chat cleared.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not clear the chat");
    }
  }

  async function handleEnd() {
    if (!activeId || ending) return;
    setEnding(true);
    try {
      const result = await endConversation(activeId);
      setNotice(result.message);
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      await queryClient.invalidateQueries({ queryKey: ["conversation", activeId] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not end session");
    } finally {
      setEnding(false);
    }
  }

  return (
    <div className="relative flex h-full">
      <Sidebar
        conversations={conversationsQuery.data ?? []}
        activeId={activeId}
        username={username}
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
        onNew={() => {
          setMenuOpen(false);
          createMutation.mutate();
        }}
        onOpen={(id) => {
          setMenuOpen(false);
          void openConversation(id);
        }}
        onRename={async (id, title) => {
          await renameConversation(id, title);
          await queryClient.invalidateQueries({ queryKey: ["conversations"] });
        }}
        onDelete={async (id) => {
          await deleteConversation(id);
          if (activeId === id) {
            setActiveId(null);
          }
          await queryClient.invalidateQueries({ queryKey: ["conversations"] });
        }}
        onLogout={() => logout()}
        onSettings={() => {
          setMenuOpen(false);
          setSettingsOpen(true);
        }}
      />
      <main className="flex min-w-0 flex-1 flex-col bg-ink">
        <header className="flex flex-wrap items-center gap-1 px-3 py-3 md:px-5">
          <button onClick={() => setMenuOpen(true)} className={`${headerButton} md:hidden`}>
            Chats
          </button>
          <div className="min-w-0 flex-1 basis-40">
            <h1 className="truncate text-[15px] font-medium">
              <bdi>{conversationQuery.data?.title ?? "New chat"}</bdi>
            </h1>
            {settingsQuery.data && (
              <ModelSelect
                className="-ml-1 max-w-full cursor-pointer truncate rounded bg-transparent py-0.5 pr-1 text-xs text-muted hover:text-paper"
                value={settingsQuery.data.model}
                disabled={modelMutation.isPending}
                onChange={(model) => modelMutation.mutate(model)}
              />
            )}
          </div>
          <div className="flex items-center gap-1">
            <button onClick={() => setBrowserOpen(true)} className={headerButton}>
              Browser
            </button>
            <button
              onClick={() => {
                setWorkspaceOpen(true);
                void queryClient.invalidateQueries({ queryKey: ["workspace-files"] });
              }}
              className={headerButton}
            >
              Workspace
            </button>
            <button
              onClick={handleEnd}
              disabled={!activeId || running || ending}
              className={headerButton}
            >
              {ending ? "Ending…" : "End session"}
            </button>
          </div>
        </header>
        <ChatView items={items} thinking={running} runningTool={runningTool} />
        <div className="shrink-0 overflow-hidden px-3 pb-4 [scrollbar-gutter:stable] md:px-5">
          <div className="mx-auto max-w-[1100px]">
            <TurnNotice
              budgetHit={budgetHit && !running}
              error={error}
              notice={running ? progress : notice}
            />
            <Composer disabled={running} onSend={handleSend} onStop={handleStop} />
            <StatusBar
              stepsUsed={stepsUsed}
              stepBudget={settingsQuery.data?.step_budget ?? 25}
              contextTokens={
                liveContext?.tokens ?? conversationQuery.data?.context_tokens ?? 0
              }
              contextLimit={
                conversationQuery.data?.context_limit ??
                settingsQuery.data?.context_limit ??
                60_000
              }
              contextEstimated={
                liveContext?.estimated ?? conversationQuery.data?.context_estimated ?? true
              }
            />
          </div>
        </div>
      </main>
      <SettingsPanel open={settingsOpen} onClose={() => setSettingsOpen(false)} />
      <BrowserPanel
        open={browserOpen}
        conversationId={activeId}
        onClose={() => setBrowserOpen(false)}
      />
      <WorkspacePanel
        open={workspaceOpen}
        files={filesQuery.data ?? []}
        filesLoading={filesQuery.isLoading}
        filesError={filesQuery.error instanceof Error ? filesQuery.error.message : null}
        onClose={() => setWorkspaceOpen(false)}
        onFilesChanged={() => {
          void queryClient.invalidateQueries({ queryKey: ["workspace-files"] });
        }}
      />
    </div>
  );
}
