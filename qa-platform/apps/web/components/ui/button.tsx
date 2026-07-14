import { clsx } from "clsx";

const variants = {
  primary:
    "bg-leaf-600 hover:bg-leaf-700 text-white shadow-sm border border-leaf-700/20",
  secondary:
    "bg-surface hover:bg-surface-2 text-ink border border-line-strong",
  danger:
    "bg-[var(--danger)] hover:brightness-95 text-white border border-black/5",
  ghost: "text-muted hover:text-ink hover:bg-surface-2",
} as const;

type Variant = keyof typeof variants;

export function Button({
  children,
  variant = "primary",
  disabled,
  onClick,
  type = "button",
  className,
}: {
  children: React.ReactNode;
  variant?: Variant;
  disabled?: boolean;
  onClick?: () => void;
  type?: "button" | "submit" | "reset";
  className?: string;
}) {
  return (
    <button
      type={type}
      disabled={disabled}
      onClick={onClick}
      className={clsx(
        "inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-all duration-150 active:scale-[0.98] disabled:pointer-events-none disabled:opacity-45",
        variants[variant],
        className
      )}
    >
      {children}
    </button>
  );
}
