export type Conversation = {
  id: string;
  title: string;
  model: string;
  status: string;
  created_at: string;
  updated_at: string;
};

export type ToolRun = {
  call_id: string;
  name: string;
  arguments: Record<string, unknown> | null;
  result: string;
  duration_ms: number;
};

export type ChatMessage = {
  role: string;
  content: string;
  tool_calls?: Array<{
    id: string;
    type: string;
    function: { name: string; arguments: string };
  }> | null;
  tool_call_id?: string | null;
};

export type ConversationDetail = Conversation & {
  messages: ChatMessage[];
  tool_runs: ToolRun[];
  context_tokens: number;
  context_limit: number;
  context_estimated: boolean;
  /** The agent is working on this chat, maybe since before the page was opened. */
  running: boolean;
};

export type Settings = {
  /** The chat model. */
  model: string;
  /** The model the agent uses to make images. */
  image_model: string;
  /** How the agent's browser starts. Only the full one can be watched. */
  browser_mode: "headless" | "full";
  step_budget: number;
  context_limit: number;
};

export type ModelOption = {
  id: string;
  name: string;
  provider: string;
  description: string;
  cost: string;
};

export type McpServer = {
  id: number;
  name: string;
  kind: "command" | "url";
  /** The command line or the URL. */
  target: string;
  /** Names of the saved variables or headers. The values never leave the backend. */
  secret_names: string[];
  enabled: boolean;
  status: "off" | "waiting" | "connecting" | "connected" | "error";
  error: string;
  tools: Array<{ name: string; description: string }>;
};

export type WorkspaceFile = {
  path: string;
  size: number;
};

export type WorkspacePreview = {
  path: string;
  content: string;
  truncated: boolean;
};

export type Skill = {
  name: string;
  description: string;
  path: string;
  content: string;
};

export type StreamEvent = {
  type: string;
  turn_id?: string;
  step?: number;
  call_id?: string;
  name?: string;
  args?: Record<string, unknown>;
  result?: string;
  duration_ms?: number;
  steps?: number;
  content?: string;
  message?: string;
  steps_used?: number;
  prompt_tokens?: number;
  context_limit?: number;
  estimated?: boolean;
};

export type ToolCardState = {
  call_id: string;
  name: string;
  args: Record<string, unknown>;
  result?: string;
  duration_ms?: number;
  running: boolean;
};

export type TimelineItem =
  | { kind: "user"; content: string }
  | { kind: "assistant"; content: string }
  | { kind: "tool"; card: ToolCardState };
