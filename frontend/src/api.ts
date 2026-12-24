import type {
  Conversation,
  ConversationDetail,
  Settings,
  Skill,
  StreamEvent,
  WorkspaceFile,
  WorkspacePreview,
} from "./types";

async function parseError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body.detail === "string") return body.detail;
    return JSON.stringify(body.detail ?? body);
  } catch {
    return response.statusText;
  }
}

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
  if (response.status === 401 && !path.startsWith("/api/auth/login")) {
    window.dispatchEvent(new Event("harness:unauthorized"));
  }
  return response;
}

export async function apiJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await apiFetch(path, init);
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function login(username: string, password: string) {
  return apiJson<{ username: string }>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
}

export function logout() {
  return apiJson<{ ok: boolean }>("/api/auth/logout", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function me() {
  return apiJson<{ username: string }>("/api/auth/me");
}

export function listConversations() {
  return apiJson<Conversation[]>("/api/conversations");
}

export function createConversation() {
  return apiJson<Conversation>("/api/conversations", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function getConversation(id: string) {
  return apiJson<ConversationDetail>(`/api/conversations/${id}`);
}

export function renameConversation(id: string, title: string) {
  return apiJson<Conversation>(`/api/conversations/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export function deleteConversation(id: string) {
  return apiJson<{ ok: boolean }>(`/api/conversations/${id}`, {
    method: "DELETE",
  });
}

export function endConversation(id: string) {
  return apiJson<{ status: string; message: string }>(`/api/conversations/${id}/end`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function cancelConversation(id: string) {
  return apiJson<{ ok: boolean }>(`/api/conversations/${id}/cancel`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function listWorkspaceFiles() {
  return apiJson<WorkspaceFile[]>("/api/workspace/files");
}

export async function downloadWorkspaceFile(path: string): Promise<void> {
  const response = await apiFetch(
    `/api/workspace/download?path=${encodeURIComponent(path)}`,
  );
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = path.split("/").pop() || "download";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function previewWorkspaceFile(path: string) {
  return apiJson<WorkspacePreview>(
    `/api/workspace/preview?path=${encodeURIComponent(path)}`,
  );
}

export function uploadWorkspaceFile(path: string, content: string) {
  return apiJson<WorkspaceFile>("/api/workspace/upload", {
    method: "POST",
    body: JSON.stringify({ path, content }),
  });
}

export function deleteWorkspaceFile(path: string) {
  return apiJson<{ ok: boolean; path: string }>(
    `/api/workspace/files?path=${encodeURIComponent(path)}`,
    { method: "DELETE" },
  );
}

export function listSkills() {
  return apiJson<Skill[]>("/api/skills");
}

export function createSkill(skill: {
  name: string;
  description: string;
  instructions: string;
}) {
  return apiJson<Skill>("/api/skills", {
    method: "POST",
    body: JSON.stringify(skill),
  });
}

export function updateSkill(
  name: string,
  skill: { name: string; description: string; instructions: string },
) {
  return apiJson<Skill>(`/api/skills/${encodeURIComponent(name)}`, {
    method: "PUT",
    body: JSON.stringify(skill),
  });
}

export function getSettings() {
  return apiJson<Settings>("/api/settings");
}

export function putSettings(settings: Settings) {
  return apiJson<Settings>("/api/settings", {
    method: "PUT",
    body: JSON.stringify({
      model: settings.model,
      step_budget: settings.step_budget,
    }),
  });
}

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

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const line = part
        .split("\n")
        .find((entry) => entry.startsWith("data: "));
      if (!line) continue;
      onEvent(JSON.parse(line.slice(6)) as StreamEvent);
    }
  }
}
