/**
 * Shunya brand mark — the "0" (शून्य / zero) capsule, blue over green, echoing
 * the company logo. A stadium ring with a hollow centre; the blue→green split
 * is the memorable brand device. Uses a unique gradient id per instance so
 * multiple marks on one page don't collide.
 */
let _n = 0;

export function ShunyaMark({
  size = 28,
  className,
}: {
  size?: number;
  className?: string;
}) {
  const id = `shunya-split-${++_n}`;
  return (
    <svg
      width={(size * 40) / 56}
      height={size}
      viewBox="0 0 40 56"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <defs>
        {/* slight diagonal so the split rises to the right, like the wordmark */}
        <linearGradient id={id} x1="0" y1="0" x2="0.16" y2="1">
          <stop offset="0.5" stopColor="#1595D6" />
          <stop offset="0.5" stopColor="#37A93F" />
        </linearGradient>
      </defs>
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        fill={`url(#${id})`}
        d="M20 2a14 14 0 0 1 14 14v24a14 14 0 0 1-28 0V16A14 14 0 0 1 20 2Zm0 12a6 6 0 0 0-6 6v20a6 6 0 0 0 12 0V20a6 6 0 0 0-6-6Z"
      />
    </svg>
  );
}

/** Full lockup: mark + "Shunya" wordmark, with an optional product label. */
export function ShunyaLogo({
  label = "QA Engine",
  className,
}: {
  label?: string | null;
  className?: string;
}) {
  return (
    <span className={`inline-flex items-center gap-2.5 ${className ?? ""}`}>
      <ShunyaMark size={26} />
      <span className="flex flex-col leading-none">
        <span className="font-display text-[17px] font-bold tracking-tight text-ink">
          Shunya
        </span>
        {label && (
          <span className="mt-0.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-leaf-600">
            {label}
          </span>
        )}
      </span>
    </span>
  );
}
