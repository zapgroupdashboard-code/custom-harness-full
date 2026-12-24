import { useState, type FormEvent, type KeyboardEvent } from "react";
import { matchingCommands } from "../commands";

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
  const [selected, setSelected] = useState(0);
  const [menuClosed, setMenuClosed] = useState(false);

  const commands = disabled || menuClosed ? [] : matchingCommands(value);
  const menuOpen = commands.length > 0;

  function change(next: string) {
    setValue(next);
    setSelected(0);
    setMenuClosed(false);
  }

  function send(text: string) {
    const content = text.trim();
    if (!content || disabled) return;
    onSend(content);
    change("");
  }

  function submit() {
    send(menuOpen ? commands[selected].name : value);
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    submit();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (menuOpen) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : -1;
        setSelected((selected + step + commands.length) % commands.length);
        return;
      }
      if (event.key === "Tab" && !event.shiftKey) {
        event.preventDefault();
        change(commands[selected].name);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        setMenuClosed(true);
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form onSubmit={onSubmit}>
      {menuOpen && (
        <ul
          id="command-menu"
          role="listbox"
          aria-label="Commands"
          className="mb-2 overflow-hidden rounded-xl border border-line bg-panel py-1"
        >
          {commands.map((command, index) => (
            <li
              key={command.name}
              id={`command-${index}`}
              role="option"
              aria-selected={index === selected}
              // Keep the focus in the message box.
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setSelected(index)}
              onClick={() => send(command.name)}
              className={`flex cursor-pointer flex-wrap gap-x-4 px-4 py-2 text-sm ${
                index === selected ? "bg-raised" : ""
              }`}
            >
              <span className="w-20 font-mono text-copper">{command.name}</span>
              <span className="text-muted">{command.description}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="flex items-end gap-3 rounded-2xl border border-line bg-raised p-3 pl-4 focus-within:border-copper">
        <textarea
          rows={1}
          dir="auto"
          role="combobox"
          aria-label="Message"
          aria-autocomplete="list"
          aria-expanded={menuOpen}
          aria-controls={menuOpen ? "command-menu" : undefined}
          aria-activedescendant={menuOpen ? `command-${selected}` : undefined}
          className="field-sizing-content max-h-40 min-h-6 min-w-0 flex-1 resize-none self-center bg-transparent text-[15px] leading-6 text-paper outline-none placeholder:text-muted"
          placeholder={disabled ? "Agent is thinking…" : "Message the agent, or type / for commands"}
          value={value}
          disabled={disabled}
          onChange={(event) => change(event.target.value)}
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
      </div>
    </form>
  );
}
