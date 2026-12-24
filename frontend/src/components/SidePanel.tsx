import { useEffect, useRef, type ReactNode } from "react";

/** Slide-over panel used by Settings and Workspace. When closed, its contents are hidden but keep their state. */
export function SidePanel({
  open,
  title,
  description,
  wide = false,
  closeOnOutsideClick = true,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  description?: string;
  wide?: boolean;
  /** Turn off for panels with longer edits that a stray click would discard. */
  closeOnOutsideClick?: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const panelRef = useRef<HTMLElement>(null);

  // Move focus into the panel, and give it back to the opening button afterwards.
  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement;
    panelRef.current?.focus();
    return () => {
      if (previous instanceof HTMLElement) previous.focus();
    };
  }, [open]);

  useEffect(() => {
    if (!open || !closeOnOutsideClick) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, closeOnOutsideClick, onClose]);

  return (
    <div className={`fixed inset-0 z-30 justify-end ${open ? "flex" : "hidden"}`}>
      <div
        className="absolute inset-0 bg-black/50"
        onClick={closeOnOutsideClick ? onClose : undefined}
      />
      <section
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`panel-in relative flex h-full w-full flex-col bg-panel p-6 shadow-2xl outline-none ${
          wide ? "max-w-3xl" : "max-w-md"
        }`}
      >
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button
            type="button"
            className="rounded-lg px-3 py-1.5 text-sm text-muted hover:bg-raised hover:text-paper"
            onClick={onClose}
          >
            Close
          </button>
        </div>
        {description && <p className="mt-2 text-sm text-muted">{description}</p>}
        <div className="flex min-h-0 flex-1 flex-col">{children}</div>
      </section>
    </div>
  );
}
