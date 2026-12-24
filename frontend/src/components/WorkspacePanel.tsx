import { useState } from "react";
import type { WorkspaceFile } from "../types";
import { FilesPanel } from "./FilesPanel";
import { McpPanel } from "./McpPanel";
import { MemoryPanel } from "./MemoryPanel";
import { SidePanel } from "./SidePanel";
import { SkillsPanel } from "./SkillsPanel";

const TABS = ["Plan", "Memory", "Files", "Skills", "MCP"] as const;
type Tab = (typeof TABS)[number];

/** One side panel for the shared workspace: plan, memory, files, skills and MCP servers. */
export function WorkspacePanel({
  open,
  files,
  filesLoading,
  filesError,
  onClose,
  onFilesChanged,
}: {
  open: boolean;
  files: WorkspaceFile[];
  filesLoading: boolean;
  filesError: string | null;
  onClose: () => void;
  onFilesChanged: () => void;
}) {
  const [tab, setTab] = useState<Tab>("Plan");
  const [skillEdited, setSkillEdited] = useState(false);
  // Skills are files too, so reload them when the Files tab changes something.
  const [filesVersion, setFilesVersion] = useState(0);

  // Inactive tabs are hidden, not unmounted, so switching keeps unsaved edits.
  const tabClass = (name: Tab) => (tab === name ? "flex min-h-0 flex-1 flex-col" : "hidden");

  return (
    <SidePanel
      open={open}
      title="Workspace"
      wide
      closeOnOutsideClick={!skillEdited}
      onClose={onClose}
    >
      <nav aria-label="Workspace sections" className="mt-4 flex gap-1 border-b border-line">
        {TABS.map((name) => (
          <button
            key={name}
            type="button"
            aria-current={tab === name ? "true" : undefined}
            onClick={() => setTab(name)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${
              tab === name
                ? "border-copper text-paper"
                : "border-transparent text-muted hover:text-paper"
            }`}
          >
            {name}
          </button>
        ))}
      </nav>
      <div className={tabClass(tab === "Memory" ? "Memory" : "Plan")}>
        <MemoryPanel open={open} tab={tab === "Memory" ? "memory" : "plan"} />
      </div>
      <div className={tabClass("Files")}>
        <FilesPanel
          open={open}
          files={files}
          loading={filesLoading}
          error={filesError}
          onChanged={() => {
            setFilesVersion((version) => version + 1);
            onFilesChanged();
          }}
        />
      </div>
      <div className={tabClass("Skills")}>
        <SkillsPanel
          open={open}
          filesVersion={filesVersion}
          onEditedChange={setSkillEdited}
          onSaved={onFilesChanged}
        />
      </div>
      <div className={tabClass("MCP")}>
        <McpPanel open={open} />
      </div>
    </SidePanel>
  );
}
