import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

const agentBubble = "w-fit max-w-full rounded-2xl rounded-bl-sm border border-line bg-panel px-4 py-3";

function RoleLabel({ children }: { children: string }) {
  return (
    <span className="mb-1.5 block font-mono text-[11px] uppercase tracking-[0.18em] text-muted">
      {children}
    </span>
  );
}

export function MessageBubble({
  role,
  content,
}: {
  role: "user" | "assistant";
  content: string;
}) {
  // dir="auto" lets Hebrew messages read right to left.
  if (role === "user") {
    return (
      <div className="flex flex-col items-end">
        <RoleLabel>user</RoleLabel>
        <div
          dir="auto"
          className="max-w-[85%] md:max-w-[75%] rounded-2xl rounded-br-sm bg-raised px-4 py-2.5 text-[15px] leading-6 whitespace-pre-wrap [overflow-wrap:anywhere]"
        >
          {content}
        </div>
      </div>
    );
  }
  return (
    <div>
      <RoleLabel>agent</RoleLabel>
      <div dir="auto" className={`answer ${agentBubble}`}>
        <Markdown remarkPlugins={[remarkGfm]}>{content}</Markdown>
      </div>
    </div>
  );
}

export function ThinkingBubble({ runningTool }: { runningTool?: string | null }) {
  return (
    <div role="status">
      <RoleLabel>agent</RoleLabel>
      <div className={`${agentBubble} flex items-center gap-3 text-sm text-muted`}>
        <span className="spinner" />
        <span>
          {runningTool ? (
            <>
              Running <span className="font-mono text-[13px] text-copper">{runningTool}</span>
            </>
          ) : (
            "Thinking"
          )}
        </span>
      </div>
    </div>
  );
}
