// Client for the backend HTTP API. All network calls from the UI live here.

import type {
  Conversation,
  ConversationDetail,
  McpServer,
  ModelOption,
  Settings,
  Skill,
  StreamEvent,
  WorkspaceFile,
  WorkspacePreview,
} from "./types";

/** Get a readable message from a failed response: FastAPI's `detail`, or the status text. */
async function parseError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body.detail === "string") return body.detail;
    return JSON.stringify(body.detail ?? body);
  } catch {
    return response.statusText;
  }
}

/**
 * Low-level fetch wrapper that returns the raw response. Use it for streams and
 * downloads; use `sendToApi` for JSON endpoints.
 *
 * Sends the session cookie, and defaults to a JSON content type when there is a body.
 * A 401 fires "harness:unauthor/api/presenceized" so the app can react to an expired session.
 */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, {
    ...init,
    headers,
    credentials: "same-origin",
  });
  // A 401 from login means wrong credentials, not an expired session.
  if (response.status === 401 && !path.startsWith("/api/auth/login")) {
    window.dispatchEvent(new Event("harness:unauthorized"));
  }
  return response;
}

/**
 * Call a JSON endpoint and return the parsed body as `T`.
 * Throws an Error with the server's message when the response is not OK.
 * `T` is not checked at runtime.
 */
export async function sendToApi<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await apiFetch(path, init);
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  // 204 No Content has no body to parse.
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

// --- Auth ---

export function login(username: string, password: string) {
  return sendToApi<{ username: string }>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
}

export function logout() {
  return sendToApi<{ ok: boolean }>("/api/auth/logout", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

/** Get the signed-in user. Fails with a 401 when there is no valid session. */
export function me() {
  return sendToApi<{ username: string }>("/api/auth/me");
}

/**
 * Tell the backend that the page is open. When these calls stop, it closes the
 * user's sandboxes once the agent has finished working.
 */
export function sendPresence() {
  return sendToApi<{ ok: boolean }>("/api/presence", { method: "POST" });
}

// --- Conversations ---

export function listConversations() {
  return sendToApi<Conversation[]>("/api/conversations");
}

export function createConversation() {
  return sendToApi<Conversation>("/api/conversations", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function getConversation(id: string) {
  return sendToApi<ConversationDetail>(`/api/conversations/${id}`);
}

export function renameConversation(id: string, title: string) {
  return sendToApi<Conversation>(`/api/conversations/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export function deleteConversation(id: string) {
  return sendToApi<{ ok: boolean }>(`/api/conversations/${id}`, {
    method: "DELETE",
  });
}

/** Delete every message in the chat. The chat itself stays. */
export function clearConversation(id: string) {
  return sendToApi<{ ok: boolean }>(`/api/conversations/${id}/clear`, { method: "POST" });
}

/** End the session, which also updates AGENTS.md from the conversation. */
export function endConversation(id: string) {
  return sendToApi<{ status: string; message: string }>(`/api/conversations/${id}/end`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

/** Ask the current turn to stop. A tool that is already running finishes first. */
export function cancelConversation(id: string) {
  return sendToApi<{ ok: boolean }>(`/api/conversations/${id}/cancel`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

// --- Workspace files ---

export function listWorkspaceFiles() {
  return sendToApi<WorkspaceFile[]>("/api/workspace/files");
}

/** Download a workspace file through the browser's normal save flow. */
export async function downloadWorkspaceFile(path: string): Promise<void> {
  const response = await apiFetch(
    `/api/workspace/download?path=${encodeURIComponent(path)}`,
  );
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  // Browsers only save a blob under a chosen name through a link, so click a temporary one.
  const link = document.createElement("a");
  link.href = url;
  link.download = path.split("/").pop() || "download";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/** Address of a workspace image, for an <img>. */
export function workspaceImageUrl(path: string): string {
  return `/api/workspace/image?path=${encodeURIComponent(path)}`;
}

/** True for the image types the backend can show. */
export function isImage(path: string): boolean {
  return /\.(png|jpe?g|webp|gif)$/i.test(path);
}

export function previewWorkspaceFile(path: string) {
  return sendToApi<WorkspacePreview>(
    `/api/workspace/preview?path=${encodeURIComponent(path)}`,
  );
}

/** Upload a text file. The content is sent as a JSON string, not as form data. */
export function uploadWorkspaceFile(path: string, content: string) {
  return sendToApi<WorkspaceFile>("/api/workspace/upload", {
    method: "POST",
    body: JSON.stringify({ path, content }),
  });
}

export function deleteWorkspaceFile(path: string) {
  return sendToApi<{ ok: boolean; path: string }>(
    `/api/workspace/files?path=${encodeURIComponent(path)}`,
    { method: "DELETE" },
  );
}

// --- Skills ---

export function listSkills() {
  return sendToApi<Skill[]>("/api/skills");
}

export function createSkill(skill: {
  name: string;
  description: string;
  instructions: string;
}) {
  return sendToApi<Skill>("/api/skills", {
    method: "POST",
    body: JSON.stringify(skill),
  });
}

/** Delete a skill with its folder. The backend keeps the last version in git. */
export function deleteSkill(skill: Skill) {
  const folder = skill.path.split("/")[1];
  return sendToApi<{ ok: boolean }>(`/api/skills/${encodeURIComponent(folder)}`, {
    method: "DELETE",
  });
}

/** Update the skill called `name`. */
export function updateSkill(
  name: string,
  skill: { name: string; description: string; instructions: string },
) {
  return sendToApi<Skill>(`/api/skills/${encodeURIComponent(name)}`, {
    method: "PUT",
    body: JSON.stringify(skill),
  });
}

// --- MCP servers ---

export function listMcpServers() {
  return sendToApi<McpServer[]>("/api/mcp");
}

/** Save a server and turn it on. */
export function addMcpServer(server: {
  name: string;
  kind: McpServer["kind"];
  target: string;
  secrets: Record<string, string>;
}) {
  return sendToApi<McpServer>("/api/mcp", { method: "POST", body: JSON.stringify(server) });
}

/** Turn a server on or off. Turning on one that failed tries it again. */
export function setMcpServerEnabled(id: number, enabled: boolean) {
  return sendToApi<McpServer>(`/api/mcp/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ enabled }),
  });
}

export function removeMcpServer(id: number) {
  return sendToApi<{ ok: boolean }>(`/api/mcp/${id}`, { method: "DELETE" });
}

// --- Settings ---

/** Models that can be picked, from backend/harness/models.py. */
export function listModels() {
  return sendToApi<ModelOption[]>("/api/models");
}

/** Image models that can be picked, from the same file. */
export function listImageModels() {
  return sendToApi<ModelOption[]>("/api/image-models");
}

export function getSettings() {
  return sendToApi<Settings>("/api/settings");
}

export function putSettings(settings: Settings) {
  return sendToApi<Settings>("/api/settings", {
    method: "PUT",
    body: JSON.stringify({
      model: settings.model,
      image_model: settings.image_model,
      browser_mode: settings.browser_mode,
      step_budget: settings.step_budget,
    }),
  });
}

// --- Browser ---

/** Whether the chat's full browser is open, and the password of its screen. */
export function getBrowserStatus(conversationId: string) {
  return sendToApi<{ live: boolean; password: string }>(
    `/api/conversations/${conversationId}/browser`,
  );
}

/** WebSocket address of the browser's screen. */
export function browserScreenUrl(conversationId: string): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/api/conversations/${conversationId}/browser/screen`;
}

// --- Chat ---

/**
 * Send a user message and pass each event of the agent's reply to `onEvent`.
 * Resolves when the server closes the stream.
 */
export async function streamMessage(
  conversationId: string,
  content: string,
  onEvent: (event: StreamEvent) => void,
): Promise<void> {
  const response = await apiFetch(`/api/conversations/${conversationId}/messages`, {
    method: "POST",
    body: JSON.stringify({ content }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  if (!response.body) {
    throw new Error("No response body");
  }

  // Read server-sent events by hand: EventSource only supports GET requests.
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const parts = buffer.split("\n\n");
    // A blank line ends each event. The last part may be incomplete, so keep it for the next read.
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const line = part
        .split("\n")
        .find((entry) => entry.startsWith("data: "));
      if (!line) continue;
      // Skip the "data: " prefix.
      onEvent(JSON.parse(line.slice(6)) as StreamEvent);
    }
  }
}
