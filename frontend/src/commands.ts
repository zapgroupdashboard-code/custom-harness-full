/** Commands the web chat supports. The "/" menu in the composer lists these. */
export const COMMANDS = [
  { name: "/compact", description: "Summarize older messages to free up context" },
  { name: "/ralph", description: "Keep working on the plan until the goal is met" },
  { name: "/clear", description: "Delete all messages in this chat and start over" },
  { name: "/end", description: "End the session and save what was learned to memory" },
] as const;

/** Commands that start with what is typed so far; none once there is a space. */
export function matchingCommands(text: string) {
  if (!text.startsWith("/")) return [];
  return COMMANDS.filter((command) => command.name.startsWith(text.toLowerCase()));
}
