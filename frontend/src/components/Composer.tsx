import { useState, type FormEvent, type KeyboardEvent } from "react";

export function Composer({
  disabled,
  onSend,
  onStop,
}: {
  disabled: boolean;
  onSend: (content: string) => void;
  onStop?: () => void;
}) {
  const [value, setValue] = useState("");

  function submit() {
    const content = value.trim();
    if (!content || disabled) return;
    onSend(content);
    setValue("");
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    submit();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form onSubmit={onSubmit} className="border-t border-line bg-panel p-4">
      <div className="flex gap-3">
        <textarea
          className="min-h-[52px] flex-1 resize-none rounded-xl border border-line bg-ink px-3 py-2 text-sm text-paper outline-none focus:border-copper"
          placeholder={disabled ? "Agent is thinking…" : "Message the agent"}
          value={value}
          disabled={disabled}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={onKeyDown}
        />
        {disabled && onStop ? (
          <button
            type="button"
            onClick={onStop}
            className="self-end rounded-xl border border-danger px-4 py-2 text-sm font-medium text-danger"
          >
            Stop
          </button>
        ) : (
          <button
            type="submit"
            disabled={disabled || !value.trim()}
            className="self-end rounded-xl bg-copper px-4 py-2 text-sm font-medium text-ink disabled:opacity-50"
          >
            Send
          </button>
        )}
      </div>
    </form>
  );
}
