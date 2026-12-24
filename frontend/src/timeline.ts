import type { ConversationDetail, TimelineItem, ToolRun } from "./types";

export function timelineFromDetail(detail: ConversationDetail): TimelineItem[] {
  const runs = new Map<string, ToolRun>();
  for (const run of detail.tool_runs) {
    runs.set(run.call_id, run);
  }

  const items: TimelineItem[] = [];
  for (const message of detail.messages) {
    if (message.role === "user") {
      items.push({ kind: "user", content: message.content });
      continue;
    }
    if (message.role === "assistant" && message.tool_calls?.length) {
      for (const call of message.tool_calls) {
        let args: Record<string, unknown> = {};
        try {
          args = JSON.parse(call.function.arguments || "{}") as Record<string, unknown>;
        } catch {
          args = { raw: call.function.arguments };
        }
        const run = runs.get(call.id);
        items.push({
          kind: "tool",
          card: {
            call_id: call.id,
            name: call.function.name,
            args,
            result: run?.result,
            duration_ms: run?.duration_ms,
            running: !run,
          },
        });
      }
      if (message.content) {
        items.push({ kind: "assistant", content: message.content });
      }
      continue;
    }
    if (message.role === "assistant") {
      items.push({ kind: "assistant", content: message.content });
    }
  }
  return items;
}
