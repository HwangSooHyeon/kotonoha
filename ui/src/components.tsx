import { type ReactNode, useEffect } from "react";
import type { Job, JobStatus } from "./api";
import { statusLabel } from "./format";

// ---------- 아이콘 (선 굵기 1.8, 24 격자) ----------
const PATHS: Record<string, ReactNode> = {
  plus: <path d="M12 5v14M5 12h14" />,
  back: <path d="M15 5l-7 7 7 7" />,
  next: <path d="M9 5l7 7-7 7" />,
  close: <path d="M6 6l12 12M18 6L6 18" />,
  pause: <path d="M9 6v12M15 6v12" />,
  play: <path d="M8 5.5v13l10.5-6.5z" />,
  folder: <path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.2h7a2 2 0 0 1 2 2v7.8a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" />,
  file: (
    <>
      <path d="M7 3.5h7l4 4v12a1.5 1.5 0 0 1-1.5 1.5h-9.5A1.5 1.5 0 0 1 5.5 19.5v-14.5A1.5 1.5 0 0 1 7 3.5z" />
      <path d="M14 3.5v4h4" />
    </>
  ),
  reveal: (
    <>
      <path d="M13.5 4.5h6v6" />
      <path d="M19.5 4.5l-8 8" />
      <path d="M17.5 13.5v4.5a1.5 1.5 0 0 1-1.5 1.5h-10a1.5 1.5 0 0 1-1.5-1.5v-10a1.5 1.5 0 0 1 1.5-1.5h4.5" />
    </>
  ),
  pages: (
    <>
      <rect x="4" y="4.5" width="10" height="14" rx="1.5" />
      <path d="M17 7.5h1.5a1.5 1.5 0 0 1 1.5 1.5v10a1.5 1.5 0 0 1-1.5 1.5h-7.5a1.5 1.5 0 0 1-1.5-1.5v-.5" />
    </>
  ),
  alert: (
    <>
      <path d="M12 4l9 15.5H3z" />
      <path d="M12 10v4M12 17v.01" />
    </>
  ),
  check: <path d="M5 12.5l4.5 4.5L19 7.5" />,
  activity: <path d="M3 12h4l3-7 4 14 3-7h4" />,
  split: (
    <>
      <rect x="3.5" y="5" width="17" height="14" rx="2" />
      <path d="M12 5v14" />
    </>
  ),
  slider: (
    <>
      <rect x="3.5" y="5" width="17" height="14" rx="2" />
      <path d="M12 3v18" />
      <path d="M9.5 10l-2 2 2 2M14.5 10l2 2-2 2" />
    </>
  ),
  single: <rect x="5.5" y="4" width="13" height="16" rx="2" />,
  retry: (
    <>
      <path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3" />
      <path d="M19.5 4.5v4h-4" />
    </>
  ),
  panel: (
    <>
      <rect x="3.5" y="4.5" width="17" height="15" rx="2" />
      <path d="M14.5 4.5v15" />
    </>
  ),
  book: (
    <>
      <path d="M5 5.5A1.5 1.5 0 0 1 6.5 4h11.5v13.5H6.5A1.5 1.5 0 0 0 5 19z" />
      <path d="M5 19a1.5 1.5 0 0 0 1.5 1.5H18v-3" />
      <path d="M9 8h5" />
    </>
  ),
  undo: (
    <>
      <path d="M9 7.5H15a4.5 4.5 0 0 1 0 9H8" />
      <path d="M11.5 4.5 8.5 7.5l3 3" />
    </>
  ),
};

export function Icon({ name, size = 18 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      {PATHS[name]}
    </svg>
  );
}

// ---------- 단추 ----------
type ButtonProps = {
  children?: ReactNode;
  icon?: keyof typeof PATHS;
  kind?: "primary" | "glass" | "plain" | "danger";
  size?: "sm" | "md";
  onClick?: () => void;
  disabled?: boolean;
  title?: string;
  type?: "button" | "submit";
};

export function Button({ children, icon, kind = "glass", size = "md", onClick, disabled, title, type = "button" }: ButtonProps) {
  return (
    <button
      type={type}
      className={`btn btn-${kind} btn-${size}${children ? "" : " btn-icon"}`}
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-label={title}
    >
      {icon && <Icon name={icon} size={size === "sm" ? 15 : 17} />}
      {children && <span>{children}</span>}
    </button>
  );
}

// ---------- 상태 ----------
export function StatusChip({ job }: { job: Pick<Job, "status" | "pause_reason" | "held"> }) {
  const pilot = job.status === "paused" && job.pause_reason === "pilot";
  return (
    <span className={`chip chip-${pilot ? "pilot" : job.status}`}>
      {job.status === "running" && <span className="pulse" />}
      {statusLabel(job)}
    </span>
  );
}

export function Progress({ value, status }: { value: number; status: JobStatus }) {
  return (
    <div className={`progress progress-${status}`} role="progressbar" aria-valuenow={Math.round(value * 100)}>
      <div className="progress-fill" style={{ width: `${Math.max(2, value * 100)}%` }} />
    </div>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T;
  options: { value: T; label: string; icon?: keyof typeof PATHS }[];
  onChange: (v: T) => void;
}) {
  return (
    <div className="segmented" role="radiogroup">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          className={o.value === value ? "on" : ""}
          onClick={() => onChange(o.value)}
          title={o.label}
        >
          {o.icon && <Icon name={o.icon} size={16} />}
          <span>{o.label}</span>
        </button>
      ))}
    </div>
  );
}

// ---------- 시트 (가운데 뜨는 창) ----------
export function Sheet({ children, onClose, wide }: { children: ReactNode; onClose: () => void; wide?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`glass sheet${wide ? " sheet-wide" : ""}`} role="dialog" aria-modal>
        {children}
      </div>
    </div>
  );
}

export function Banner({ tone, children, action }: { tone: "warn" | "info" | "err"; children: ReactNode; action?: ReactNode }) {
  return (
    <div className={`glass banner banner-${tone}`}>
      <Icon name="alert" size={18} />
      <div className="banner-text">{children}</div>
      {action}
    </div>
  );
}
