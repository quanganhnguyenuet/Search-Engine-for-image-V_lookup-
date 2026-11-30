"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { ErrorBox, PageTitle, PendingBadge } from "@/components/admin/admin-shell";
import { Button, buttonVariants } from "@/components/ui/button";
import { admin, ENTITY_FILTERS, type EntityFilter, type EntityRow, FIELD_LABEL, type FieldName, REVIEW_REASON, thumbUrl } from "@/lib/admin";
import { cn } from "@/lib/utils";

const PAGE = 30;
const DEBOUNCE_MS = 250;

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "done"; total: number; items: EntityRow[] };

function readUrl(): { q: string; filter: EntityFilter; page: number } {
  const params = new URL(window.location.href).searchParams;
  const filter = params.get("filter") as EntityFilter | null;
  return {
    q: params.get("q") ?? "",
    filter: filter && ENTITY_FILTERS.some(([id]) => id === filter) ? filter : "all",
    page: Math.max(0, Number(params.get("page") ?? 0) || 0),
  };
}

function pendingText(row: EntityRow): string {
  if (row.pending.includes("reviewed") && !row.needs_review) return "Đã duyệt, chờ áp dụng";
  return row.pending.map((f) => FIELD_LABEL[f as FieldName] ?? f).join(", ");
}

/** What "needs review" means and the way in. ``startId`` begins at a searched or later page. */
function ReviewIntro({ total, startId }: { total: number; startId: string | null }) {
  return (
    <section aria-labelledby="review-intro-title" className="mb-4 flex flex-wrap items-center gap-4 rounded-lg border border-brand/30 bg-brand-soft p-4 text-sm">
      <div className="min-w-0 flex-1 basis-80">
        <h2 id="review-intro-title" className="text-base font-semibold">
          Cần duyệt là gì?
        </h2>
        <p className="mt-1 max-w-[70ch]">
          Loại hàng và loại sản phẩm của các sản phẩm này do AI gán, chưa ai xem. Duyệt từng sản phẩm: bấm “Loại” ở ảnh sai, xem lại
          nhãn, rồi bấm “Duyệt tất cả”. Sản phẩm rời danh sách ngay. Duyệt xong cả đợt thì áp dụng vào tìm kiếm một lần.
        </p>
      </div>
      <Link
        href={startId ? `/admin/review?id=${encodeURIComponent(startId)}` : "/admin/review"}
        className={cn(buttonVariants({ variant: "brand", size: "lg" }), "w-full px-5 text-base sm:w-auto")}
      >
        {startId ? "Duyệt từ đầu trang này" : `Bắt đầu duyệt ${total.toLocaleString("vi-VN")} sản phẩm`}
      </Link>
    </section>
  );
}

/** A product waiting for review: its pictures and why it waits, one click from reviewing. */
function ReviewRow({ row }: { row: EntityRow }) {
  // An API from before the review screen sends only the thumbnail.
  const previews = row.previews ?? (row.thumb ? [row.thumb] : []);
  const visible = row.visible_images ?? row.images;
  return (
    <li>
      <Link
        href={`/admin/review?id=${encodeURIComponent(row.id)}`}
        className="flex flex-col gap-2 p-3 transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand lg:flex-row lg:items-center lg:gap-4"
      >
        <span className="flex min-w-0 flex-1 flex-col gap-1">
          <span className="font-medium [overflow-wrap:anywhere]">{row.name}</span>
          <span className="text-xs text-muted-foreground">
            {[row.category || "chưa có loại hàng", row.product_type, row.brand || "chưa có hãng"].filter(Boolean).join(" · ")}
          </span>
          <span className="flex flex-wrap items-center gap-1.5 text-xs">
            {(row.review_reasons ?? []).map((reason) => (
              <span key={reason} className="rounded bg-warn-soft px-1.5 py-0.5 font-medium text-warn">
                {REVIEW_REASON[reason]?.short ?? reason}
              </span>
            ))}
            <span className="tabular-nums text-muted-foreground">
              {visible === 0 ? "không có ảnh" : `${visible} ảnh`}
              {(row.approved_images ?? 0) > 0 && ` · ${row.approved_images} đã duyệt`}
              {row.hidden_images > 0 && ` · ${row.hidden_images} ẩn`}
            </span>
          </span>
        </span>
        {previews.length > 0 && (
          <span className="flex shrink-0 items-center gap-1.5" aria-hidden="true">
            {previews.map((assetId, index) => (
              <span key={assetId} className={cn("size-12 overflow-hidden rounded border bg-white sm:size-14", index >= 4 && "hidden sm:block")}>
                {/* eslint-disable-next-line @next/next/no-img-element -- served by the API, sizes vary */}
                <img src={thumbUrl(assetId)} alt="" width={56} height={56} loading="lazy" className="size-full object-contain" />
              </span>
            ))}
            {visible > previews.length && <span className="text-xs tabular-nums text-muted-foreground max-sm:hidden">+{visible - previews.length}</span>}
            {visible > Math.min(4, previews.length) && <span className="text-xs tabular-nums text-muted-foreground sm:hidden">+{visible - Math.min(4, previews.length)}</span>}
          </span>
        )}
        <span className="shrink-0 text-sm font-semibold text-brand">Duyệt →</span>
      </Link>
    </li>
  );
}

export function EntityList() {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<EntityFilter>("all");
  const [page, setPage] = useState(0);
  const [ready, setReady] = useState(false);
  const [state, setState] = useState<State>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);
  const latest = useRef(0);

  useEffect(() => {
    const initial = readUrl();
    setQ(initial.q);
    setQuery(initial.q);
    setFilter(initial.filter);
    setPage(initial.page);
    setReady(true);
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      if (q !== query) {
        setQuery(q);
        setPage(0);
      }
    }, DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [q, query]);

  useEffect(() => {
    if (!ready) return;
    const url = new URL(window.location.href);
    for (const [key, value] of [
      ["q", query],
      ["filter", filter === "all" ? "" : filter],
      ["page", page ? String(page) : ""],
    ] as const) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    window.history.replaceState(null, "", url);
    const id = ++latest.current;
    setState({ kind: "loading" });
    admin.entities(query, filter, page * PAGE, PAGE).then(
      (data) => id === latest.current && setState({ kind: "done", ...data }),
      (error: Error) => id === latest.current && setState({ kind: "error", message: error.message }),
    );
  }, [ready, query, filter, page, attempt]);

  const total = state.kind === "done" ? state.total : 0;
  const pages = Math.max(1, Math.ceil(total / PAGE));

  return (
    <>
      <PageTitle
        title="Sản phẩm"
        description="Mỗi dòng là một sản phẩm trong đồ thị (các bản ghi trùng đã được gộp). Mở một sản phẩm để xem quan hệ, sửa tri thức và quản lý ảnh."
      />
      <div className="mb-4 flex flex-col gap-3">
        <label className="flex flex-col gap-1 text-sm font-medium">
          Tìm theo tên, bí danh, hãng hoặc mã sản phẩm
          <input
            type="search"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            placeholder="ví dụ: Panadol, Shimano, nước mắm"
            className="h-11 w-full max-w-xl rounded-md border bg-surface px-3 text-base font-normal outline-none focus-visible:ring-2 focus-visible:ring-brand"
          />
        </label>
        <div role="group" aria-label="Lọc" className="flex flex-wrap gap-2">
          {ENTITY_FILTERS.map(([id, label]) => (
            <button
              key={id}
              type="button"
              aria-pressed={filter === id}
              onClick={() => {
                setFilter(id);
                setPage(0);
              }}
              className={cn(
                "min-h-9 rounded-full border px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                filter === id ? "border-brand bg-brand-soft font-medium text-brand" : "bg-surface hover:bg-muted",
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {filter === "needs_review" && state.kind === "done" && state.items.length > 0 && (
        <ReviewIntro total={total} startId={query || page ? state.items[0].id : null} />
      )}

      <p aria-live="polite" className="mb-2 text-sm text-muted-foreground">
        {state.kind === "done" && `${total.toLocaleString("vi-VN")} sản phẩm`}
        {state.kind === "loading" && "Đang tải…"}
      </p>
      {state.kind === "error" && <ErrorBox message={state.message} onRetry={() => setAttempt((n) => n + 1)} />}
      {state.kind === "loading" && (
        <ul className="divide-y rounded-lg border bg-surface">
          {Array.from({ length: 8 }, (_, i) => (
            <li key={i} className="flex items-center gap-3 p-3">
              <div className="size-12 animate-pulse rounded bg-muted" />
              <div className="h-4 w-1/2 animate-pulse rounded bg-muted" />
            </li>
          ))}
        </ul>
      )}
      {state.kind === "done" && state.items.length === 0 && (
        <p className="rounded-lg border border-dashed p-6 text-sm text-muted-foreground">
          {filter === "needs_review" && !query
            ? "Không còn sản phẩm nào chờ duyệt. Sản phẩm vừa duyệt nằm ở bộ lọc “Chờ áp dụng” cho tới khi bạn áp dụng."
            : "Không có sản phẩm nào khớp. Thử bỏ bộ lọc hoặc gõ ít chữ hơn."}
        </p>
      )}
      {state.kind === "done" && state.items.length > 0 && filter === "needs_review" && (
        <ul className="divide-y rounded-lg border bg-surface">
          {state.items.map((row) => (
            <ReviewRow key={row.id} row={row} />
          ))}
        </ul>
      )}
      {state.kind === "done" && state.items.length > 0 && filter !== "needs_review" && (
        <ul className="divide-y rounded-lg border bg-surface">
          {state.items.map((row) => (
            <li key={row.id}>
              <Link
                href={`/admin/entities/${row.id}`}
                className="flex items-center gap-3 p-3 transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand"
              >
                <span className="flex size-12 shrink-0 items-center justify-center overflow-hidden rounded border bg-white">
                  {row.thumb ? (
                    // eslint-disable-next-line @next/next/no-img-element -- served by the API, sizes vary
                    <img src={thumbUrl(row.thumb)} alt="" width={48} height={48} loading="lazy" className="size-full object-contain" />
                  ) : (
                    <span className="text-[10px] text-slate-500">không ảnh</span>
                  )}
                </span>
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="truncate font-medium">{row.name}</span>
                  <span className="truncate text-xs text-muted-foreground">
                    {[row.brand || "chưa có hãng", row.category || "chưa có loại hàng"].join(" · ")}
                  </span>
                </span>
                <span className="hidden flex-wrap items-center justify-end gap-1.5 text-xs sm:flex">
                  {row.needs_review && (
                    <span className="rounded border border-warn/50 px-1.5 py-0.5 text-warn">Cần duyệt</span>
                  )}
                  {row.pending.length > 0 && <PendingBadge>{pendingText(row)}</PendingBadge>}
                  <span className="tabular-nums text-muted-foreground">
                    {row.images} ảnh
                    {row.hidden_images > 0 && ` · ${row.hidden_images} ẩn`}
                    {row.uploaded_images > 0 && ` · ${row.uploaded_images} tải lên`}
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {state.kind === "done" && pages > 1 && (
        <nav aria-label="Trang" className="mt-4 flex items-center gap-3 text-sm">
          <Button variant="outline" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>
            Trang trước
          </Button>
          <span className="tabular-nums text-muted-foreground">
            {page + 1} / {pages}
          </span>
          <Button variant="outline" disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>
            Trang sau
          </Button>
        </nav>
      )}
    </>
  );
}
