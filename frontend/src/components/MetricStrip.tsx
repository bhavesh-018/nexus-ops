export type MetricTone = "neutral" | "success" | "warning" | "danger";

export interface MetricStripItem {
  label: string;
  value: string | number;
  detail?: string;
  tone?: MetricTone;
}

const TONE_DOT: Record<MetricTone, string> = {
  neutral: "bg-slate-600",
  success: "bg-emerald-500",
  warning: "bg-amber-500",
  danger: "bg-rose-500"
};

export function MetricStrip({
  items,
  loading = false
}: {
  items: MetricStripItem[];
  loading?: boolean;
}) {
  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 divide-x-0 sm:divide-x divide-border rounded-md border border-border bg-surface">
      {items.map((item) => (
        <div key={item.label} className="px-4 py-3.5">
          <div className="flex items-center gap-1.5">
            {item.tone && item.tone !== "neutral" && (
              <span className={`h-1.5 w-1.5 rounded-full ${TONE_DOT[item.tone]}`} />
            )}
            <p className="text-[10.5px] font-medium uppercase tracking-[0.05em] text-slate-500">
              {item.label}
            </p>
          </div>
          <div className="mt-1.5 flex items-baseline justify-between gap-2">
            <p className="font-mono text-xl font-semibold tabular-nums text-slate-100">
              {loading ? "—" : item.value}
            </p>
            {item.detail && (
              <p className="truncate text-[11px] text-slate-500">{item.detail}</p>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
