interface NexusLogoProps {
  size?: "sm" | "md" | "lg";
  showWordmark?: boolean;
  subtitle?: string;
}

const MARK_SIZES = {
  sm: "h-6 w-6",
  md: "h-8 w-8",
  lg: "h-10 w-10"
};

const WORDMARK_SIZES = {
  sm: "text-[13px]",
  md: "text-sm",
  lg: "text-base"
};

export function NexusLogo({
  size = "sm",
  showWordmark = true,
  subtitle
}: NexusLogoProps) {
  return (
    <div className="inline-flex items-center gap-2.5 select-none">
      <svg
        viewBox="0 0 32 32"
        fill="none"
        aria-hidden="true"
        className={`${MARK_SIZES[size]} shrink-0`}
      >
        <rect
          x="0.75"
          y="0.75"
          width="30.5"
          height="30.5"
          rx="7"
          fill="#10131a"
          stroke="#252c39"
          strokeWidth="1.5"
        />
        <path
          d="M9 22.5V9.5L23 22.5V13.5"
          stroke="#f1f5f9"
          strokeWidth="2.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="9" cy="22.5" r="2.1" fill="#f1f5f9" />
        <circle cx="23" cy="9.5" r="2.6" fill="#2563eb" />
      </svg>

      {showWordmark && (
        <div className="min-w-0">
          <p
            className={`${WORDMARK_SIZES[size]} font-semibold leading-tight tracking-[-0.015em] text-slate-100`}
          >
            NexusOps
          </p>
          {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
        </div>
      )}
    </div>
  );
}
