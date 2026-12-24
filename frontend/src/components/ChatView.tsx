import { useEffect, useRef } from "react";
import type { TimelineItem, ToolCardState } from "../types";
import { MessageBubble, ThinkingBubble } from "./MessageBubble";
import { ToolCallCard } from "./ToolCallCard";

type Block =
  | { kind: "user" | "assistant"; content: string }
  | { kind: "tools"; cards: ToolCardState[] };

/** Merge consecutive tool calls so they show as one list. */
function toBlocks(items: TimelineItem[]): Block[] {
  const blocks: Block[] = [];
  for (const item of items) {
    const last = blocks.at(-1);
    if (item.kind !== "tool") {
      blocks.push(item);
    } else if (last?.kind === "tools") {
      last.cards.push(item.card);
    } else {
      blocks.push({ kind: "tools", cards: [item.card] });
    }
  }
  return blocks;
}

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
    <div className="flex-1 overflow-y-auto px-5 py-7 [scrollbar-gutter:stable]">
      <div className="mx-auto max-w-[1100px] space-y-6">
        {items.length === 0 && !thinking && (
          <div className="pt-[16vh]">
            <h2 className="text-3xl font-semibold tracking-tight">
              Ask the harness to do something
            </h2>
            <p className="mt-3 text-muted">
              Tool calls appear here as they run. End the session when you want memory written to AGENTS.md.
            </p>
          </div>
        )}
        {toBlocks(items).map((block, index) =>
          block.kind === "tools" ? (
            <div key={`tools-${index}`} className="overflow-hidden rounded-xl bg-panel">
              {block.cards.map((card, position) => (
                <ToolCallCard key={`${card.call_id}-${position}`} card={card} />
              ))}
            </div>
          ) : (
            <MessageBubble
              key={`${block.kind}-${index}`}
              role={block.kind}
              content={block.content}
            />
          ),
        )}
        {thinking && <ThinkingBubble runningTool={runningTool} />}
        <div ref={endRef} />
      </div>
    </div>
  );
}
