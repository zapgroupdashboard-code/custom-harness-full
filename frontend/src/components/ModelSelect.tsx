import { useQuery } from "@tanstack/react-query";
import { listModels } from "../api";
import type { ModelOption } from "../types";

export function useModels(): ModelOption[] {
  const query = useQuery({ queryKey: ["models"], queryFn: listModels, staleTime: Infinity });
  return query.data ?? [];
}

/** Dropdown of the available models, grouped by provider. */
export function ModelSelect({
  value,
  disabled = false,
  className,
  onChange,
}: {
  value: string;
  disabled?: boolean;
  className?: string;
  onChange: (model: string) => void;
}) {
  const models = useModels();
  const providers = [...new Set(models.map((model) => model.provider))];
  const listed = models.some((model) => model.id === value);

  return (
    <select
      aria-label="Model"
      className={className}
      value={value}
      disabled={disabled}
      onChange={(event) => onChange(event.target.value)}
    >
      {/* Keep showing the saved model while the list loads, or if it was removed from the list. */}
      {!listed && <option value={value}>{value}</option>}
      {providers.map((provider) => (
        <optgroup key={provider} label={provider} className="bg-panel text-paper">
          {models
            .filter((model) => model.provider === provider)
            .map((model) => (
              <option key={model.id} value={model.id}>
                {model.name}
              </option>
            ))}
        </optgroup>
      ))}
    </select>
  );
}
