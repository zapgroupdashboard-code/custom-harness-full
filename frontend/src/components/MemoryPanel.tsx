import { useEffect, useState } from "react";
import { previewWorkspaceFile } from "../api";

type Tab = "plan" | "memory";

async function loadText(path: string): Promise<string> {
  try {
    const result = await previewWorkspaceFile(path);
    return result.truncated
      ? `${result.content}\n\n[truncated]`
      : result.content;
  } catch (err) {
    const message = err instanceof Error ? err.message : "Could not load file";
    if (message === "File not found") {
      return path === "plan.md" ? "No plan yet." : "No memory file yet.";
    }
    throw err;
  }
}

export function MemoryPanel({
  open,
  tab,
}: {
  open: boolean;
  tab: Tab;
}) {
  const [plan, setPlan] = useState("");
  const [memory, setMemory] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError(null);
    Promise.all([loadText("plan.md"), loadText("AGENTS.md")])
      .then(([nextPlan, nextMemory]) => {
        setPlan(nextPlan);
        setMemory(nextMemory);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Could not load plan and memory");
      })
      .finally(() => setLoading(false));
  }, [open]);

  if (!open) return null;

  const content = tab === "plan" ? plan : memory;

  return (
    <>
      <p className="mt-4 text-sm text-muted">
        {tab === "plan"
          ? "The current task list, from plan.md."
          : "What the agent remembers between sessions, from AGENTS.md."}
      </p>
      {loading && <p className="mt-4 text-sm text-muted">Loading…</p>}
      {error && <p className="mt-4 text-sm text-danger">{error}</p>}
      {!loading && !error && (
        <pre className="mt-4 overflow-auto whitespace-pre-wrap rounded-xl border border-line bg-ink p-3 font-mono text-xs text-paper">
          {content}
        </pre>
      )}
    </>
  );
}
