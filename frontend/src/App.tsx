import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";
import {
  cancelConversation,
  createConversation,
  deleteConversation,
  endConversation,
  getConversation,
  getSettings,
  listConversations,
  listWorkspaceFiles,
  renameConversation,
  streamMessage,
} from "./api";
import { useAuth } from "./auth";
import { ChatView } from "./components/ChatView";
import { Composer } from "./components/Composer";
import { FilesPanel } from "./components/FilesPanel";
import { LoginPage } from "./components/LoginPage";
import { MemoryPanel } from "./components/MemoryPanel";
import { SettingsPanel } from "./components/SettingsPanel";
import { SkillsPanel } from "./components/SkillsPanel";
import { Sidebar } from "./components/Sidebar";
import { StatusBar } from "./components/StatusBar";
import { timelineFromDetail } from "./timeline";
import type { StreamEvent, TimelineItem } from "./types";

export default function App() {
  const { username, loading, logout } = useAuth();
  const queryClient = useQueryClient();
  const runningIdRef = useRef<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [liveItems, setLiveItems] = useState<TimelineItem[] | null>(null);
  const [running, setRunning] = useState(false);
  const [runningTool, setRunningTool] = useState<string | null>(null);
  const [stepsUsed, setStepsUsed] = useState(0);
  const [liveContext, setLiveContext] = useState<{
    tokens: number;
    estimated: boolean;
  } | null>(null);
  const [budgetHit, setBudgetHit] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [memoryOpen, setMemoryOpen] = useState(false);
  const [skillsOpen, setSkillsOpen] = useState(false);

  const conversationsQuery = useQuery({
    queryKey: ["conversations"],
    queryFn: listConversations,
    enabled: Boolean(username),
  });

  const conversationQuery = useQuery({
    queryKey: ["conversation", activeId],
    queryFn: () => getConversation(activeId!),
    enabled: Boolean(username && activeId),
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
  const items = liveItems ?? storedItems;

  const createMutation = useMutation({
    mutationFn: createConversation,
    onSuccess: async (conversation) => {
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      setActiveId(conversation.id);
      setLiveItems([]);
      setLiveContext(null);
      setNotice(null);
      setError(null);
    },
  });

  if (loading) {
    return <div className="flex h-full items-center justify-center text-muted">Loading…</div>;
  }
  if (!username) {
    return <LoginPage />;
  }

  async function openConversation(id: string) {
    setActiveId(id);
    setLiveItems(null);
    setError(null);
    setNotice(null);
    setBudgetHit(false);
    setStepsUsed(0);
    setLiveContext(null);
  }

  async function handleSend(content: string) {
    let conversationId = activeId;
    if (!conversationId) {
      const created = await createConversation();
      conversationId = created.id;
      setActiveId(created.id);
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
    }

    runningIdRef.current = conversationId;
    setRunning(true);
    setRunningTool(null);
    setError(null);
    setNotice(null);
    setBudgetHit(false);
    setStepsUsed(0);
    setLiveContext(null);

    let nextItems = [...(liveItems ?? storedItems), { kind: "user" as const, content }];
    setLiveItems(nextItems);

    try {
      await streamMessage(conversationId, content, (event: StreamEvent) => {
        if (event.type === "tool_call" && event.call_id && event.name) {
          setRunningTool(event.name);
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
          setLiveItems(nextItems);
        } else if (event.type === "tool_result" && event.call_id) {
          setRunningTool(null);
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
          setLiveItems(nextItems);
        } else if (event.type === "assistant_message" && event.content) {
          nextItems = [...nextItems, { kind: "assistant", content: event.content }];
          setLiveItems(nextItems);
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
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      await queryClient.invalidateQueries({ queryKey: ["conversation", conversationId] });
      await queryClient.invalidateQueries({ queryKey: ["workspace-files"] });
      setLiveItems(null);
      setLiveContext(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Turn failed");
    } finally {
      runningIdRef.current = null;
      setRunning(false);
      setRunningTool(null);
    }
  }

  async function handleStop() {
    const conversationId = runningIdRef.current ?? activeId;
    if (!conversationId) return;
    try {
      await cancelConversation(conversationId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not stop the turn");
    }
  }

  async function handleEnd() {
    if (!activeId) return;
    try {
      const result = await endConversation(activeId);
      setNotice(result.message);
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      await queryClient.invalidateQueries({ queryKey: ["conversation", activeId] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not end session");
    }
  }

  return (
    <div className="relative flex h-full">
      <Sidebar
        conversations={conversationsQuery.data ?? []}
        activeId={activeId}
        username={username}
        onNew={() => createMutation.mutate()}
        onOpen={openConversation}
        onRename={async (id, title) => {
          await renameConversation(id, title);
          await queryClient.invalidateQueries({ queryKey: ["conversations"] });
        }}
        onDelete={async (id) => {
          await deleteConversation(id);
          if (activeId === id) {
            setActiveId(null);
            setLiveItems(null);
          }
          await queryClient.invalidateQueries({ queryKey: ["conversations"] });
        }}
        onLogout={() => logout()}
        onSettings={() => setSettingsOpen(true)}
      />
      <main className="flex min-w-0 flex-1 flex-col bg-ink">
        <header className="flex items-center justify-between border-b border-line px-6 py-3">
          <div>
            <div className="text-sm font-medium">
              {conversationQuery.data?.title ?? "New chat"}
            </div>
            <div className="font-mono text-[11px] text-muted">
              {conversationQuery.data?.model ?? settingsQuery.data?.model ?? ""}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setMemoryOpen(true)}
              className="rounded-lg border border-line px-3 py-1.5 text-sm text-paper"
            >
              Plan
            </button>
            <button
              onClick={() => setSkillsOpen(true)}
              className="rounded-lg border border-line px-3 py-1.5 text-sm text-paper"
            >
              Skills
            </button>
            <button
              onClick={() => {
                setFilesOpen(true);
                void queryClient.invalidateQueries({ queryKey: ["workspace-files"] });
              }}
              className="rounded-lg border border-line px-3 py-1.5 text-sm text-paper"
            >
              Files
            </button>
            <button
              onClick={handleEnd}
              disabled={!activeId || running}
              className="rounded-lg border border-line px-3 py-1.5 text-sm text-paper disabled:opacity-40"
            >
              End session
            </button>
          </div>
        </header>
        <ChatView items={items} thinking={running} runningTool={runningTool} />
        <StatusBar
          stepsUsed={stepsUsed}
          stepBudget={settingsQuery.data?.step_budget ?? 25}
          budgetHit={budgetHit}
          error={error}
          notice={notice}
          thinking={running}
          runningTool={runningTool}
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
        <Composer disabled={running} onSend={handleSend} onStop={handleStop} />
      </main>
      <SettingsPanel open={settingsOpen} onClose={() => setSettingsOpen(false)} />
      <FilesPanel
        open={filesOpen}
        files={filesQuery.data ?? []}
        loading={filesQuery.isLoading}
        error={filesQuery.error instanceof Error ? filesQuery.error.message : null}
        onClose={() => setFilesOpen(false)}
        onChanged={() => {
          void queryClient.invalidateQueries({ queryKey: ["workspace-files"] });
        }}
      />
      <MemoryPanel open={memoryOpen} onClose={() => setMemoryOpen(false)} />
      <SkillsPanel open={skillsOpen} onClose={() => setSkillsOpen(false)} />
    </div>
  );
}
