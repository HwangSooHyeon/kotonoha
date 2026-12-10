// 내보내기 선택지 (M8, product-decisions "출력"): 내보낼 파일 형식(묶음 형태), 이미지 포맷, 품질, 처리 범위, 위치.
// 설정은 작품마다 기억하고, 끝난 작업이면 바로 다시 내보낸다. 포맷이나 품질을 바꾸면 바뀐 페이지를 다시 그린다(AI 호출 없음).
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, useSyncExternalStore } from "react";
import { api, LANG_LABEL, useJobs, useStatus, type ExportOptions, type Job, type Lang, errText, isStatus } from "./api";
import { Button, Segmented, Sheet, notify } from "./components";
import { msgs, useT } from "./i18n";
import { pathBreaks, sameOutput } from "./phrase";

const M = msgs({
  ko: {
    title: "내보내기",
    intro: (name: string, lang: string) => `${name} → ${lang}. 내보내기 설정은 이 작품 전체에 동일하게 적용돼요.`,
    close: "닫기",
    form: "내보낼 파일 형식",
    folder: "폴더",
    sameAs: (kind: string) => `원본과 같게 (${kind})`,
    image: "이미지 포맷",
    same: "원본과 같게",
    pdfNote: "PDF로 내보낼 때는 JPEG는 그대로, 나머지는 무손실로 넣어요.",
    quality: "품질",
    matchOriginal: "원본에 맞춤",
    lossyNote: "JPEG·WebP에 써요. 원본에 맞춤은 JPEG 원본의 압축 설정을 그대로 써요.",
    pngNote: "PNG는 무손실이에요.",
    scope: "처리 범위",
    changedOnly: "바뀐 페이지만 다시 저장",
    all: "전체 다시 저장",
    where: "위치",
    beside: "원본 옆",
    chosen: "사용자 지정 폴더",
    choose: "변경",
    openFolder: "폴더 열기",
    folderMissing: "폴더를 찾을 수 없어요. 경로를 확인해 주세요.",
    result: "결과",
    copyNote: "글자를 바꾸지 않은 페이지는 원본을 그대로 복사해요. ",
    allNote: "모든 페이지를 고른 포맷으로 다시 저장해요. ",
    noOverwrite: "원본은 덮어쓰지 않아요.",
    redrawNote: " 포맷이나 품질이 바뀌어 번역한 페이지를 다시 그려요(AI는 다시 부르지 않아요).",
    nowAt: ["지금 파일은 「", "」에 있어요. 이 설정으로 내보내면 위 경로에 새로 만들어요."],
    cancel: "취소",
    exportNow: "이 설정으로 내보내기",
    save: "저장",
  },
  en: {
    title: "Export",
    intro: (name: string, lang: string) => `${name} → ${lang}. Export settings apply to this whole work.`,
    close: "Close",
    form: "Export as",
    folder: "Folder",
    sameAs: (kind: string) => `Same as original (${kind})`,
    image: "Image format",
    same: "Same as original",
    pdfNote: "When exporting as PDF, JPEG pages go in as they are and everything else is stored losslessly.",
    quality: "Quality",
    matchOriginal: "Match original",
    lossyNote: "Used for JPEG and WebP. Match original keeps the compression settings of the original JPEG.",
    pngNote: "PNG is lossless.",
    scope: "Pages to re-save",
    changedOnly: "Changed pages only",
    all: "All pages",
    where: "Location",
    beside: "Next to the original",
    chosen: "Chosen folder",
    choose: "Change",
    openFolder: "Open folder",
    folderMissing: "Folder not found. Check the path.",
    result: "Output",
    copyNote: "Pages whose text wasn't changed are copied from the original as they are. ",
    allNote: "Every page is saved again in the chosen format. ",
    noOverwrite: "The original is never overwritten.",
    redrawNote: " The format or quality changed, so translated pages will be redrawn (no AI calls).",
    nowAt: ["The current file is at “", "”. Exporting with these settings makes a new one at the path above."],
    cancel: "Cancel",
    exportNow: "Export with these settings",
    save: "Save",
  },
  ja: {
    title: "書き出し",
    intro: (name: string, lang: string) => `${name} → ${lang}。書き出し設定はこの作品全体に同じように適用されます。`,
    close: "閉じる",
    form: "書き出す形式",
    folder: "フォルダー",
    sameAs: (kind: string) => `元と同じ (${kind})`,
    image: "画像形式",
    same: "元と同じ",
    pdfNote: "PDFで書き出すときは、JPEGはそのまま、それ以外は可逆圧縮で入れます。",
    quality: "品質",
    matchOriginal: "元に合わせる",
    lossyNote: "JPEG・WebPに使います。「元に合わせる」では元のJPEGの圧縮設定をそのまま使います。",
    pngNote: "PNGは可逆圧縮です。",
    scope: "保存範囲",
    changedOnly: "変更したページのみ再保存",
    all: "すべて再保存",
    where: "保存先",
    beside: "元ファイルの隣",
    chosen: "選んだフォルダー",
    choose: "変更",
    openFolder: "フォルダーを開く",
    folderMissing: "フォルダーが見つかりません。パスを確認してください。",
    result: "出力",
    copyNote: "文字を変えていないページは元の画像をそのままコピーします。",
    allNote: "すべてのページを選んだ形式で保存し直します。",
    noOverwrite: "元ファイルは上書きしません。",
    redrawNote: "形式や品質が変わったため、翻訳したページを描き直します(AIは呼び出しません)。",
    nowAt: ["今のファイルは「", "」にあります。この設定で書き出すと、上のパスに新しく作ります。"],
    cancel: "キャンセル",
    exportNow: "この設定で書き出し",
    save: "保存",
  },
});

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
  const raw = o.folder || job.source_dir; // 원본 옆: 지난 출력의 폴더가 아니다 (사용자 지정 폴더로 내보냈다 되돌렸을 수 있다)
  const folder = raw.replace(/[/\\]+$/, ""); // 적어 넣은 폴더 끝의 / 는 엔진(Path)처럼 뺀다: 「…/out//이름」이 되지 않게
  return `${folder}${sep(raw)}${stem} [${job.target}]${ext}`;
}

export function ExportSheet({ job, onClose }: { job: Job; onClose: () => void }) {
  const m = useT(M);
  const qc = useQueryClient();
  const { data: status } = useStatus();
  const [o, setO] = useState<ExportOptions>(job.work_export); // 작품 전체에 같은 설정 (다른 권에서 바꾼 것도 보인다)
  const set = (patch: Partial<ExportOptions>) => setO((cur) => ({ ...cur, ...patch }));
  const canPick = (status?.can_pick ?? false) && !!window.pywebview;
  const save = useMutation({
    mutationFn: () => api<Job>(`/jobs/${job.id}/export`, { method: "PUT", json: { options: o } }),
    onSuccess: () => {
      qc.invalidateQueries();
      onClose();
    },
  });
  // 지금 고른 저장 폴더를 연다 (원본 옆이면 원본 폴더). 지난 출력이 거기 있으면 Finder가 골라 보인다
  const openFolder = useMutation({
    mutationFn: () => api(`/jobs/${job.id}/open-folder`, { json: { folder: o.folder } }),
    onError: (e) => notify(isStatus(e, 404) ? m.folderMissing : errText(e), "err"),
  });
  const pick = async () => {
    const r = await api<{ paths: string[] }>("/pick", { json: { kind: "folder" } });
    if (r.paths[0]) set({ folder: r.paths[0] });
  };
  const redraw = o.image !== job.export.image || o.quality !== job.export.quality;
  const lossy = o.image === "jpeg" || o.image === "webp" || o.image === "same";
  const sameAs = job.bundle_name.match(/\.(zip|cbz)$/i) ? job.bundle_name.split(".").pop()!.toUpperCase() : m.folder;

  return (
    <Sheet onClose={onClose} fit>
      <header className="sheet-head">
        <div>
          <h2>{m.title}</h2>
          <div className="muted small">{m.intro(job.bundle_name, LANG_LABEL[job.target as Lang] ?? job.target)}</div>
        </div>
        <Button kind="plain" icon="close" onClick={onClose} title={m.close} />
      </header>
      <div className="sheet-body export-grid">
        <span className="export-label">{m.form}</span>
        <Segmented
          value={o.form}
          options={[
            { value: "same", label: m.sameAs(sameAs) },
            { value: "folder", label: m.folder },
            { value: "zip", label: "zip" },
            { value: "cbz", label: "CBZ" },
            { value: "pdf", label: "PDF" },
          ]}
          onChange={(form) => set(form === "pdf" && o.image === "webp" ? { form, image: "same" } : { form })}
        />

        <span className="export-label">{m.image}</span>
        <div className="setup-col">
          <Segmented
            value={o.image}
            options={[
              { value: "same", label: m.same },
              { value: "png", label: "PNG" },
              { value: "jpeg", label: "JPEG" },
              ...(o.form === "pdf" ? [] : [{ value: "webp" as const, label: "WebP" }]),
            ]}
            onChange={(image) => set({ image })}
          />
          {/* PDF 안내는 늘 보인다: 고를 때 생기면 시트가 늘어났다. 펼치는 애니메이션은 기기(WebKit)에서 끝이 툭 끊겼다 (12-11 기기 확인) */}
          <div className="small muted">{m.pdfNote}</div>
        </div>

        <span className="export-label">{m.quality}</span>
        <div className="row gap-sm">
          <select
            className="field"
            value={o.quality}
            disabled={!lossy}
            onChange={(e) => set({ quality: Number(e.target.value) })}
          >
            {QUALITIES.map((q) => (
              <option key={q} value={q}>
                {q === 0 ? m.matchOriginal : q}
              </option>
            ))}
          </select>
          <span className="small muted">{lossy ? m.lossyNote : m.pngNote}</span>
        </div>

        <span className="export-label">{m.scope}</span>
        <Segmented
          value={o.scope}
          options={[
            { value: "changed", label: m.changedOnly },
            { value: "all", label: m.all },
          ]}
          onChange={(scope) => set({ scope })}
        />

        <span className="export-label">{m.where}</span>
        <div className="setup-col">
          <Segmented
            value={o.folder ? "folder" : "beside"}
            options={[
              { value: "beside", label: m.beside },
              { value: "folder", label: m.chosen },
            ]}
            onChange={(v) => (v === "beside" ? set({ folder: "" }) : canPick ? pick() : set({ folder: o.folder || dirname(job.output) }))}
          />
          {o.folder !== "" && (
            <div className="row gap-sm">
              <input className="field grow" value={o.folder} onChange={(e) => set({ folder: e.target.value })} spellCheck={false} />
              {canPick && (
                <Button size="sm" icon="folder" onClick={pick}>
                  {m.choose}
                </Button>
              )}
            </div>
          )}
        </div>

        <span className="export-label">{m.result}</span>
        <div className="setup-col">
          <div className="row gap-sm export-out">
            <code className="export-path grow">{pathBreaks(preview(job, o))}</code>
            <Button size="sm" icon="reveal" onClick={() => openFolder.mutate()} disabled={openFolder.isPending}>
              {m.openFolder}
            </Button>
          </div>
          {/* 지금 파일이 다른 곳에 있으면 알린다: 「위치 열기」는 그곳을 연다 (설정이 작품 전체에 같아 다른 권에서 바뀌었을 때 등, 12-11 기기 확인) */}
          {job.output_exists && !sameOutput(job.output, preview(job, o)) && (
            <div className="small muted export-now-at">
              {m.nowAt[0]}
              {pathBreaks(job.output)}
              {m.nowAt[1]}
            </div>
          )}
          <div className="small muted">
            {o.scope === "changed" ? m.copyNote : m.allNote}
            {m.noOverwrite}
            {redraw && m.redrawNote}
          </div>
        </div>
        {save.error && <div className="err small export-err">{errText(save.error)}</div>}
      </div>
      <footer className="sheet-foot end">
        <Button onClick={onClose}>{m.cancel}</Button>
        <Button kind="primary" icon="export" onClick={() => save.mutate()} disabled={save.isPending}>
          {job.status === "done" ? m.exportNow : m.save}
        </Button>
      </footer>
    </Sheet>
  );
}
