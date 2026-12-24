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
    <div className="flex justify-start">
      <div className="flex w-full max-w-[80%] flex-col items-start">
        <span className="mb-1 px-1 font-mono text-[11px] uppercase tracking-[0.18em] text-muted">
          tool:{card.name}
        </span>
        <div className="w-full rounded-xl border border-line bg-raised">
          <button
            className="flex w-full items-center justify-between px-3 py-2 text-left"
            onClick={() => setOpen((value) => !value)}
          >
            <span className="font-mono text-sm text-copper">{card.name}</span>
            <span className="font-mono text-[11px] text-muted">
              {card.running ? "running…" : `${card.duration_ms ?? 0} ms`}
            </span>
          </button>
          {open && (
            <div className="border-t border-line px-3 py-2">
              <pre className="overflow-x-auto font-mono text-xs text-muted">
                {JSON.stringify(card.args, null, 2)}
              </pre>
              {card.running ? (
                <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-ink">
                  <div className="h-full w-1/3 animate-pulse rounded-full bg-copper" />
                </div>
              ) : (
                <>
                  <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap font-mono text-xs text-paper">
                    {card.result}
                  </pre>
                  {filePath && (
                    <button
                      type="button"
                      onClick={onDownload}
                      className="mt-2 rounded-lg bg-copper px-3 py-1.5 text-sm font-medium text-ink"
                    >
                      Download {filePath}
                    </button>
                  )}
                  {downloadError && (
                    <p className="mt-2 text-xs text-danger">{downloadError}</p>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
