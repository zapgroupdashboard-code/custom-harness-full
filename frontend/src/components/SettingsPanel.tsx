import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { getSettings, putSettings } from "../api";
import type { Settings } from "../types";
import { ModelSelect, useModels } from "./ModelSelect";
import { SidePanel } from "./SidePanel";

export function SettingsPanel({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const models = useModels();
  const imageModels = useModels("image");
  const [settings, setSettings] = useState<Settings>({
    model: "",
    image_model: "",
    browser_mode: "headless",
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

  const selected = models.find((model) => model.id === settings.model);
  const selectedImage = imageModels.find((model) => model.id === settings.image_model);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSaved(false);
    try {
      const next = await putSettings(settings);
      setSettings(next);
      // Update the model and step budget shown in the chat.
      queryClient.setQueryData(["settings"], next);
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save settings");
    }
  }

  return (
    <SidePanel open title="Settings" onClose={onClose}>
      <form onSubmit={onSubmit}>
        <label className="mt-4 block text-sm text-muted">
          Chat model
          <ModelSelect
            className="mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper"
            value={settings.model}
            onChange={(model) => setSettings({ ...settings, model })}
          />
        </label>
        {selected && (
          <p className="mt-2 text-sm text-muted">
            {selected.description} Cost: {selected.cost}.
          </p>
        )}
        <label className="mt-4 block text-sm text-muted">
          Image model
          <ModelSelect
            kind="image"
            className="mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper"
            value={settings.image_model}
            onChange={(image_model) => setSettings({ ...settings, image_model })}
          />
        </label>
        <p className="mt-2 text-sm text-muted">
          {selectedImage && `${selectedImage.description} Cost: ${selectedImage.cost}. `}
          Used when you ask for an image.
        </p>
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
        <button
          type="submit"
          className="mt-6 rounded-lg bg-copper px-4 py-2 text-sm font-medium text-ink"
        >
          Save
        </button>
      </form>
    </SidePanel>
  );
}
