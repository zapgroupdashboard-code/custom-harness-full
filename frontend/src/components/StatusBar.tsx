function formatTokens(value: number): string {
  return value.toLocaleString();
}

export function StatusBar({
  stepsUsed,
  stepBudget,
  budgetHit,
  error,
  notice,
  thinking,
  runningTool,
  contextTokens,
  contextLimit,
  contextEstimated,
}: {
  stepsUsed: number;
  stepBudget: number;
  budgetHit: boolean;
  error: string | null;
  notice: string | null;
  thinking: boolean;
  runningTool: string | null;
  contextTokens: number;
  contextLimit: number;
  contextEstimated: boolean;
}) {
  const limit = contextLimit > 0 ? contextLimit : 1;
  const ratio = Math.min(contextTokens / limit, 1);
  const percent = Math.round(ratio * 100);
  const hot = ratio >= 0.8;

  return (
    <div className="border-t border-line px-4 py-2 font-mono text-[11px] text-muted">
      <div className="flex items-center gap-3">
        <span className={hot ? "text-copper" : undefined}>
          context {contextEstimated ? "~" : ""}
          {formatTokens(contextTokens)} / {formatTokens(contextLimit)} tokens
        </span>
        <div
          className="h-1.5 min-w-24 flex-1 overflow-hidden rounded-full bg-line"
          title={`${percent}% of context budget`}
        >
          <div
            className={`h-full rounded-full ${hot ? "bg-danger" : "bg-copper"}`}
            style={{ width: `${Math.max(percent, contextTokens > 0 ? 2 : 0)}%` }}
          />
        </div>
        <span>{percent}%</span>
      </div>
      <div className="mt-1 flex items-center justify-between">
        <span>
          steps {stepsUsed} / {stepBudget}
        </span>
        {thinking && (
          <span className="text-copper">
            {runningTool ? `Running tool:${runningTool}` : "Agent is thinking…"}
          </span>
        )}
        {!thinking && budgetHit && <span className="text-copper">Step budget reached</span>}
        {error && <span className="text-danger">{error}</span>}
        {!error && !thinking && notice && <span>{notice}</span>}
      </div>
    </div>
  );
}
