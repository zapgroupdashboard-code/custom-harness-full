import { useEffect, useRef } from "react";
import type { TimelineItem } from "../types";
import { MessageBubble, ThinkingBubble } from "./MessageBubble";
import { ToolCallCard } from "./ToolCallCard";

export function ChatView({
  items,
  thinking,
  runningTool,
}: {
  items: TimelineItem[];
  thinking: boolean;
  runningTool?: string | null;
}) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [items, thinking]);

  return (
    <div className="flex-1 space-y-4 overflow-y-auto px-6 py-6">
      {items.length === 0 && !thinking && (
        <div className="mx-auto mt-24 max-w-lg text-center">
          <p className="font-mono text-xs uppercase tracking-[0.25em] text-copper">Ready</p>
          <h2 className="mt-3 text-2xl font-semibold">Ask the harness to do something</h2>
          <p className="mt-2 text-sm text-muted">
            Tool calls appear here as they run. End the session when you want memory written to AGENTS.md.
          </p>
        </div>
      )}
      {items.map((item, index) => {
        if (item.kind === "tool") {
          return <ToolCallCard key={`${item.card.call_id}-${index}`} card={item.card} />;
        }
        return (
          <MessageBubble
            key={`${item.kind}-${index}`}
            role={item.kind}
            content={item.content}
          />
        );
      })}
      {thinking && <ThinkingBubble runningTool={runningTool} />}
      <div ref={endRef} />
    </div>
  );
}
