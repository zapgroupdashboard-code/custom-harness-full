import { useState } from "react";
import { downloadWorkspaceFile } from "../api";
import type { ToolCardState } from "../types";

function writtenPath(card: ToolCardState): string | null {
  if (card.name !== "write" || card.running) return null;
  const path = card.args.path;
  if (typeof path !== "string" || !path.trim()) return null;
  if (card.result && !card.result.startsWith("wrote ")) return null;
  return path;
}

/** The first text argument, shown in the collapsed row to say what the call was about. */
function summary(card: ToolCardState): string {
  const first = Object.values(card.args).find((value) => typeof value === "string");
  return typeof first === "string" ? first : "";
}

function formatDuration(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function ToolCallCard({ card }: { card: ToolCardState }) {
  const [open, setOpen] = useState(true);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const filePath = writtenPath(card);

  async function onDownload() {
    if (!filePath) return;
    setDownloadError(null);
    try {
      await downloadWorkspaceFile(filePath);
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : "Download failed");
    }
  }

  return (
    <div>
      <div className="flex items-center hover:bg-raised">
        <button
          type="button"
          aria-expanded={open}
          className="flex min-w-0 flex-1 items-baseline gap-3 px-4 py-2.5 text-left text-sm"
          onClick={() => setOpen((value) => !value)}
        >
          <span className="min-w-24 shrink-0 font-mono text-[13px] text-copper">{card.name}</span>
          <span className="min-w-0 flex-1 truncate">
            <bdi>{summary(card)}</bdi>
          </span>
          <span className="shrink-0 text-[13px] text-muted">
            {card.running ? (
              <>
                <span className="spinner mr-2" />
                Running
              </>
            ) : (
              formatDuration(card.duration_ms ?? 0)
            )}
          </span>
        </button>
        {filePath && (
          <button
            type="button"
            onClick={onDownload}
            aria-label={`Download ${filePath}`}
            className="mr-2 shrink-0 rounded-lg px-2.5 py-1 text-[13px] font-medium text-copper hover:bg-line"
          >
            Download
          </button>
        )}
      </div>
      {downloadError && <p className="px-4 pb-2 text-xs text-danger">{downloadError}</p>}
      {open && (
        <div className="space-y-3 px-4 pt-1 pb-4">
          <pre className="max-h-56 overflow-auto whitespace-pre-wrap font-mono text-xs text-muted [overflow-wrap:anywhere]">
            {JSON.stringify(card.args, null, 2)}
          </pre>
          {!card.running && (
            <pre
              dir="auto"
              className="max-h-56 overflow-auto whitespace-pre-wrap font-mono text-xs text-paper [overflow-wrap:anywhere]"
            >
              {card.result}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
