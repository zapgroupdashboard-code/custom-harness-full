import { useEffect, useState, type FormEvent } from "react";
import { createSkill, listSkills, updateSkill } from "../api";
import type { Skill } from "../types";

function skillBody(content: string): string {
  const marker = "\n---";
  const start = content.indexOf(marker);
  if (start < 0) return content.trim();
  return content.slice(start + marker.length).replace(/^-+\n?/, "").trim();
}

export function SkillsPanel({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const [skills, setSkills] = useState<Skill[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [editDescription, setEditDescription] = useState("");
  const [editInstructions, setEditInstructions] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [instructions, setInstructions] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function applySkill(skill: Skill | null) {
    setSelected(skill?.name ?? null);
    setEditDescription(skill?.description ?? "");
    setEditInstructions(skill ? skillBody(skill.content) : "");
  }

  async function refresh(selectName?: string | null) {
    const next = await listSkills();
    setSkills(next);
    const keep = selectName ?? selected;
    const match = next.find((skill) => skill.name === keep) ?? next[0] ?? null;
    applySkill(match);
  }

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError(null);
    refresh()
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Could not load skills");
      })
      .finally(() => setLoading(false));
  }, [open]);

  if (!open) return null;

  const current = skills.find((skill) => skill.name === selected) ?? null;

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const created = await createSkill({ name, description, instructions });
      setName("");
      setDescription("");
      setInstructions("");
      await refresh(created.name);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add skill");
    } finally {
      setSaving(false);
    }
  }

  async function onUpdate(event: FormEvent) {
    event.preventDefault();
    if (!current) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await updateSkill(current.name, {
        name: current.name,
        description: editDescription,
        instructions: editInstructions,
      });
      await refresh(updated.name);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update skill");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="absolute inset-0 z-10 flex items-center justify-center bg-ink/70 p-4">
      <div className="flex max-h-[80vh] w-full max-w-3xl flex-col rounded-2xl border border-line bg-panel p-6">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold">Skills</h2>
          <button type="button" className="text-sm text-muted" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="mt-2 text-sm text-muted">
          Shared workspace skills. The agent reads a matching SKILL.md when a task needs it.
        </p>
        {loading && <p className="mt-4 text-sm text-muted">Loading…</p>}
        {error && <p className="mt-4 text-sm text-danger">{error}</p>}
        <div className="mt-4 grid min-h-0 flex-1 gap-4 overflow-hidden md:grid-cols-[14rem_1fr]">
          <div className="space-y-2 overflow-y-auto">
            {skills.length === 0 && !loading && (
              <p className="text-sm text-muted">No skills yet.</p>
            )}
            {skills.map((skill) => (
              <button
                key={skill.path}
                type="button"
                onClick={() => applySkill(skill)}
                className={`w-full rounded-xl border px-3 py-2 text-left ${
                  selected === skill.name
                    ? "border-copper bg-ink"
                    : "border-line bg-ink"
                }`}
              >
                <div className="font-mono text-sm text-paper">{skill.name}</div>
                <div className="mt-1 line-clamp-2 text-[11px] text-muted">{skill.description}</div>
              </button>
            ))}
          </div>
          <div className="overflow-y-auto">
            {current ? (
              <form onSubmit={onUpdate} className="space-y-3">
                <p className="font-mono text-xs text-copper">{current.path}</p>
                <label className="block text-sm text-muted">
                  Description
                  <input
                    className="mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper"
                    value={editDescription}
                    onChange={(event) => setEditDescription(event.target.value)}
                  />
                </label>
                <label className="block text-sm text-muted">
                  Instructions
                  <textarea
                    className="mt-1 min-h-40 w-full rounded-lg border border-line bg-ink px-3 py-2 font-mono text-xs text-paper outline-none focus:border-copper"
                    value={editInstructions}
                    onChange={(event) => setEditInstructions(event.target.value)}
                  />
                </label>
                <button
                  type="submit"
                  disabled={saving}
                  className="rounded-lg bg-copper px-3 py-1.5 text-sm font-medium text-ink disabled:opacity-50"
                >
                  {saving ? "Saving…" : "Save skill"}
                </button>
              </form>
            ) : (
              <p className="text-sm text-muted">Add a skill below.</p>
            )}
            <form onSubmit={onCreate} className="mt-6 space-y-3 border-t border-line pt-4">
              <h3 className="text-sm font-medium">Add skill</h3>
              <label className="block text-sm text-muted">
                Name
                <input
                  className="mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="scrape-page"
                />
              </label>
              <label className="block text-sm text-muted">
                Description
                <input
                  className="mt-1 w-full rounded-lg border border-line bg-ink px-3 py-2 text-paper outline-none focus:border-copper"
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  placeholder="What it does and when to use it"
                />
              </label>
              <label className="block text-sm text-muted">
                Instructions
                <textarea
                  className="mt-1 min-h-28 w-full rounded-lg border border-line bg-ink px-3 py-2 font-mono text-xs text-paper outline-none focus:border-copper"
                  value={instructions}
                  onChange={(event) => setInstructions(event.target.value)}
                />
              </label>
              <button
                type="submit"
                disabled={saving || !name.trim() || !description.trim() || !instructions.trim()}
                className="rounded-lg bg-copper px-3 py-1.5 text-sm font-medium text-ink disabled:opacity-50"
              >
                {saving ? "Saving…" : "Add skill"}
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
