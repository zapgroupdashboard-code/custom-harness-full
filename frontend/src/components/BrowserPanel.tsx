import RFB from "@novnc/novnc";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { browserScreenUrl, getBrowserStatus, getSettings, putSettings } from "../api";
import type { Settings } from "../types";
import { SidePanel } from "./SidePanel";

const MODES: Array<{ id: Settings["browser_mode"]; name: string; description: string }> = [
  { id: "headless", name: "Headless", description: "No window. Lighter, and you cannot watch it." },
  { id: "full", name: "Full", description: "A normal browser that you can watch and control here." },
];

/** Pick how the agent's browser starts, and watch or use it in full mode. */
export function BrowserPanel({
  open,
  conversationId,
  onClose,
}: {
  open: boolean;
  conversationId: string | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const settingsQuery = useQuery({ queryKey: ["settings"], queryFn: getSettings, enabled: open });
  const mode = settingsQuery.data?.browser_mode;

  const modeMutation = useMutation({
    mutationFn: async (browser_mode: Settings["browser_mode"]) =>
      putSettings({ ...(await getSettings()), browser_mode }),
    onSuccess: (next) => queryClient.setQueryData(["settings"], next),
  });

  const statusQuery = useQuery({
    queryKey: ["browser", conversationId],
    queryFn: () => getBrowserStatus(conversationId!),
    enabled: open && Boolean(conversationId),
    refetchInterval: 2000,
  });
  const live = Boolean(conversationId) && statusQuery.data?.live;
  const error = modeMutation.error ?? settingsQuery.error ?? statusQuery.error;

  return (
    <SidePanel open={open} title="Browser" wide onClose={onClose}>
      <fieldset className="mt-4 grid gap-2 sm:grid-cols-2" disabled={modeMutation.isPending}>
        <legend className="sr-only">Browser mode</legend>
        {MODES.map((option) => (
          <label
            key={option.id}
            className={`cursor-pointer rounded-lg border p-3 text-sm ${
              mode === option.id ? "border-copper" : "border-line hover:bg-raised"
            }`}
          >
            <span className="flex items-center gap-2 font-medium">
              <input
                type="radio"
                name="browser-mode"
                className="accent-copper"
                checked={mode === option.id}
                onChange={() => modeMutation.mutate(option.id)}
              />
              {option.name}
            </span>
            <span className="mt-1 block text-muted">{option.description}</span>
          </label>
        ))}
      </fieldset>
      <p className="mt-2 text-sm text-muted">
        A change applies to the next page the agent opens after your next message.
      </p>
      {error && (
        <p role="alert" className="mt-3 text-sm text-danger">
          {error.message}
        </p>
      )}
      {open && live && conversationId ? (
        <Screen
          key={conversationId}
          conversationId={conversationId}
          password={statusQuery.data!.password}
        />
      ) : (
        <p className="mt-6 rounded-lg border border-dashed border-line p-6 text-center text-sm text-muted">
          {mode === "full"
            ? "The browser appears here when the agent opens a page in this chat."
            : "Choose Full to watch the browser here."}
        </p>
      )}
    </SidePanel>
  );
}

function Screen({ conversationId, password }: { conversationId: string; password: string }) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"connecting" | "connected" | "lost">("connecting");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    setState("connecting");
    const rfb = new RFB(boxRef.current!, browserScreenUrl(conversationId), {
      credentials: { username: "", password, target: "" },
    });
    rfb.scaleViewport = true;
    rfb.background = "transparent";
    const connected = () => setState("connected");
    const lost = () => setState("lost");
    rfb.addEventListener("connect", connected);
    rfb.addEventListener("disconnect", lost);
    return () => {
      rfb.removeEventListener("connect", connected);
      rfb.removeEventListener("disconnect", lost);
      rfb.disconnect();
    };
  }, [conversationId, password, attempt]);

  return (
    <>
      <p role="status" className="mt-4 text-sm text-muted">
        {state === "connecting" && "Connecting…"}
        {state === "connected" &&
          "Live. Click and type here to use the browser yourself, for example to sign in."}
        {state === "lost" && (
          <>
            The live view was disconnected.{" "}
            <button
              type="button"
              className="text-copper underline"
              onClick={() => setAttempt((count) => count + 1)}
            >
              Connect again
            </button>
          </>
        )}
      </p>
      <div
        ref={boxRef}
        className="mt-2 aspect-[1280/900] max-h-full w-full overflow-hidden rounded-lg border border-line"
      />
    </>
  );
}
