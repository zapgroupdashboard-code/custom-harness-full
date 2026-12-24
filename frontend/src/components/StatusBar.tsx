/** Errors, notices and budget warnings, shown above the composer. */
export function TurnNotice({
  budgetHit,
  error,
  notice,
  thinking,
}: {
  budgetHit: boolean;
  error: string | null;
  notice: string | null;
  thinking: boolean;
}) {
  const showBudget = !thinking && budgetHit;
  const showNotice = !error && !thinking && notice;
  if (!error && !showBudget && !showNotice) return null;

  return (
    <div className="mb-3 max-h-32 space-y-1 overflow-y-auto px-4 text-sm">
      {showBudget && <p className="text-copper">Step budget reached</p>}
      {error && (
        <p role="alert" className="text-danger">
          {error}
        </p>
      )}
      {showNotice && (
        <p role="status" className="text-muted">
          {notice}
        </p>
      )}
    </div>
  );
}

/** Context and step usage, shown under the composer. */
export function StatusBar({
  stepsUsed,
  stepBudget,
  contextTokens,
  contextLimit,
  contextEstimated,
}: {
  stepsUsed: number;
  stepBudget: number;
  contextTokens: number;
  contextLimit: number;
  contextEstimated: boolean;
}) {
  const limit = contextLimit > 0 ? contextLimit : 1;
  const ratio = Math.min(contextTokens / limit, 1);
  const percent = Math.round(ratio * 100);
  const hot = ratio >= 0.8;

  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-1 px-4 pt-2.5 text-xs text-muted tabular-nums">
      <span className={`flex items-center gap-2 ${hot ? "text-copper" : ""}`}>
        <span
          className="h-1 w-16 overflow-hidden rounded-full bg-line"
          title={`${percent}% of context budget`}
        >
          <span
            className={`block h-full rounded-full ${hot ? "bg-danger" : "bg-copper"}`}
            style={{ width: `${Math.max(percent, contextTokens > 0 ? 2 : 0)}%` }}
          />
        </span>
        {contextEstimated ? "~" : ""}
        {contextTokens.toLocaleString()} / {contextLimit.toLocaleString()} context ({percent}%)
      </span>
      <span>
        {stepsUsed} / {stepBudget} steps
      </span>
    </div>
  );
}
