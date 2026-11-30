import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { Job, JobStatus, Part } from "./api";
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
  pencil: (
    <>
      <path d="M15.5 5.5l3 3L8.5 18.5l-4 1 1-4z" />
      <path d="M13.5 7.5l3 3" />
    </>
  ),
  cursor: <path d="M6 4.5l12 6.2-5.3 1.6-2.2 5.2z" />,
  bubble: (
    <>
      <path d="M12 4.5c4.7 0 8.5 2.9 8.5 6.5s-3.8 6.5-8.5 6.5c-1 0-2-.1-2.9-.4L5 19l1-3.6C4.4 14.2 3.5 12.7 3.5 11c0-3.6 3.8-6.5 8.5-6.5z" />
      <path d="M12 8.5v5M9.5 11h5" />
    </>
  ),
  brush: (
    <>
      <path d="M19.5 4.5l-8 8" />
      <path d="M11.5 12.5c-2-.6-4.3.6-4.6 3-.2 1.6-1 2.5-2.4 3 3.8 1.4 7.5 0 8-3 .2-1-.2-2.2-1-3z" />
    </>
  ),
  trash: (
    <>
      <path d="M5 7h14M10 7V5h4v2" />
      <path d="M6.5 7l1 12a1.5 1.5 0 0 0 1.5 1.4h6a1.5 1.5 0 0 0 1.5-1.4l1-12" />
    </>
  ),
  merge: (
    <>
      <path d="M6 4.5v4a4 4 0 0 0 4 4h4a4 4 0 0 1 4 4v3" />
      <path d="M18 4.5v4a4 4 0 0 1-4 4" />
      <path d="M15.5 17l2.5 2.5 2.5-2.5" />
    </>
  ),
  zoomIn: (
    <>
      <circle cx="10.5" cy="10.5" r="6" />
      <path d="M15 15l5 5M10.5 8v5M8 10.5h5" />
    </>
  ),
  zoomOut: (
    <>
      <circle cx="10.5" cy="10.5" r="6" />
      <path d="M15 15l5 5M8 10.5h5" />
    </>
  ),
  link: (
    <>
      <path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" />
      <path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" />
    </>
  ),
  gear: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 3.5v2.2M12 18.3v2.2M3.5 12h2.2M18.3 12h2.2M6 6l1.6 1.6M16.4 16.4L18 18M6 18l1.6-1.6M16.4 7.6L18 6" />
    </>
  ),
  export: (
    <>
      <path d="M12 14.5V3.5M8 7.5l4-4 4 4" />
      <path d="M7.5 10.5H6a1.5 1.5 0 0 0-1.5 1.5v7A1.5 1.5 0 0 0 6 20.5h12a1.5 1.5 0 0 0 1.5-1.5v-7a1.5 1.5 0 0 0-1.5-1.5h-1.5" />
    </>
  ),
  eye: (
    <>
      <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" />
      <circle cx="12" cy="12" r="2.8" />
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
/** hidden: 위에 다른 시트를 띄우는 동안 상태는 두고 가린다 (Esc도 받지 않는다) */
export function Sheet({
  children,
  onClose,
  wide,
  size,
  hidden,
}: {
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
  size?: "xl";
  hidden?: boolean;
}) {
  useEffect(() => {
    if (hidden) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, hidden]);
  // body에 띄운다: 유리 패널(backdrop-filter) 안에서 열면 fixed 위치가 그 패널 기준이 되어 버린다
  return createPortal(
    <div className="scrim" hidden={hidden} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`glass sheet${wide ? " sheet-wide" : ""}${size ? ` sheet-${size}` : ""}`} role="dialog" aria-modal>
        {children}
      </div>
    </div>,
    document.body,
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

/** 페이지 그림이 틀을 가득 채운다: 한 장, 또는 웹툰 조각들을 위에서 아래로 이어 붙인 것 */
export function PageImage({ src, parts }: { src: (part?: number) => string; parts: Part[] | null }) {
  if (!parts) return <img src={src()} alt="" draggable={false} />;
  const W = Math.max(...parts.map((p) => p.w));
  const H = parts.reduce((n, p) => n + p.h, 0);
  return (
    <div className="strip-img">
      {parts.map((p, k) => (
        <img
          key={k}
          src={src(k)}
          alt=""
          draggable={false}
          loading="lazy"
          style={{ width: `${(p.w / W) * 100}%`, height: `${(p.h / H) * 100}%` }}
        />
      ))}
    </div>
  );
}

/** 틀(ref) 안에 비율을 지켜 n장을 나란히 넣을 때 한 장의 크기 (px).
 * width: 폭에만 맞춘다 (웹툰: 세로로 스크롤). maxW: 한 장의 최대 폭 */
export function useFit(ratio: number, n: number, gap = 12, width = false, maxW = Infinity) {
  const ref = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState<{ w: number; h: number } | null>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const { width: cw, height } = el.getBoundingClientRect();
      const across = (cw - gap * (n - 1) - (width ? 40 : 0)) / n; // 세로 스크롤 막대와 여백
      const w = Math.max(0, Math.min(across, width ? maxW : height * ratio));
      setFit({ w, h: w / ratio });
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ratio, n, gap, width, maxW]);
  return { ref, fit };
}
