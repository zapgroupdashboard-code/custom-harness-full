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
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<Tab>("plan");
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
    <div className="absolute inset-0 z-10 flex items-center justify-center bg-ink/70 p-4">
      <div className="flex max-h-[80vh] w-full max-w-2xl flex-col rounded-2xl border border-line bg-panel p-6">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold">Plan and memory</h2>
          <button type="button" className="text-sm text-muted" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="mt-2 text-sm text-muted">
          Shared workspace files. `plan.md` is the current task list. `AGENTS.md` is durable memory.
        </p>
        <div className="mt-4 flex gap-2">
          <button
            type="button"
            onClick={() => setTab("plan")}
            className={`rounded-lg px-3 py-1.5 text-sm ${
              tab === "plan" ? "bg-copper text-ink" : "border border-line text-paper"
            }`}
          >
            Plan
          </button>
          <button
            type="button"
            onClick={() => setTab("memory")}
            className={`rounded-lg px-3 py-1.5 text-sm ${
              tab === "memory" ? "bg-copper text-ink" : "border border-line text-paper"
            }`}
          >
            Memory
          </button>
        </div>
        {loading && <p className="mt-4 text-sm text-muted">Loading…</p>}
        {error && <p className="mt-4 text-sm text-danger">{error}</p>}
        {!loading && !error && (
          <pre className="mt-4 overflow-auto whitespace-pre-wrap rounded-xl border border-line bg-ink p-3 font-mono text-xs text-paper">
            {content}
          </pre>
        )}
      </div>
    </div>
  );
}
