import { useRef, useState, type ReactNode } from "react";
import {
  deleteWorkspaceFile,
  downloadWorkspaceFile,
  previewWorkspaceFile,
  uploadWorkspaceFile,
} from "../api";
import type { WorkspaceFile } from "../types";

function formatSize(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function Icon({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="h-4 w-4 shrink-0"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

function UploadIcon() {
  return (
    <Icon>
      <path d="M12 16V5" />
      <path d="m8 9 4-4 4 4" />
      <path d="M5 19h14" />
    </Icon>
  );
}

function PreviewIcon() {
  return (
    <Icon>
      <path d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" />
      <circle cx="12" cy="12" r="2.5" />
    </Icon>
  );
}

function DownloadIcon() {
  return (
    <Icon>
      <path d="M12 5v11" />
      <path d="m8 12 4 4 4-4" />
      <path d="M5 19h14" />
    </Icon>
  );
}

function DeleteIcon() {
  return (
    <Icon>
      <path d="M4 7h16" />
      <path d="M9 7V5h6v2" />
      <path d="M7 7l1 12h8l1-12" />
    </Icon>
  );
}

function CloseIcon() {
  return (
    <Icon>
      <path d="M6 6l12 12" />
      <path d="M18 6 6 18" />
    </Icon>
  );
}

export function FilesPanel({
  open,
  files,
  loading,
  error,
  onClose,
  onChanged,
}: {
  open: boolean;
  files: WorkspaceFile[];
  loading: boolean;
  error: string | null;
  onClose: () => void;
  onChanged: () => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyPath, setBusyPath] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [previewPath, setPreviewPath] = useState<string | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [truncated, setTruncated] = useState(false);

  if (!open) return null;

  async function onDownload(path: string) {
    setActionError(null);
    setBusyPath(path);
    try {
      await downloadWorkspaceFile(path);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Download failed");
    } finally {
      setBusyPath(null);
    }
  }

  async function onPreview(path: string) {
    setActionError(null);
    setBusyPath(path);
    try {
      const result = await previewWorkspaceFile(path);
      setPreviewPath(result.path);
      setPreview(result.content);
      setTruncated(result.truncated);
    } catch (err) {
      setPreviewPath(null);
      setPreview(null);
      setActionError(err instanceof Error ? err.message : "Preview failed");
    } finally {
      setBusyPath(null);
    }
  }

  async function onUpload(file: File) {
    setActionError(null);
    setUploading(true);
    try {
      const content = await file.text();
      await uploadWorkspaceFile(file.name, content);
      onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  async function onDelete(path: string) {
    if (!window.confirm(`Delete ${path}?`)) return;
    setActionError(null);
    setBusyPath(path);
    try {
      await deleteWorkspaceFile(path);
      if (previewPath === path) {
        setPreviewPath(null);
        setPreview(null);
      }
      onChanged();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Delete failed");
    } finally {
      setBusyPath(null);
    }
  }

  function canDelete(path: string): boolean {
    return path !== "AGENTS.md" && path !== "plan.md" && !path.endsWith("/AGENTS.md");
  }

  return (
    <div className="absolute inset-0 z-10 flex items-center justify-center bg-ink/70 p-4">
      <div className="flex max-h-[80vh] w-full max-w-2xl flex-col rounded-2xl border border-line bg-panel p-6">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold">Workspace files</h2>
          <button
            type="button"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-muted hover:border-line hover:text-paper"
            onClick={onClose}
            aria-label="Close"
            title="Close"
          >
            <CloseIcon />
          </button>
        </div>
        <p className="mt-2 text-sm text-muted">
          Shared workspace. Any signed-in user can preview, download, upload, and delete files.
        </p>
        <div className="mt-3 flex items-center gap-2">
          <input
            ref={inputRef}
            type="file"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void onUpload(file);
            }}
          />
          <button
            type="button"
            disabled={uploading}
            onClick={() => inputRef.current?.click()}
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-transparent bg-copper text-ink hover:border-copper-dim disabled:opacity-50"
            aria-label={uploading ? "Uploading" : "Upload"}
            title={uploading ? "Uploading" : "Upload"}
          >
            <UploadIcon />
          </button>
        </div>
        {loading && <p className="mt-4 text-sm text-muted">Loading…</p>}
        {error && <p className="mt-4 text-sm text-danger">{error}</p>}
        {actionError && <p className="mt-4 text-sm text-danger">{actionError}</p>}
        {!loading && files.length === 0 && (
          <p className="mt-4 text-sm text-muted">No files yet.</p>
        )}
        <div className="mt-4 space-y-2 overflow-y-auto">
          {files.map((file) => (
            <div
              key={file.path}
              className="flex items-center justify-between gap-3 rounded-xl border border-line bg-ink px-3 py-2"
            >
              <button
                type="button"
                className="min-w-0 text-left"
                onClick={() => onPreview(file.path)}
              >
                <div className="truncate font-mono text-sm text-paper">{file.path}</div>
                <div className="font-mono text-[11px] text-muted">{formatSize(file.size)}</div>
              </button>
              <div className="flex shrink-0 gap-1.5">
                <button
                  type="button"
                  disabled={busyPath === file.path}
                  onClick={() => onPreview(file.path)}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-paper hover:border-line disabled:opacity-50"
                  aria-label={`Preview ${file.path}`}
                  title="Preview"
                >
                  <PreviewIcon />
                </button>
                <button
                  type="button"
                  disabled={busyPath === file.path}
                  onClick={() => onDownload(file.path)}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-ok hover:border-ok disabled:opacity-50"
                  aria-label={`Download ${file.path}`}
                  title="Download"
                >
                  <DownloadIcon />
                </button>
                {canDelete(file.path) && (
                  <button
                    type="button"
                    disabled={busyPath === file.path}
                    onClick={() => onDelete(file.path)}
                    className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-danger hover:border-danger disabled:opacity-50"
                    aria-label={`Delete ${file.path}`}
                    title="Delete"
                  >
                    <DeleteIcon />
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
        {previewPath && preview !== null && (
          <div className="mt-4 rounded-xl border border-line bg-ink p-3">
            <div className="flex items-center justify-between">
              <p className="font-mono text-xs text-copper">{previewPath}</p>
              <button
                type="button"
                className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-transparent text-muted hover:border-line hover:text-paper"
                onClick={() => {
                  setPreviewPath(null);
                  setPreview(null);
                }}
                aria-label="Hide preview"
                title="Hide"
              >
                <CloseIcon />
              </button>
            </div>
            {truncated && (
              <p className="mt-1 text-xs text-muted">Preview truncated at 200,000 characters.</p>
            )}
            <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap font-mono text-xs text-paper">
              {preview}
            </pre>
          </div>
        )}
      </div>
    </div>
  );
}
