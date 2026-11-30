// 내보내기 선택지 (M8, product-decisions "출력"): 묶음 형태, 이미지 포맷, 품질, 처리 범위, 위치.
// 설정은 작품마다 기억하고, 끝난 작업이면 바로 다시 내보낸다. 포맷이나 품질을 바꾸면 바뀐 페이지를 다시 그린다(AI 호출 없음).
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, useSyncExternalStore } from "react";
import { api, LANG_LABEL, useJobs, useStatus, type ExportOptions, type Job, type Lang } from "./api";
import { Button, Segmented, Sheet } from "./components";

const QUALITIES = [0, 95, 90, 85, 80, 70];

// 어디서 열든(작업 목록 팝오버 등) 앱 맨 위의 ExportHost가 띄운다: 연 곳이 닫혀도 창이 함께 사라지지 않게
let openId: number | null = null;
const subs = new Set<() => void>();
const setOpen = (id: number | null) => {
  openId = id;
  subs.forEach((f) => f());
};
export const openExport = (jobId: number) => setOpen(jobId);

export function ExportHost() {
  const id = useSyncExternalStore(
    (f) => (subs.add(f), () => subs.delete(f)),
    () => openId,
  );
  const { data: jobs } = useJobs();
  const job = id === null ? undefined : jobs?.find((j) => j.id === id);
  return job ? <ExportSheet key={job.id} job={job} onClose={() => setOpen(null)} /> : null;
}

function sep(path: string) {
  return path.includes("\\") ? "\\" : "/";
}

function dirname(path: string) {
  const i = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
  return i > 0 ? path.slice(0, i) : path;
}

/** 결과 이름 미리보기 (엔진이 같은 이름이 있으면 (2)를 붙인다) */
function preview(job: Job, o: ExportOptions) {
  const name = job.bundle_name;
  const dot = name.lastIndexOf(".");
  const archive = dot > 0 && /\.(zip|cbz)$/i.test(name);
  const stem = archive ? name.slice(0, dot) : name;
  const ext = { same: archive ? name.slice(dot) : "", folder: "", zip: ".zip", cbz: ".cbz", pdf: ".pdf" }[o.form];
  const folder = o.folder || dirname(job.output);
  return `${folder}${sep(folder)}${stem} [${job.target}]${ext}`;
}

export function ExportSheet({ job, onClose }: { job: Job; onClose: () => void }) {
  const qc = useQueryClient();
  const { data: status } = useStatus();
  const [o, setO] = useState<ExportOptions>(job.export);
  const set = (patch: Partial<ExportOptions>) => setO((cur) => ({ ...cur, ...patch }));
  const canPick = (status?.can_pick ?? false) && !!window.pywebview;
  const save = useMutation({
    mutationFn: () => api<Job>(`/jobs/${job.id}/export`, { method: "PUT", json: { options: o } }),
    onSuccess: () => {
      qc.invalidateQueries();
      onClose();
    },
  });
  const pick = async () => {
    const r = await api<{ paths: string[] }>("/pick", { json: { kind: "folder" } });
    if (r.paths[0]) set({ folder: r.paths[0] });
  };
  const redraw = o.image !== job.export.image || o.quality !== job.export.quality;
  const lossy = o.image === "jpeg" || o.image === "webp" || o.image === "same";
  const sameAs = job.bundle_name.match(/\.(zip|cbz)$/i) ? job.bundle_name.split(".").pop()!.toUpperCase() : "폴더";

  return (
    <Sheet onClose={onClose}>
      <header className="sheet-head">
        <div>
          <h2>내보내기</h2>
          <div className="muted small">
            {job.bundle_name} → {LANG_LABEL[job.target as Lang] ?? job.target}. 설정은 이 작품의 다음 묶음에도 그대로 써요.
          </div>
        </div>
        <Button kind="plain" icon="close" onClick={onClose} title="닫기" />
      </header>
      <div className="sheet-body export-grid">
        <span className="export-label">묶음 형태</span>
        <Segmented
          value={o.form}
          options={[
            { value: "same", label: `원본과 같게 (${sameAs})` },
            { value: "folder", label: "폴더" },
            { value: "zip", label: "zip" },
            { value: "cbz", label: "CBZ" },
            { value: "pdf", label: "PDF" },
          ]}
          onChange={(form) => set(form === "pdf" && o.image === "webp" ? { form, image: "same" } : { form })}
        />

        <span className="export-label">이미지 포맷</span>
        <div className="setup-col">
          <Segmented
            value={o.image}
            options={[
              { value: "same", label: "원본과 같게" },
              { value: "png", label: "PNG" },
              { value: "jpeg", label: "JPEG" },
              ...(o.form === "pdf" ? [] : [{ value: "webp" as const, label: "WebP" }]),
            ]}
            onChange={(image) => set({ image })}
          />
          {o.form === "pdf" && <div className="small muted">PDF에는 JPEG는 그대로, 나머지는 무손실로 넣어요.</div>}
        </div>

        <span className="export-label">품질</span>
        <div className="row gap-sm">
          <select
            className="field"
            value={o.quality}
            disabled={!lossy}
            onChange={(e) => set({ quality: Number(e.target.value) })}
          >
            {QUALITIES.map((q) => (
              <option key={q} value={q}>
                {q === 0 ? "원본에 맞춤" : q}
              </option>
            ))}
          </select>
          <span className="small muted">{lossy ? "JPEG·WebP에 써요. 원본에 맞춤은 JPEG 원본의 압축 설정을 그대로 써요." : "PNG는 무손실이에요."}</span>
        </div>

        <span className="export-label">처리 범위</span>
        <Segmented
          value={o.scope}
          options={[
            { value: "changed", label: "바뀐 페이지만 다시 저장" },
            { value: "all", label: "전체 다시 저장" },
          ]}
          onChange={(scope) => set({ scope })}
        />

        <span className="export-label">위치</span>
        <div className="setup-col">
          <Segmented
            value={o.folder ? "folder" : "beside"}
            options={[
              { value: "beside", label: "원본 옆" },
              { value: "folder", label: "고른 폴더" },
            ]}
            onChange={(v) => (v === "beside" ? set({ folder: "" }) : canPick ? pick() : set({ folder: o.folder || dirname(job.output) }))}
          />
          {o.folder !== "" && (
            <div className="row gap-sm">
              <input className="field grow" value={o.folder} onChange={(e) => set({ folder: e.target.value })} spellCheck={false} />
              {canPick && (
                <Button size="sm" icon="folder" onClick={pick}>
                  고르기
                </Button>
              )}
            </div>
          )}
        </div>

        <span className="export-label">결과</span>
        <div className="setup-col">
          <code className="export-path">{preview(job, o)}</code>
          <div className="small muted">
            {o.scope === "changed" ? "글자를 바꾸지 않은 페이지는 원본을 그대로 복사해요. " : "모든 페이지를 고른 포맷으로 다시 저장해요. "}
            원본은 덮어쓰지 않아요.
            {redraw && " 포맷이나 품질이 바뀌어 번역한 페이지를 다시 그려요(AI는 다시 부르지 않아요)."}
          </div>
        </div>
        {save.error && <div className="err small export-err">{String((save.error as Error).message).replace(/^\d+ /, "")}</div>}
      </div>
      <footer className="sheet-foot end">
        <Button onClick={onClose}>취소</Button>
        <Button kind="primary" icon="export" onClick={() => save.mutate()} disabled={save.isPending}>
          {job.status === "done" ? "이 설정으로 내보내기" : "저장"}
        </Button>
      </footer>
    </Sheet>
  );
}
