"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { STAGE_STATUS, STAGE_TITLE, modelName } from "@/components/admin/import-status";
import type { ImportDetail, ImportEvent, ImportStage, StageId, StageStatus } from "@/lib/admin";
import { cn } from "@/lib/utils";

/** The three parts of an import: pictures come in, meet the graph, and new products are built. */
const PHASES: { title: string; stages: StageId[] }[] = [
  { title: "Nhận ảnh", stages: ["read", "fetch", "ocr"] },
  { title: "Đối chiếu với đồ thị", stages: ["match", "dedupe", "publish"] },
  { title: "Đưa sản phẩm mới vào đồ thị", stages: ["enrich", "verify", "graph", "publish_new"] },
];

const UNIT: Record<ImportStage["unit"], string> = { rows: "dòng", images: "ảnh", products: "sản phẩm" };

export const RELATION_LABEL: Record<string, string> = {
  IS_A: "Loại hàng",
  MADE_BY: "Hãng",
  TREATS: "Công dụng",
  HAS_INGREDIENT: "Thành phần",
  FITS: "Lắp cho",
  ORIGIN: "Xuất xứ",
};

type Part = { label: string; value: number; className: string };
const KEPT = "bg-brand";
const SECOND = "bg-brand/45";
const DROPPED = "bg-muted-foreground/45";
const HELD = "bg-warn";
const FAILED = "bg-danger";

function number(value: number): string {
  return value.toLocaleString("vi-VN");
}

export function duration(seconds: number): string {
  if (seconds < 1) return "dưới 1 giây";
  const whole = Math.round(seconds);
  if (whole < 60) return `${whole} giây`;
  const minutes = Math.floor(whole / 60);
  return `${minutes} phút ${String(whole % 60).padStart(2, "0")} giây`;
}

function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString("vi-VN", { hour12: false });
}

/** What happened to the items of a stage, as meter parts and the same numbers in words. */
function parts(stage: ImportStage): Part[] {
  const c = stage.counts;
  const part = (label: string, key: string, className: string): Part => ({ label, value: c[key] ?? 0, className });
  switch (stage.id) {
    case "fetch":
      return [
        part("tải được", "downloaded", KEPT),
        part("trùng ảnh đã có", "duplicate", DROPPED),
        part("lỗi tải", "failed", FAILED),
      ];
    case "match":
      return [
        part("sản phẩm có sẵn", "existing", KEPT),
        part("sản phẩm mới", "new", SECOND),
        part("chờ bạn chọn", "waiting", HELD),
      ];
    case "dedupe":
      return stage.total
        ? [
            { label: "giữ lại", value: Math.max(0, stage.done - (c.removed ?? 0)), className: KEPT },
            part("bỏ vì gần trùng", "removed", DROPPED),
            part("chờ so khớp tên", "held", HELD),
          ]
        : [];
    case "verify":
      return [
        part("xác nhận", "confirmed", KEPT),
        part("chưa chắc, tạm giữ", "unsure", HELD),
        part("bác bỏ", "rejected", FAILED),
      ];
    default:
      return [];
  }
}

/** Facts of a stage that are not shares of its meter. */
function notes(stage: ImportStage): { text: string; tone?: "danger" | "warn" }[] {
  const c = stage.counts;
  const out: { text: string; tone?: "danger" | "warn" }[] = [];
  const say = (key: string, text: (n: string) => string, tone?: "danger" | "warn") => {
    if (c[key]) out.push({ text: text(number(c[key])), tone });
  };
  switch (stage.id) {
    case "read":
      say("valid", (n) => `${n} dòng ảnh hợp lệ`);
      say("skipped", (n) => `${n} dòng bị bỏ qua`, "warn");
      break;
    case "match":
      say("waiting_images", (n) => `${n} ảnh đang chờ theo tên chưa chọn`, "warn");
      break;
    case "publish":
      say("products", (n) => `${n} sản phẩm nhận thêm ảnh`);
      break;
    case "enrich":
      say("images", (n) => `bằng chứng từ ${n} ảnh`);
      say("failed", (n) => `${n} sản phẩm lỗi`, "danger");
      break;
    case "verify":
      say("corrected", (n) => `${n} phân loại được sửa`);
      say("flagged", (n) => `${n} phân loại cần người xem`, "warn");
      say("failed", (n) => `${n} sản phẩm chưa kiểm được`, "danger");
      say("unchecked", (n) => `${n} sản phẩm không có gì để kiểm`);
      break;
    case "graph":
      say("live", (n) => `${n} sản phẩm đã vào đồ thị`);
      say("unreleased", (n) => `${n} sản phẩm chờ áp dụng`, "warn");
      break;
    case "publish_new":
      say("products", (n) => `ảnh của ${n} sản phẩm mới, nạp sau khi áp dụng`);
      break;
  }
  return out;
}

/** ``started``: part of the work is done, but the step is not the one running now. */
function StageIcon({ status, started }: { status: StageStatus; started: boolean }) {
  const base = "relative z-10 flex size-7 shrink-0 items-center justify-center rounded-full border-2";
  if (status === "running") {
    return (
      <span aria-hidden="true" className={cn(base, "border-brand-soft bg-surface")}>
        <span className="absolute -inset-0.5 animate-spin rounded-full border-2 border-transparent border-t-brand motion-reduce:animate-none motion-reduce:border-brand" />
        <span className="size-2 rounded-full bg-brand" />
      </span>
    );
  }
  const look: Record<Exclude<StageStatus, "running">, [string, ReactNode]> = {
    done: ["border-brand bg-brand text-brand-foreground", <path key="i" d="M3.5 8.5l3 3 6-7" />],
    waiting: ["border-warn bg-warn-soft text-warn", <path key="i" d="M6 4.5v7M10 4.5v7" />],
    failed: ["border-danger bg-danger-soft text-danger", <path key="i" d="M8 3.8v5M8 11.8v.4" />],
    skipped: ["border-border bg-surface text-muted-foreground", <path key="i" d="M5 8h6" />],
    pending: [started ? "border-brand bg-surface" : "border-border bg-surface", null],
  };
  const [className, path] = look[status];
  return (
    <span aria-hidden="true" className={cn(base, className)}>
      {path && (
        <svg viewBox="0 0 16 16" className="size-3.5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          {path}
        </svg>
      )}
    </span>
  );
}

/** A bar of ``total``; its parts say what happened to the items already handled, and ``busy``
 * items follow them while a model works on them. */
function Meter({
  total,
  done,
  split,
  label,
  busy = 0,
}: {
  total: number;
  done: number;
  split: Part[];
  label: string;
  busy?: number;
}) {
  const width = (value: number) => `${total ? Math.min(100, (100 * value) / total) : 0}%`;
  const shown = split.filter((p) => p.value > 0);
  const inFlight = Math.max(0, Math.min(busy, total - done));
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={total || 1}
      aria-valuenow={Math.min(done, total)}
      className="flex h-2 w-full gap-px overflow-hidden rounded-full bg-border/70"
    >
      {(shown.length ? shown : [{ label: "", value: done, className: KEPT }]).map((p, i) => (
        <span
          key={p.label || i}
          className={cn("h-full transition-[width] duration-500 ease-out", p.className)}
          style={{ width: width(p.value) }}
        />
      ))}
      {inFlight > 0 && (
        <span className="h-full animate-pulse bg-brand/40 motion-reduce:animate-none" style={{ width: width(inFlight) }} />
      )}
    </div>
  );
}

function Legend({ items }: { items: Part[] }) {
  return (
    <>
      {items
        .filter((p) => p.value > 0)
        .map((p) => (
          <span key={p.label} className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className={cn("size-2 rounded-full", p.className)} />
            <span className="font-semibold tabular-nums text-foreground">{number(p.value)}</span>
            {p.label}
          </span>
        ))}
    </>
  );
}

function StageRow({
  stage,
  model,
  batches,
  children,
}: {
  stage: ImportStage;
  model: string | null;
  /** The batches a model is working on in this stage. */
  batches: ImportDetail["pipeline"]["active"];
  children?: ReactNode;
}) {
  const split = parts(stage);
  const claims = stage.id === "verify";
  const relations = Object.entries(stage.counts.by_relation ?? {});
  const started = stage.done > 0;
  const dim = stage.status === "skipped" || (stage.status === "pending" && !started);
  const [statusLabel] = STAGE_STATUS[stage.status];
  const extra = notes(stage);
  const working = stage.status === "running" ? batches : [];
  const inFlight = working.reduce((sum, batch) => sum + batch.names.length, 0);
  const claimTotal = stage.counts.claims ?? 0;

  return (
    <li
      aria-current={stage.status === "running" ? "step" : undefined}
      className="group/stage relative flex gap-3 pb-1"
    >
      {/* the rail that joins one step to the next */}
      <span aria-hidden="true" className="absolute bottom-0 left-[13px] top-7 w-0.5 bg-border group-last/stage:hidden" />
      <StageIcon status={stage.status} started={started} />
      {/* name, what happened, how many: three columns on wide screens; on narrow ones the
          numbers sit beside the name and the details take the full width below */}
      <div
        className={cn(
          "-mt-1 grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)_auto] content-start items-start gap-x-4 gap-y-1.5 rounded-md px-3 py-2",
          "lg:grid-cols-[minmax(0,15rem)_minmax(0,1fr)_9rem]",
          stage.status === "running" && "bg-brand-soft/60",
          stage.status === "waiting" && "bg-warn-soft/60",
          stage.status === "failed" && "bg-danger-soft",
        )}
      >
        <div className="min-w-0">
          <h4 className={cn("text-sm font-semibold", dim && "font-medium text-muted-foreground")}>
            {STAGE_TITLE[stage.id]}
          </h4>
          {model && <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{model}</p>}
        </div>

        <p className="text-right text-sm lg:col-start-3 lg:row-start-1">
          <span className="sr-only">{statusLabel}: </span>
          {stage.status !== "skipped" && (
            <>
              <span className={cn("font-semibold tabular-nums", dim && "text-muted-foreground")}>
                {number(stage.done)}/{number(stage.total)}
              </span>{" "}
              <span className="text-muted-foreground">{UNIT[stage.unit]}</span>
            </>
          )}
          {stage.seconds !== null && stage.seconds >= 1 && (
            <span className="block text-xs tabular-nums text-muted-foreground">{duration(stage.seconds)}</span>
          )}
        </p>

        <div className="col-span-2 min-w-0 lg:col-span-1 lg:col-start-2 lg:row-start-1 lg:pt-1.5">
          {stage.status === "skipped" ? (
            <p className="text-xs text-muted-foreground">Không có gì cần làm ở bước này.</p>
          ) : stage.status === "pending" && stage.total === 0 ? (
            <p className="text-xs text-muted-foreground">Chưa có gì đến bước này.</p>
          ) : stage.id === "graph" ? (
            <p className="-mt-1.5 text-sm">
              <span className="font-semibold tabular-nums">{number(stage.counts.relations ?? 0)}</span> quan hệ đã dựng
            </p>
          ) : (
            <Meter
              total={stage.total}
              done={stage.done}
              split={claims ? [] : split}
              label={STAGE_TITLE[stage.id]}
              busy={inFlight}
            />
          )}

          {((!claims && split.some((p) => p.value > 0)) || extra.length > 0 || relations.length > 0) && (
            <p className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
              {!claims && <Legend items={split} />}
              {relations.map(([rel, count]) => (
                <span key={rel}>
                  {RELATION_LABEL[rel] ?? rel} <span className="font-semibold tabular-nums text-foreground">{number(count)}</span>
                </span>
              ))}
              {extra.map((note) => (
                <span
                  key={note.text}
                  className={cn(note.tone === "danger" && "font-medium text-danger", note.tone === "warn" && "font-medium text-warn")}
                >
                  {note.text}
                </span>
              ))}
            </p>
          )}

          {claims && claimTotal > 0 && (
            <div className="mt-2 rounded-md border bg-surface p-3">
              <p className="mb-2 text-xs text-muted-foreground">
                Đã kiểm <span className="font-semibold tabular-nums text-foreground">{number(claimTotal)}</span> khẳng định
                của bước làm giàu. Quan hệ chỉ vào đồ thị khi được xác nhận.
              </p>
              <Meter total={claimTotal} done={claimTotal} split={split} label="Kết quả kiểm chứng từng khẳng định" />
              <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                <Legend items={split} />
              </p>
            </div>
          )}

          {working.length > 0 && (
            <div className="mt-2 text-xs">
              <p className="font-medium">
                {working.length === 1
                  ? `Đang xử lý lô ${inFlight} sản phẩm`
                  : `${working.length} lô chạy song song, ${inFlight} sản phẩm`}
              </p>
              <ul className="mt-0.5 space-y-0.5">
                {working.map((batch) => (
                  <li key={batch.id} className="flex gap-2">
                    <span className="shrink-0 tabular-nums text-muted-foreground">
                      {duration(Math.max(0, (Date.now() - Date.parse(batch.since)) / 1000))}
                    </span>
                    <span className="min-w-0 text-muted-foreground [overflow-wrap:anywhere]">{batch.names.join(", ")}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {children}
        </div>
      </div>
    </li>
  );
}

const LEVEL: Record<ImportEvent["level"], [string, string]> = {
  info: ["", ""],
  warn: ["text-warn", "Cần chú ý: "],
  error: ["text-danger", "Lỗi: "],
};

function EventLog({ events }: { events: ImportEvent[] }) {
  const list = useRef<HTMLOListElement>(null);
  const toEnd = () => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  };
  useEffect(toEnd, [events.length]);
  if (!events.length) return null;
  const last = events[events.length - 1];
  return (
    <details className="group border-t" onToggle={toEnd}>
      <summary className="flex min-h-11 cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand sm:px-5">
        <span className="font-medium text-brand">
          <span className="group-open:hidden">Mở nhật ký</span>
          <span className="hidden group-open:inline">Đóng nhật ký</span> ({events.length})
        </span>
        <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground group-open:hidden">
          <span className="tabular-nums">{clock(last.at)}</span> {last.text}
        </span>
      </summary>
      <ol ref={list} className="max-h-72 space-y-1 overflow-y-auto border-t px-4 py-3 text-xs sm:px-5" tabIndex={0} aria-label="Nhật ký chạy">
        {events.map((event, i) => (
          <li key={i} className="flex gap-3">
            <span className="shrink-0 tabular-nums text-muted-foreground">{clock(event.at)}</span>
            <span className={cn("min-w-0 [overflow-wrap:anywhere]", LEVEL[event.level][0])}>
              <span className="sr-only">{LEVEL[event.level][1]}</span>
              {event.text}
            </span>
          </li>
        ))}
      </ol>
    </details>
  );
}

/** One sentence that says where the import stands. */
function headline(data: ImportDetail): string {
  const stage = data.pipeline.stages.find((s) => s.id === data.pipeline.current);
  const count = stage ? `${number(stage.done)}/${number(stage.total)} ${UNIT[stage.unit]}` : "";
  if (data.status === "queued") return "Đang chờ tới lượt chạy";
  if (data.status === "running") {
    const running = data.pipeline.running;
    if (running.length > 1) {
      return `${running.length} bước đang chạy cùng lúc: ${running.map((id) => STAGE_TITLE[id]).join(", ")}`;
    }
    return stage?.status === "running" ? `Đang chạy: ${STAGE_TITLE[stage.id]}, ${count}` : "Đang chạy";
  }
  if (data.status === "failed") return stage ? `Dừng ở bước ${STAGE_TITLE[stage.id]}` : "Luồng dừng vì lỗi";
  const { counts } = data;
  const waits: string[] = [];
  if (counts.waiting_match) waits.push(`chọn sản phẩm cho ${counts.waiting_match} tên`);
  if (counts.ready) waits.push(`áp dụng ${counts.ready} sản phẩm mới vào tìm kiếm`);
  const failures: string[] = [];
  const failed = (id: StageId) => data.pipeline.stages.find((s) => s.id === id)?.counts.failed ?? 0;
  if (failed("enrich")) failures.push(`${failed("enrich")} sản phẩm làm giàu lỗi`);
  if (failed("verify")) failures.push(`${failed("verify")} sản phẩm chưa kiểm chứng được`);
  const waiting = waits.length ? `Đang chờ bạn ${waits.join(" và ")}` : "";
  if (failures.length) return `${failures.join(", ")}. ${waiting}`.trim();
  return waiting || "Đã chạy xong mọi bước";
}

/** The whole flow of an import: where it is, what each step handled and what is left. ``actions``
 * puts a control inside the step that needs it. */
export function PipelinePanel({
  data,
  actions,
}: {
  data: ImportDetail;
  actions: Partial<Record<StageId, ReactNode>>;
}) {
  const { stages, active, events, elapsed } = data.pipeline;
  const byId = new Map(stages.map((s) => [s.id, s]));
  const finished = stages.filter((s) => s.status === "done" || s.status === "skipped").length;
  // Imports saved before the job ran steps at once have no wall clock, only step times.
  const added = stages.reduce((sum, s) => sum + (s.seconds ?? 0), 0);
  const spent = elapsed ?? added;
  const overlap = elapsed !== null && added > elapsed * 1.15 && added - elapsed >= 3;
  const modelOf = (id: StageId) => {
    if (id === "enrich") return modelName(data.models.enrich);
    if (id !== "verify") return null;
    return data.models.verify ? modelName(data.models.verify) : "Cấu hình hiện tại không có mô hình kiểm chứng";
  };

  return (
    <section aria-labelledby="pipeline-title" className="mb-6 overflow-hidden rounded-lg border bg-surface">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b px-4 py-3 sm:px-5">
        <div className="min-w-0">
          <h2 id="pipeline-title" className="text-lg font-semibold">
            Luồng xử lý
          </h2>
          <p className="text-sm" aria-live="polite">
            {headline(data)}
          </p>
        </div>
        <p className="text-xs tabular-nums text-muted-foreground">
          {finished}/{stages.length} bước đã xong
          {spent >= 1 && `, thời gian chạy ${duration(spent)}`}
          {overlap && <span className="block sm:text-right">Cộng riêng từng bước là {duration(added)}: các bước chạy gối nhau</span>}
        </p>
      </div>
      <div className="flex flex-col gap-4 px-4 py-4 sm:px-5">
        {PHASES.map((phase) => (
          <div key={phase.title}>
            <h3 className="mb-2 text-sm font-semibold text-muted-foreground">{phase.title}</h3>
            <ol>
              {phase.stages.map((id) => {
                const stage = byId.get(id);
                return stage ? (
                  <StageRow key={id} stage={stage} model={modelOf(id)} batches={active.filter((b) => b.step === id)}>
                    {actions[id]}
                  </StageRow>
                ) : null;
              })}
            </ol>
          </div>
        ))}
      </div>
      <EventLog events={events} />
    </section>
  );
}

const SEGMENT: Record<StageStatus, string> = {
  done: "bg-brand",
  running: "bg-brand/50 animate-pulse motion-reduce:animate-none",
  waiting: "bg-warn",
  failed: "bg-danger",
  skipped: "bg-border",
  pending: "bg-muted",
};

/** The flow as ten small segments, for a row of the import list. */
export function StageStrip({ stages }: { stages: ImportDetail["stages"] }) {
  const finished = stages.filter((s) => s.status === "done" || s.status === "skipped").length;
  const running = stages.filter((s) => s.status === "running");
  const stopped = running[0] ?? stages.find((s) => s.status === "failed" || s.status === "waiting");
  const label =
    running.length > 1
      ? `${running.length} bước đang chạy cùng lúc`
      : stopped
        ? `${STAGE_STATUS[stopped.status][0]}: ${STAGE_TITLE[stopped.id]}`
        : finished === stages.length
          ? "Đã xong mọi bước"
          : `${finished}/${stages.length} bước đã xong`;
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
      <span aria-hidden="true" className="flex w-40 shrink-0 gap-0.5">
        {stages.map((s) => (
          <span key={s.id} title={`${STAGE_TITLE[s.id]}: ${STAGE_STATUS[s.status][0]}`} className={cn("h-1.5 flex-1 rounded-sm", SEGMENT[s.status])} />
        ))}
      </span>
      <span className="truncate text-xs text-muted-foreground">{label}</span>
    </span>
  );
}
