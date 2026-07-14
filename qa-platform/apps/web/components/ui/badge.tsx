import { clsx } from "clsx";

const variants = {
  default: "bg-brand-50 text-brand-700 border-brand-200",
  success: "bg-leaf-50 text-leaf-700 border-leaf-200",
  warning: "bg-[var(--warning-tint)] text-[var(--warning)] border-amber-200",
  danger: "bg-[var(--danger-tint)] text-[var(--danger)] border-red-200",
  muted: "bg-surface-2 text-muted border-line",
  critical: "bg-[var(--danger-tint)] text-[var(--danger)] border-red-300",
  high: "bg-orange-50 text-orange-700 border-orange-200",
  medium: "bg-[var(--warning-tint)] text-[var(--warning)] border-amber-200",
  low: "bg-brand-50 text-brand-700 border-brand-200",
} as const;

type Variant = keyof typeof variants;

export function Badge({
  children,
  variant = "default",
  className,
}: {
  children: React.ReactNode;
  variant?: Variant;
  className?: string;
}) {
  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-semibold",
        variants[variant],
        className
      )}
    >
      {children}
    </span>
  );
}
