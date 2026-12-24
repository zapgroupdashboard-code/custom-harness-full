import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

export function MessageBubble({
  role,
  content,
}: {
  role: "user" | "assistant";
  content: string;
}) {
  const mine = role === "user";
  return (
    <div className={`flex ${mine ? "justify-end" : "justify-start"}`}>
      <div className={`flex max-w-[80%] flex-col ${mine ? "items-end" : "items-start"}`}>
        <span className="mb-1 px-1 font-mono text-[11px] uppercase tracking-[0.18em] text-muted">
          {mine ? "user" : "agent"}
        </span>
        <div
          className={`rounded-2xl px-4 py-3 text-sm leading-6 ${
            mine ? "bg-copper text-ink" : "border border-line bg-panel text-paper"
          }`}
        >
          {mine ? (
            <p className="whitespace-pre-wrap">{content}</p>
          ) : (
            <div className="prose-invert space-y-2 [&_a]:text-copper [&_code]:font-mono [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-ink [&_pre]:p-3">
              <Markdown remarkPlugins={[remarkGfm]}>{content}</Markdown>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function ThinkingBubble({ runningTool }: { runningTool?: string | null }) {
  return (
    <div className="flex justify-start">
      <div className="flex max-w-[80%] flex-col items-start">
        <span className="mb-1 px-1 font-mono text-[11px] uppercase tracking-[0.18em] text-muted">
          agent
        </span>
        <div className="flex items-center gap-2 rounded-2xl border border-line bg-panel px-4 py-3 text-sm text-muted">
          <span>{runningTool ? `Running tool:${runningTool}` : "Thinking"}</span>
          <span className="flex gap-1">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-copper" />
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-copper [animation-delay:150ms]" />
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-copper [animation-delay:300ms]" />
          </span>
        </div>
      </div>
    </div>
  );
}
