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
  /** Small screens only: whether the drawer is showing. */
  open: boolean;
  onClose: () => void;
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
  open,
  onClose,
}: Props) {
  return (
    <>
      {open && <div className="fixed inset-0 z-10 bg-black/50 md:hidden" onClick={onClose} />}
      <aside
        className={`h-full w-72 shrink-0 flex-col bg-panel px-3 py-4 max-md:fixed max-md:inset-y-0 max-md:left-0 max-md:z-20 md:flex ${
          open ? "flex" : "hidden"
        }`}
      >
        <p className="px-2.5 pt-1 pb-5 font-mono text-sm uppercase tracking-[0.25em] text-copper">
          Harness 1.0
        </p>
        <button
          onClick={onNew}
          className="mb-4 rounded-[10px] bg-raised px-3 py-2.5 text-left text-sm font-medium hover:bg-line"
        >
          New chat
        </button>
        <nav aria-label="Conversations" className="min-h-0 flex-1 space-y-0.5 overflow-y-auto">
          {conversations.length === 0 && (
            <p className="px-2.5 text-sm text-muted">No conversations yet.</p>
          )}
          {conversations.map((conversation) => {
            const active = conversation.id === activeId;
            const updated = formatConversationDate(conversation.updated_at);
            return (
              <div
                key={conversation.id}
                className={`group relative rounded-lg ${active ? "bg-raised" : "hover:bg-raised/60"}`}
              >
                <button
                  className="w-full px-2.5 py-2 text-left"
                  aria-current={active ? "true" : undefined}
                  onClick={() => onOpen(conversation.id)}
                >
                  <div
                    className={`truncate text-sm ${active ? "" : "text-muted group-hover:text-paper"}`}
                  >
                    <bdi>{conversation.title}</bdi>
                  </div>
                  <div className="mt-0.5 text-xs text-muted">
                    {conversation.status}
                    {updated ? ` · ${updated}` : ""}
                  </div>
                </button>
                <div className="absolute right-2 bottom-1.5 flex gap-1 rounded bg-raised opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100">
                  <button
                    className="px-1 text-xs text-muted hover:text-paper"
                    onClick={() => {
                      const title = window.prompt("Rename conversation", conversation.title);
                      if (title) onRename(conversation.id, title);
                    }}
                  >
                    Rename
                  </button>
                  <button
                    className="px-1 text-xs text-danger"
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
        </nav>
        <div className="flex items-center gap-1 pt-3 text-sm text-muted">
          <span className="min-w-0 flex-1 truncate px-2.5">{username}</span>
          <button
            className="rounded-lg px-2.5 py-1.5 hover:bg-raised hover:text-paper"
            onClick={onSettings}
          >
            Settings
          </button>
          <button
            className="rounded-lg px-2.5 py-1.5 hover:bg-raised hover:text-paper"
            onClick={onLogout}
          >
            Log out
          </button>
        </div>
      </aside>
    </>
  );
}
