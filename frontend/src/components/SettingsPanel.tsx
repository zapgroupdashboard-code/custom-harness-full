import { useEffect, useState, type FormEvent } from "react";
import { getSettings, putSettings } from "../api";
import type { Settings } from "../types";

export function SettingsPanel({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const [settings, setSettings] = useState<Settings>({
    model: "",
    step_budget: 25,
    context_limit: 60_000,
  });
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (!open) return;
    getSettings()
      .then(setSettings)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load settings"));
  }, [open]);

  if (!open) return null;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSaved(false);
    try {
      const next = await putSettings(settings);
      setSettings(next);
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save settings");
    }
  }

  return (
    <div className="absolute inset-0 z-10 flex items-center justify-center bg-ink/70 p-4">
      <form
        onSubmit={onSubmit}
        className="w-full max-w-md rounded-2xl border border-line bg-panel p-6"
      >
        <h2 className="text-lg font-semibold">Settings</h2>
        <label className="mt-4 block text-sm text-muted">
          Model
          <input
            className="mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper"
            value={settings.model}
            onChange={(event) => setSettings({ ...settings, model: event.target.value })}
          />
        </label>
        <label className="mt-4 block text-sm text-muted">
          Step budget
          <input
            type="number"
            min={1}
            max={200}
            className="mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper"
            value={settings.step_budget}
            onChange={(event) =>
              setSettings({ ...settings, step_budget: Number(event.target.value) })
            }
          />
        </label>
        {error && <p className="mt-3 text-sm text-danger">{error}</p>}
        {saved && <p className="mt-3 text-sm text-ok">Saved.</p>}
        <div className="mt-6 flex justify-end gap-3">
          <button type="button" className="text-sm text-muted" onClick={onClose}>
            Close
          </button>
          <button type="submit" className="rounded-lg bg-copper px-3 py-2 text-sm font-medium text-ink">
            Save
          </button>
        </div>
      </form>
    </div>
  );
}
