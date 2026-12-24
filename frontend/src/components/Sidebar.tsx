import type { Conversation } from "../types";

function formatConversationDate(value: string): string {
  const hasZone = /Z$|[+-]\d{2}:\d{2}$/.test(value);
  const date = new Date(hasZone ? value : `${value}Z`);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

type Props = {
  conversations: Conversation[];
  activeId: string | null;
  username: string;
  onNew: () => void;
  onOpen: (id: string) => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
  onLogout: () => void;
  onSettings: () => void;
};

export function Sidebar({
  conversations,
  activeId,
  username,
  onNew,
  onOpen,
  onRename,
  onDelete,
  onLogout,
  onSettings,
}: Props) {
  return (
    <aside className="flex h-full w-72 shrink-0 flex-col border-r border-line bg-panel">
      <div className="border-b border-line px-4 py-4">
        <p className="font-mono text-[11px] uppercase tracking-[0.28em] text-copper">Harness</p>
        <button
          onClick={onNew}
          className="mt-4 w-full rounded-lg bg-copper px-3 py-2 text-sm font-medium text-ink"
        >
          New chat
        </button>
      </div>
      <div className="flex-1 overflow-y-auto px-2 py-3">
        {conversations.length === 0 && (
          <p className="px-2 text-sm text-muted">No conversations yet.</p>
        )}
        {conversations.map((conversation) => {
          const updated = formatConversationDate(conversation.updated_at);
          return (
            <div
              key={conversation.id}
              className={`group mb-1 rounded-lg px-2 py-2 ${
                conversation.id === activeId ? "bg-raised" : "hover:bg-raised/70"
              }`}
            >
              <button
                className="w-full text-left"
                onClick={() => onOpen(conversation.id)}
              >
                <div className="truncate text-sm">{conversation.title}</div>
                <div className="mt-1 font-mono text-[11px] text-muted">
                  {conversation.status}
                  {updated ? ` · ${updated}` : ""}
                </div>
              </button>
              <div className="mt-1 hidden gap-2 group-hover:flex">
                <button
                  className="text-[11px] text-muted hover:text-paper"
                  onClick={() => {
                    const title = window.prompt("Rename conversation", conversation.title);
                    if (title) onRename(conversation.id, title);
                  }}
                >
                  Rename
                </button>
                <button
                  className="text-[11px] text-danger"
                  onClick={() => {
                    if (window.confirm("Delete this conversation?")) onDelete(conversation.id);
                  }}
                >
                  Delete
                </button>
              </div>
            </div>
          );
        })}
      </div>
      <div className="border-t border-line px-4 py-3 text-sm">
        <div className="text-muted">{username}</div>
        <div className="mt-2 flex gap-3">
          <button className="text-copper" onClick={onSettings}>
            Settings
          </button>
          <button className="text-muted hover:text-paper" onClick={onLogout}>
            Log out
          </button>
        </div>
      </div>
    </aside>
  );
}
