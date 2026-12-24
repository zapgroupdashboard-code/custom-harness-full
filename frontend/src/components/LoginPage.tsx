import { useState, type FormEvent } from "react";
import { useAuth } from "../auth";

export function LoginPage() {
  const { login } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-full items-center justify-center px-4">
      <form
        onSubmit={onSubmit}
        className="w-full max-w-sm rounded-2xl border border-line bg-panel p-8 shadow-2xl"
      >
        <p className="font-mono text-xs uppercase tracking-[0.25em] text-copper">Harness</p>
        <h1 className="mt-3 text-2xl font-semibold">Sign in</h1>
        <p className="mt-2 text-sm text-muted">
          Default login: <span className="font-mono text-paper">Admin</span> / <span className="font-mono text-paper">Admin</span>
        </p>
        <label className="mt-6 block text-sm text-muted">
          Username
          <input
            className="mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper"
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            autoComplete="username"
          />
        </label>
        <label className="mt-4 block text-sm text-muted">
          Password
          <input
            type="password"
            className="mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete="current-password"
          />
        </label>
        {error && <p className="mt-4 text-sm text-danger">{error}</p>}
        <button
          type="submit"
          disabled={busy}
          className="mt-6 w-full rounded-lg bg-copper px-3 py-2 font-medium text-ink disabled:opacity-60"
        >
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
