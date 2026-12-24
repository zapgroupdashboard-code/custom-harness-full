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
    <form
      onSubmit={onSubmit}
      className="flex items-end gap-3 rounded-2xl border border-line bg-raised p-3 pl-4 focus-within:border-copper"
    >
      <textarea
        rows={1}
        dir="auto"
        aria-label="Message"
        className="field-sizing-content max-h-40 min-h-6 min-w-0 flex-1 resize-none self-center bg-transparent text-[15px] leading-6 text-paper outline-none placeholder:text-muted"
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
          className="rounded-[10px] border border-danger px-4 py-2 text-sm font-semibold text-danger"
        >
          Stop
        </button>
      ) : (
        <button
          type="submit"
          disabled={disabled || !value.trim()}
          className="rounded-[10px] bg-copper px-4 py-2 text-sm font-semibold text-ink disabled:opacity-50"
        >
          Send
        </button>
      )}
    </form>
  );
}
