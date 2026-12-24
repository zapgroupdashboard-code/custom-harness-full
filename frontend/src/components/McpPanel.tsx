import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { addMcpServer, listMcpServers, removeMcpServer, setMcpServerEnabled } from "../api";
import type { McpServer } from "../types";

const field =
  "mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper";

const STATUS: Record<McpServer["status"], string> = {
  off: "Off",
  waiting: "On. Connects with your next message.",
  connecting: "Connecting…",
  connected: "Connected",
  error: "Could not connect",
};

/** Read "NAME=value" or "Name: value" lines. Throws on a line that is neither. */
function parseSecrets(text: string, separator: "=" | ":"): Record<string, string> {
  const secrets: Record<string, string> = {};
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    const at = line.indexOf(separator);
    if (at < 1) {
      throw new Error(`Write each line as ${separator === "=" ? "NAME=value" : "Name: value"}.`);
    }
    secrets[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  }
  return secrets;
}

/** Headers for a URL server: the extra ones, plus the API key as a bearer token. */
function urlHeaders(text: string, apiKey: string): Record<string, string> {
  const headers = parseSecrets(text, ":");
  // Accept a key copied together with the words around it.
  const key = apiKey.trim().replace(/^(authorization:\s*)?bearer\s+/i, "");
  if (!key) return headers;
  if (Object.keys(headers).some((header) => header.toLowerCase() === "authorization")) {
    throw new Error("Use either the API key field or an Authorization header, not both.");
  }
  return { ...headers, Authorization: `Bearer ${key}` };
}

export function McpPanel({ open }: { open: boolean }) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["mcp"],
    queryFn: listMcpServers,
    enabled: open,
    // Watch a server that is starting; otherwise look now and then.
    refetchInterval: (current) =>
      current.state.data?.some((server) => server.status === "connecting") ? 1000 : 10_000,
  });
  const [name, setName] = useState("");
  const [kind, setKind] = useState<McpServer["kind"]>("url");
  const [target, setTarget] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [secrets, setSecrets] = useState("");

  const reload = () => queryClient.invalidateQueries({ queryKey: ["mcp"] });
  const toggle = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) =>
      setMcpServerEnabled(id, enabled),
    onSettled: reload,
  });
  const remove = useMutation({ mutationFn: removeMcpServer, onSettled: reload });
  const add = useMutation({
    mutationFn: async () =>
      addMcpServer({
        name: name.trim(),
        kind,
        target: target.trim(),
        secrets: kind === "command" ? parseSecrets(secrets, "=") : urlHeaders(secrets, apiKey),
      }),
    onSuccess: () => {
      setName("");
      setTarget("");
      setApiKey("");
      setSecrets("");
    },
    onSettled: reload,
  });

  if (!open) return null;

  const busy = toggle.isPending || remove.isPending;
  const listError = query.error ?? toggle.error ?? remove.error;

  function onAdd(event: FormEvent) {
    event.preventDefault();
    add.mutate();
  }

  return (
    <div className="mt-4 min-h-0 flex-1 overflow-y-auto">
      <p className="text-sm text-muted">
        MCP servers give the agent extra tools. Only add servers you trust. Changes apply from your
        next message.
      </p>
      {query.isLoading && <p className="mt-4 text-sm text-muted">Loading…</p>}
      {listError && <p className="mt-4 text-sm text-danger">{listError.message}</p>}
      {query.data?.length === 0 && <p className="mt-4 text-sm text-muted">No servers yet.</p>}

      <ul className="mt-4 space-y-2">
        {query.data?.map((server) => (
          <li key={server.id} className="rounded-xl border border-line bg-ink px-4 py-3">
            <div className="flex items-center gap-3">
              <button
                type="button"
                role="switch"
                aria-checked={server.enabled}
                aria-label={`Use ${server.name}`}
                disabled={busy}
                onClick={() => toggle.mutate({ id: server.id, enabled: !server.enabled })}
                className={`relative h-5 w-9 shrink-0 rounded-full transition-colors disabled:opacity-50 ${
                  server.enabled ? "bg-copper" : "bg-line"
                }`}
              >
                <span
                  className={`absolute top-0.5 left-0.5 size-4 rounded-full bg-paper transition-transform ${
                    server.enabled ? "translate-x-4" : ""
                  }`}
                />
              </button>
              <div className="min-w-0 flex-1">
                <div className="font-mono text-sm text-paper">{server.name}</div>
                <div
                  className={`text-xs ${
                    server.status === "connected"
                      ? "text-ok"
                      : server.status === "error"
                        ? "text-danger"
                        : "text-muted"
                  }`}
                >
                  {server.status === "connecting" && <span className="spinner mr-2" />}
                  {STATUS[server.status]}
                </div>
              </div>
              {server.status === "error" && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => toggle.mutate({ id: server.id, enabled: true })}
                  className="rounded-lg px-2.5 py-1 text-[13px] text-copper hover:bg-raised"
                >
                  Try again
                </button>
              )}
              <button
                type="button"
                disabled={busy}
                aria-label={`Remove ${server.name}`}
                onClick={() => {
                  if (window.confirm(`Remove ${server.name}? Its saved keys are deleted too.`)) {
                    remove.mutate(server.id);
                  }
                }}
                className="rounded-lg px-2.5 py-1 text-[13px] text-danger hover:bg-raised"
              >
                Remove
              </button>
            </div>
            <p className="mt-2 font-mono text-xs text-muted [overflow-wrap:anywhere]">
              {server.target}
            </p>
            {server.secret_names.length > 0 && (
              <p className="mt-1 text-xs text-muted">
                Saved {server.kind === "command" ? "variables" : "headers"}:{" "}
                {server.secret_names.join(", ")}
              </p>
            )}
            {server.error && (
              <pre className="mt-2 max-h-40 overflow-auto font-mono text-xs whitespace-pre-wrap text-danger [overflow-wrap:anywhere]">
                {server.error}
              </pre>
            )}
            {server.tools.length > 0 && (
              <details className="mt-2 text-xs text-muted">
                <summary className="cursor-pointer hover:text-paper">
                  {server.tools.length} {server.tools.length === 1 ? "tool" : "tools"}
                </summary>
                <ul className="mt-2 space-y-1.5">
                  {server.tools.map((tool) => (
                    <li key={tool.name}>
                      <span className="font-mono text-paper">{tool.name}</span>
                      <span className="line-clamp-2">{tool.description}</span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </li>
        ))}
      </ul>

      <form onSubmit={onAdd} className="mt-6 space-y-3 border-t border-line pt-4">
        <h3 className="text-sm font-medium">Add server</h3>
        <label className="block text-sm text-muted">
          Name
          <input
            className={field}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="docs"
          />
        </label>
        <fieldset>
          <legend className="text-sm text-muted">Type</legend>
          <div className="mt-1 grid grid-cols-2 gap-2">
            {(
              [
                ["url", "URL", "A server with a web address"],
                ["command", "Command", "A program such as npx, run in Docker"],
              ] as const
            ).map(([value, title, hint]) => (
              <label
                key={value}
                className="cursor-pointer rounded-lg border border-line bg-ink px-3 py-2 has-checked:border-copper has-focus-visible:outline-2 has-focus-visible:outline-copper"
              >
                <input
                  type="radio"
                  name="mcp-kind"
                  className="sr-only"
                  checked={kind === value}
                  onChange={() => setKind(value)}
                />
                <span className="block text-sm text-paper">{title}</span>
                <span className="block text-xs text-muted">{hint}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <label className="block text-sm text-muted">
          {kind === "command" ? "Command" : "URL"}
          <input
            className={`${field} font-mono text-xs`}
            value={target}
            onChange={(event) => setTarget(event.target.value)}
            placeholder={
              kind === "command"
                ? "npx -y @modelcontextprotocol/server-memory"
                : "https://example.com/mcp"
            }
          />
        </label>
        {kind === "url" && (
          <label className="block text-sm text-muted">
            API key or token (optional)
            <input
              type="password"
              autoComplete="new-password"
              className={`${field} font-mono text-xs`}
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              placeholder="Paste only the key"
            />
            <span className="mt-1 block text-xs">Sent as “Authorization: Bearer …”.</span>
          </label>
        )}
        <label className="block text-sm text-muted">
          {kind === "command"
            ? "Environment variables, one per line (optional)"
            : "Other headers, one per line (optional)"}
          <textarea
            className={`${field} min-h-16 font-mono text-xs`}
            autoComplete="off"
            spellCheck={false}
            value={secrets}
            onChange={(event) => setSecrets(event.target.value)}
            placeholder={kind === "command" ? "API_KEY=..." : "X-Team: marketing"}
          />
        </label>
        {add.error && <p className="text-sm text-danger">{add.error.message}</p>}
        <button
          type="submit"
          disabled={add.isPending || !name.trim() || !target.trim()}
          className="rounded-lg bg-copper px-3 py-1.5 text-sm font-medium text-ink disabled:opacity-50"
        >
          {add.isPending ? "Adding…" : "Add server"}
        </button>
      </form>
    </div>
  );
}
