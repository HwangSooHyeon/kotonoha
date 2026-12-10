import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal, flushSync } from "react-dom";
import type { Job, JobStatus, Part } from "./api";
import { statusLabel } from "./format";
import { phrase } from "./phrase";

// ---------- 아이콘 (선 굵기 1.8, 24 격자) ----------
const PATHS: Record<string, ReactNode> = {
  plus: <path d="M12 5v14M5 12h14" />,
  search: (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M15.5 15.5l5 5" />
    </>
  ),
  // 작업 목록 (점이 달린 줄 셋)
  jobs: (
    <>
      <path d="M9.5 6.5h11M9.5 12h11M9.5 17.5h11" />
      <circle cx="4.5" cy="6.5" r="1.3" fill="currentColor" stroke="none" />
      <circle cx="4.5" cy="12" r="1.3" fill="currentColor" stroke="none" />
      <circle cx="4.5" cy="17.5" r="1.3" fill="currentColor" stroke="none" />
    </>
  ),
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
  sparkle: <path d="M12 4l1.8 4.7 4.7 1.8-4.7 1.8L12 17l-1.8-4.7-4.7-1.8 4.7-1.8z" />,
  shield: <path d="M12 3.5l7 2.5v5.5c0 4.2-2.9 7.6-7 9-4.1-1.4-7-4.8-7-9V6z" />,
  eraser: (
    <>
      <path d="M8.5 19.5h11" />
      <path d="M4.6 14.6l8.5-8.5a2 2 0 0 1 2.8 0l2.5 2.5a2 2 0 0 1 0 2.8l-7.3 7.3a2.8 2.8 0 0 1-4 0l-2.5-2.5a1.1 1.1 0 0 1 0-1.6z" />
      <path d="M9 10.2l5.3 5.3" />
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
      {/* 톱니 8개 (반지름 7.3 ↔ 9.7) */}
      <path d="M19.05 10.11L21.59 10.57L21.59 13.43L19.05 13.89L18.32 15.65L19.8 17.77L17.77 19.8L15.65 18.32L13.89 19.05L13.43 21.59L10.57 21.59L10.11 19.05L8.35 18.32L6.23 19.8L4.2 17.77L5.68 15.65L4.95 13.89L2.41 13.43L2.41 10.57L4.95 10.11L5.68 8.35L4.2 6.23L6.23 4.2L8.35 5.68L10.11 4.95L10.57 2.41L13.43 2.41L13.89 4.95L15.65 5.68L17.77 4.2L19.8 6.23L18.32 8.35z" />
      <circle cx="12" cy="12" r="3" />
    </>
  ),
  export: (
    <>
      <path d="M12 14.5V3.5M8 7.5l4-4 4 4" />
      <path d="M7.5 10.5H6a1.5 1.5 0 0 0-1.5 1.5v7A1.5 1.5 0 0 0 6 20.5h12a1.5 1.5 0 0 0 1.5-1.5v-7a1.5 1.5 0 0 0-1.5-1.5h-1.5" />
    </>
  ),
  // 파일에서 들여오기 (export의 반대: 화살표가 상자 안으로)
  import: (
    <>
      <path d="M12 3.5v11M8 10.5l4 4 4-4" />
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
  on?: boolean; // 켜진 상태 (지금 그 화면에 있다)
};

export function Button({ children, icon, kind = "glass", size = "md", onClick, disabled, title, type = "button", on }: ButtonProps) {
  return (
    <button
      type={type}
      className={`btn btn-${kind} btn-${size}${children ? "" : " btn-icon"}${on ? " on" : ""}`}
      aria-pressed={on}
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-label={title}
    >
      {/* 아이콘은 짝수 크기: 단추 안쪽(테두리 1px씩 뺀 26·32px)에서 가운데가 픽셀 경계에 맞는다 (1배 화면에서 흐려지거나 반 픽셀 밀리지 않게) */}
      {icon && <Icon name={icon} size={size === "sm" ? 14 : 16} />}
      {children && (
        <span className="btn-label">
          <span>{children}</span>
        </span>
      )}
    </button>
  );
}

// ---------- 검색 칸 (창 맨 위 띠) ----------
/** ⌘F(Windows·Linux: Ctrl+F)로 들어가고 Esc로 지운다. */
export function SearchField({
  value,
  onChange,
  placeholder,
  clearTitle,
  disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  clearTitle: string;
  disabled?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey !== e.ctrlKey && e.key.toLowerCase() === "f" && !e.shiftKey && !e.altKey) {
        e.preventDefault();
        input.current?.focus();
        input.current?.select();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <label className={`search-field${value ? " filled" : ""}`}>
      <Icon name="search" size={14} />
      <input
        ref={input}
        type="search"
        disabled={disabled}
        value={value}
        placeholder={placeholder}
        aria-label={placeholder}
        spellCheck={false}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault(); // 검색어만 지운다 (설정은 그대로)
            onChange("");
            input.current?.blur();
          }
        }}
      />
      {value && (
        <button type="button" className="search-clear" title={clearTitle} aria-label={clearTitle} onClick={() => onChange("")}>
          <Icon name="close" size={12} />
        </button>
      )}
    </label>
  );
}

// ---------- 잠깐 뜨는 안내 (화면 아래) ----------
type Notice = { id: number; text: string; tone: "info" | "err" };
let notices: Notice[] = [];
let noticeSeq = 0;
const noticeSubs = new Set<() => void>();
const emitNotices = () => noticeSubs.forEach((f) => f());

/** 화면 아래에 안내를 잠깐 띄운다 (7초, 눌러서 닫기). */
export function notify(text: string, tone: Notice["tone"] = "info") {
  const id = ++noticeSeq;
  notices = [...notices.slice(-2), { id, text: phrase(text), tone }];
  emitNotices();
  window.setTimeout(() => {
    notices = notices.filter((n) => n.id !== id);
    emitNotices();
  }, 7000);
}

export function NoticeHost() {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((n) => n + 1);
    noticeSubs.add(f);
    return () => void noticeSubs.delete(f);
  }, []);
  // 틀은 늘 둔다: 비어도 지워지지 않아야 마지막 안내도 사라지는 움직임(useExit)을 보일 수 있다
  return createPortal(
    <div className="notices" role="status" aria-live="polite">
      {notices.map((n) => (
        <NoticeItem key={n.id} n={n} />
      ))}
    </div>,
    document.body,
  );
}

function NoticeItem({ n }: { n: Notice }) {
  const ref = useExit<HTMLButtonElement>(); // 사라질 때도 움직인다 (.notice.leaving)
  return (
    <button
      ref={ref}
      type="button"
      className={`glass notice notice-${n.tone}`}
      onClick={() => {
        notices = notices.filter((x) => x.id !== n.id);
        emitNotices();
      }}
    >
      <Icon name={n.tone === "err" ? "alert" : "check"} size={16} />
      <span>{n.text}</span>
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
  // 고른 표시(알약)는 따로 그려서 옆 칸으로 미끄러지게 한다. 고를 때만 움직이고, 칸 폭이 바뀔 때(창 크기)는 바로 따라간다.
  const box = useRef<HTMLDivElement>(null);
  const [pill, setPill] = useState<{ x: number; w: number; anim: boolean } | null>(null);
  const shown = useRef<T | null>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = (anim: boolean) => {
      const on = el.querySelector<HTMLElement>("button.on");
      setPill(on ? { x: on.offsetLeft, w: on.offsetWidth, anim } : null);
    };
    measure(shown.current !== null && shown.current !== value);
    shown.current = value;
    let first = true; // observe 직후 한 번 오는 알림은 건너뛴다 (방금 시작한 움직임을 끊지 않게)
    const ro = new ResizeObserver(() => (first ? (first = false) : measure(false)));
    el.querySelectorAll("button").forEach((b) => ro.observe(b));
    return () => ro.disconnect();
  }, [value, options.length]);
  return (
    <div className="segmented" role="radiogroup" ref={box}>
      {pill && (
        <span className={`seg-pill${pill.anim ? " anim" : ""}`} style={{ transform: `translateX(${pill.x}px)`, width: pill.w }} aria-hidden />
      )}
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          className={`${o.value === value ? "on" : ""}${o.icon ? " has-icon" : ""}`}
          onClick={() => onChange(o.value)}
          title={o.label}
          aria-label={o.label}
        >
          {o.icon && <Icon name={o.icon} size={16} />}
          {/* 좁아지면 폭이 0으로 접힌다 (styles.css .seg-label) */}
          <span className="seg-label">
            <span>{o.label}</span>
          </span>
        </button>
      ))}
    </div>
  );
}

const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** 화면 바꾸기: 지원하는 웹뷰에서는 짧게 겹쳐 바뀐다 (View Transitions). 유리 패널도 사진으로 찍어 겹치므로 흐림이 깨지지 않는다. */
export function withTransition(change: () => void) {
  const doc = document as Document & { startViewTransition?: (cb: () => void) => unknown };
  if (!doc.startViewTransition || reducedMotion()) return change();
  doc.startViewTransition(() => flushSync(change));
}

/** 사라질 때도 움직이게: 빠지는 순간 복사본을 그 자리에 남겨 .leaving 움직임을 돌린 뒤 지운다.
 *  닫는 쪽(부모)이 무엇이든 상관없이 동작한다. 복사본은 누를 수 없다. */
export function useExit<E extends HTMLElement>() {
  const ref = useRef<E>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    return () => {
      const parent = el?.parentNode;
      if (!el || !parent) return;
      const next = el.nextSibling;
      const ghost = el.cloneNode(true) as HTMLElement;
      // 정말 빠졌을 때만 남긴다 (개발 모드 StrictMode 는 빼지 않고 정리만 한 번 더 부른다)
      queueMicrotask(() => {
        if (el.isConnected || !parent.isConnected) return;
        ghost.classList.add("leaving");
        ghost.setAttribute("aria-hidden", "true");
        ghost.inert = true;
        parent.insertBefore(ghost, next?.parentNode === parent ? next : null);
        const done = () => ghost.remove();
        ghost.addEventListener("animationend", (e) => e.target === ghost && done());
        setTimeout(done, 700);
      });
    };
  }, []);
  return ref;
}

/** useExit 를 쓰는 div (조건부로 그리는 팝오버·메뉴용) */
export function ExitDiv({ className, children }: { className: string; children: ReactNode }) {
  const ref = useExit<HTMLDivElement>();
  return (
    <div className={className} ref={ref}>
      {children}
    </div>
  );
}

// ---------- 시트 (가운데 뜨는 창) ----------
/** hidden: 위에 다른 시트를 띄우는 동안 상태는 두고 가린다 (Esc도 받지 않는다).
 *  fit: 폭을 고정하지 않고 선택지(단추 줄)에 맞춘다 — 언어마다 폭이 달라도 줄이 넘치지 않게 (설명 글은 그 폭 안에서 꺾는다) */
export function Sheet({
  children,
  onClose,
  wide,
  fit,
  size,
  hidden,
}: {
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
  fit?: boolean;
  size?: "xl";
  hidden?: boolean;
}) {
  useEffect(() => {
    if (hidden) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && (e.preventDefault(), onClose()); // 받았다고 남긴다: 밑의 설정은 그대로
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, hidden]);
  const scrim = useExit<HTMLDivElement>();
  // body에 띄운다: 유리 패널(backdrop-filter) 안에서 열면 fixed 위치가 그 패널 기준이 되어 버린다
  return createPortal(
    <div className="scrim" ref={scrim} hidden={hidden} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`glass sheet${wide ? " sheet-wide" : ""}${fit ? " sheet-fit" : ""}${size ? ` sheet-${size}` : ""}`} role="dialog" aria-modal>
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
