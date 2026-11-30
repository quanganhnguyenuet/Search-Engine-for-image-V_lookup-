"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { ErrorBox } from "@/components/admin/admin-shell";
import { ApplyBox, useApply } from "@/components/admin/apply-changes";
import { inputClass } from "@/components/admin/fields";
import { ImageViewer } from "@/components/admin/image-viewer";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  admin,
  type EntityDetail,
  type EntityImage,
  type FieldName,
  formatValue,
  REVIEW_REASON,
  type ReviewAction,
  type ReviewQueue,
  thumbUrl,
  type VocabItem,
} from "@/lib/admin";
import { cn } from "@/lib/utils";

const PREFETCH_THUMBS = 12;
/** Approving is ignored this long after a product appears: the second click of a double click
 * or key press would otherwise approve a product nobody has looked at. */
const SETTLE_MS = 600;
/** Knowledge shown next to the label; it is changed in the full editor. */
const OTHER_FIELDS: [FieldName, string][] = [
  ["brand", "Hãng"],
  ["treats", "Công dụng"],
  ["ingredients", "Thành phần"],
  ["fits", "Lắp cho"],
  ["origin", "Xuất xứ"],
  ["form_factor", "Dạng"],
  ["target_audience", "Đối tượng"],
  ["material", "Chất liệu"],
];

type Item = ReviewQueue["items"][number];

/** What is marked on a product and not saved yet; null keeps the saved label value. */
type Marks = { rejected: string[]; category: string | null; productType: string | null };
const NO_MARKS: Marks = { rejected: [], category: null, productType: null };

/** The last action, with what undoes it. */
type Done = {
  item: Item;
  position: number;
  marks: Marks;
  undo: ReviewAction;
  /** Label fields that had no value before: undone by dropping the pending edit. */
  discard: FieldName[];
  /** The label was approved, so the product left the queue. */
  left: boolean;
  text: string;
};

const ids = (images: EntityImage[]) => images.map((image) => image.asset_id);

/** What approving the product would do, from its saved state and the marks. */
function planOf(detail: EntityDetail, marks: Marks) {
  const visible = detail.images.filter((image) => !image.hidden);
  const marked = new Set(marks.rejected);
  const rejected = visible.filter((image) => marked.has(image.asset_id));
  const kept = visible.filter((image) => !marked.has(image.asset_id));
  const savedCategory = detail.draft.category?.id ?? null;
  const savedType = detail.draft.product_type ?? "";
  const category = marks.category ?? savedCategory ?? "";
  const productType = marks.productType ?? savedType;
  const changes: NonNullable<ReviewAction["label_changes"]> = {};
  if (category && category !== savedCategory) changes.category = category;
  if (productType.trim() && productType.trim() !== savedType.trim()) changes.product_type = productType.trim();
  const blocked = !category
    ? "Chọn loại hàng trước khi duyệt nhãn."
    : savedType && !productType.trim()
      ? "Nhập loại sản phẩm trước khi duyệt nhãn."
      : null;
  return {
    visible,
    hidden: detail.images.filter((image) => image.hidden),
    marked,
    rejected,
    kept,
    /** Kept and not approved before. */
    fresh: kept.filter((image) => !image.approved),
    savedCategory,
    savedType,
    category,
    productType,
    changes,
    needed: detail.review.needed,
    blocked,
  };
}
type Plan = ReturnType<typeof planOf>;

/** The words on the main button: exactly what pressing it does. */
function approveText(plan: Plan): string {
  const { kept, rejected, visible, fresh, needed } = plan;
  if (fresh.length === 0 && rejected.length === 0) {
    if (needed) return "Duyệt nhãn";
    return Object.keys(plan.changes).length ? "Lưu nhãn đã sửa" : "Đã duyệt xong sản phẩm này";
  }
  if (visible.length === 0) return "Duyệt nhãn";
  const label = needed ? " và nhãn" : "";
  if (rejected.length === 0) return `Duyệt tất cả ${kept.length} ảnh${label}`;
  if (kept.length === 0) return `Loại cả ${rejected.length} ảnh${needed ? ", duyệt nhãn" : ""}`;
  return `Duyệt ${kept.length} ảnh, loại ${rejected.length}${needed ? ", duyệt nhãn" : ""}`;
}

/** One product per screen: every picture counts as right unless marked, the AI label sits next
 * to them, and one button approves both. */
export function ReviewScreen() {
  const [queue, setQueue] = useState<Item[] | null>(null);
  const [queueError, setQueueError] = useState("");
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [details, setDetails] = useState<Record<string, EntityDetail>>({});
  const [detailError, setDetailError] = useState<{ id: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [marks, setMarks] = useState<Record<string, Marks>>({});
  const [categories, setCategories] = useState<VocabItem[]>([]);
  const [approvedHere, setApprovedHere] = useState(0);
  const [waiting, setWaiting] = useState(0);
  const [last, setLast] = useState<Done | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [zoom, setZoom] = useState<number | null>(null);
  // Bumped by every write, so a read that started before it cannot bring back old data.
  const writes = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);
  const shownAt = useRef(0);

  const position = queue ? queue.findIndex((item) => item.id === currentId) : -1;
  const item = queue && position >= 0 ? queue[position] : null;
  const detail = currentId ? details[currentId] : undefined;
  const current = (currentId && marks[currentId]) || NO_MARKS;
  const plan = detail ? planOf(detail, current) : null;
  const nextId = queue && position >= 0 && queue.length > 1 ? queue[(position + 1) % queue.length].id : null;

  const remember = (next: EntityDetail) => setDetails((all) => ({ ...all, [next.id]: next }));

  const loadQueue = async (preferred: string | null) => {
    const data = await admin.reviewQueue();
    setQueue(data.items);
    setWaiting(data.approved_waiting);
    setCurrentId(data.items.some((i) => i.id === preferred) ? preferred : (data.items[0]?.id ?? null));
  };

  const start = () => {
    setQueueError("");
    loadQueue(new URL(window.location.href).searchParams.get("id")).catch((e: Error) => setQueueError(e.message));
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on mount
  useEffect(start, []);

  useEffect(() => {
    admin.vocab("category", "", 200).then(
      (items) => setCategories([...items].sort((a, b) => a.id.localeCompare(b.id))),
      () => setCategories([]),
    );
  }, []);

  useEffect(() => {
    if (queue) window.history.replaceState(null, "", currentId ? `/admin/review?id=${encodeURIComponent(currentId)}` : "/admin/review");
    shownAt.current = performance.now();
    setZoom(null);
    setActionError("");
    if (moved.current) {
      // Focus goes to the new product's name, so a second Enter cannot approve it unseen.
      moved.current = false;
      heading.current?.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the address follows the product
  }, [currentId]);

  // A cached product shows at once and is read again behind it.
  useEffect(() => {
    if (!currentId) return;
    const stamp = writes.current;
    setDetailError(null);
    admin.entity(currentId).then(
      (next) => stamp === writes.current && remember(next),
      (e: Error) => setDetailError({ id: currentId, message: e.message }),
    );
  }, [currentId, attempt]);

  // The next product and its first pictures load while this one is being read.
  const loaded = !!detail;
  useEffect(() => {
    if (!nextId || !loaded) return;
    const stamp = writes.current;
    admin.entity(nextId).then(
      (next) => {
        if (stamp !== writes.current) return;
        remember(next);
        for (const image of next.images.filter((i) => !i.hidden).slice(0, PREFETCH_THUMBS)) {
          new window.Image().src = thumbUrl(image.asset_id);
        }
      },
      () => undefined, // read again when it is opened
    );
  }, [nextId, loaded]);

  const apply = useApply(async () => {
    writes.current += 1;
    setDetails({});
    setLast(null);
    await loadQueue(currentId);
    setAttempt((n) => n + 1);
  });

  const mark = (change: Partial<Marks>) => {
    if (!currentId) return;
    setMarks((all) => ({ ...all, [currentId]: { ...(all[currentId] ?? NO_MARKS), ...change } }));
  };
  const toggle = (assetId: string) =>
    mark({ rejected: current.rejected.includes(assetId) ? current.rejected.filter((a) => a !== assetId) : [...current.rejected, assetId] });

  const go = (step: number) => {
    if (!queue || queue.length < 2 || position < 0 || busy) return;
    moved.current = true;
    setCurrentId(queue[(position + step + queue.length) % queue.length].id);
  };

  const mainDisabled =
    !plan || busy || (plan.needed ? !!plan.blocked : plan.fresh.length + plan.rejected.length + Object.keys(plan.changes).length === 0);
  const imagesDisabled = !plan || busy || plan.fresh.length + plan.rejected.length === 0;

  const approve = async (withLabel: boolean) => {
    if (!queue || !item || !detail || !plan || (withLabel ? mainDisabled : imagesDisabled)) return;
    if (performance.now() - shownAt.current < SETTLE_MS) return;
    const label = withLabel && plan.needed;
    const changes = withLabel ? plan.changes : {};
    const previous: NonNullable<ReviewAction["label_changes"]> = {};
    const discard: FieldName[] = [];
    for (const key of Object.keys(changes) as (keyof typeof changes)[]) {
      const value = key === "category" ? plan.savedCategory : plan.savedType;
      if (value) previous[key] = value;
      else discard.push(key);
    }
    const action: ReviewAction = {
      approve: ids(plan.fresh),
      hide: ids(plan.rejected),
      label_changes: changes,
      ...(label ? { label_reviewed: true } : {}),
    };
    const parts = [
      plan.fresh.length && `duyệt ${plan.fresh.length} ảnh`,
      plan.rejected.length && `loại ${plan.rejected.length} ảnh`,
      label ? "duyệt nhãn" : Object.keys(changes).length > 0 && "sửa nhãn",
    ].filter(Boolean);
    const done: Done = {
      item,
      position,
      marks: current,
      undo: {
        unapprove: action.approve,
        show: action.hide,
        approve: ids(plan.rejected.filter((image) => image.approved)),
        label_changes: previous,
        ...(label ? { label_reviewed: detail.draft.reviewed } : {}),
      },
      discard,
      left: label,
      text: `“${item.name}”: ${parts.join(", ")}.${!label && plan.needed ? " Nhãn vẫn chờ duyệt." : ""}`,
    };
    setBusy(true);
    setActionError("");
    try {
      const next = await admin.review(item.id, action);
      writes.current += 1;
      remember(next);
      setLast(done);
      // Saved marks are gone; label edits stay when only the pictures were approved.
      setMarks((all) => ({ ...all, [item.id]: withLabel ? NO_MARKS : { ...done.marks, rejected: [] } }));
      moved.current = true;
      if (label) {
        const rest = queue.filter((i) => i.id !== item.id);
        setQueue(rest);
        setCurrentId(rest.length ? rest[position % rest.length].id : null);
        setApprovedHere((n) => n + 1);
        setWaiting((n) => n + 1);
      } else if (queue.length > 1) {
        setCurrentId(queue[(position + 1) % queue.length].id);
      } else {
        moved.current = false;
      }
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const undo = async () => {
    if (!queue || !last || busy || apply.state.kind === "running") return;
    setBusy(true);
    setActionError("");
    try {
      let next = await admin.review(last.item.id, last.undo);
      if (last.discard.length) next = await admin.discard(last.item.id, last.discard);
      writes.current += 1;
      remember(next);
      setMarks((all) => ({ ...all, [last.item.id]: last.marks }));
      if (last.left) {
        const back = queue.filter((i) => i.id !== last.item.id);
        back.splice(last.position, 0, last.item);
        setQueue(back);
        setApprovedHere((n) => Math.max(0, n - 1));
        setWaiting((n) => Math.max(0, n - 1));
      }
      // The undo button goes away; focus follows the product that came back.
      if (last.item.id !== currentId) moved.current = true;
      setCurrentId(last.item.id);
      setLast(null);
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const restore = async (assetId: string) => {
    if (!currentId || busy) return;
    setBusy(true);
    setActionError("");
    try {
      await admin.setHidden(assetId, false);
      const next = await admin.entity(currentId);
      writes.current += 1;
      remember(next);
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  // Shortcuts: A approve, S skip, Z undo, X mark the focused picture.
  const keys = useRef<(event: KeyboardEvent) => void>(() => undefined);
  keys.current = (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
    const target = event.target instanceof Element ? event.target : null;
    if (target?.closest("input, select, textarea, dialog, [contenteditable]")) return;
    const key = event.key.toLowerCase();
    if (key === "a") void approve(true);
    else if (key === "s") go(1);
    else if (key === "z") void undo();
    else if (key === "x") {
      const asset = target?.closest<HTMLElement>("[data-asset]")?.dataset.asset;
      if (!asset) return;
      toggle(asset);
    } else return;
    event.preventDefault();
  };
  useEffect(() => {
    const listener = (event: KeyboardEvent) => keys.current(event);
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);

  const applying = apply.state.kind !== "idle" && apply.state.kind !== "done" && apply.state.kind !== "error";
  const total = approvedHere + (queue?.length ?? 0);
  const lastSummary = last ? `${last.left ? "Đã duyệt" : "Đã lưu"} ${last.text}` : "";
  const undoNote = last && (
    <div className="flex items-center gap-2 rounded-md border border-brand/40 bg-brand-soft py-1.5 pl-3 pr-1.5 text-sm">
      <p title={lastSummary} className="line-clamp-2 min-w-0 flex-1 [overflow-wrap:anywhere] lg:line-clamp-3">
        <span className="font-semibold text-brand">{last.left ? "Đã duyệt" : "Đã lưu"}</span> {last.text}
      </p>
      <Button variant="outline" className="h-11 shrink-0 px-3" disabled={busy || apply.state.kind === "running"} onClick={() => void undo()}>
        Hoàn tác
        <Key>Z</Key>
      </Button>
    </div>
  );

  return (
    <>
      {/* One compact bar instead of a tall page title, so the pictures and approve button show without scrolling. */}
      <div className="mb-3 overflow-hidden rounded-lg border bg-surface text-sm">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3.5 py-2">
          <h1 className="text-base font-bold tracking-tight sm:text-lg">Duyệt sản phẩm</h1>
          {queue && (
            <p aria-live="polite" className="text-sm">
              <strong className="tabular-nums">{queue.length}</strong> sản phẩm chờ duyệt
              {approvedHere > 0 && (
                <span className="text-muted-foreground">
                  {" "}
                  · bạn vừa duyệt <span className="tabular-nums">{approvedHere}</span>
                </span>
              )}
            </p>
          )}
          <div className="flex w-full flex-wrap items-center gap-2 sm:ml-auto sm:w-auto sm:gap-2.5">
            {waiting > 0 && (
              <>
                <span className="basis-full text-xs text-warn sm:basis-auto sm:text-sm">{waiting} sản phẩm đã duyệt, chờ áp dụng</span>
                <Button variant="outline" className="h-10 px-3 sm:h-9" disabled={applying || busy} onClick={apply.open}>
                  Áp dụng vào tìm kiếm
                </Button>
              </>
            )}
            <Link href="/admin/entities?filter=needs_review" className={cn(buttonVariants({ variant: "outline" }), "h-10 px-3 sm:h-9")}>
              Về danh sách
            </Link>
          </div>
        </div>
        <div className="px-3.5 pb-2.5 empty:hidden">
          <ApplyBox apply={apply} />
        </div>
        {/* Always there, flush at the bottom edge, so the page does not jump after the first approval. */}
        <div role="progressbar" aria-label="Tiến độ lần duyệt này" aria-valuemin={0} aria-valuemax={total} aria-valuenow={approvedHere} className="h-1 w-full overflow-hidden bg-muted">
          <div
            className="h-full origin-left bg-brand transition-transform duration-200 motion-reduce:transition-none"
            style={{ transform: `scaleX(${total ? approvedHere / total : 0})` }}
          />
        </div>
      </div>
      <p className="sr-only" aria-live="polite">
        {lastSummary}
      </p>

      {queueError && <ErrorBox message={queueError} onRetry={start} />}
      {!queue && !queueError && (
        <div role="status" aria-label="Đang tải hàng đợi duyệt" className="h-96 animate-pulse rounded-lg bg-muted" />
      )}

      {queue && (
        <>
          {!item && undoNote && <div className="mb-4">{undoNote}</div>}
          {!item && actionError && (
            <p role="alert" className="mb-4 text-sm text-danger">
              {actionError}
            </p>
          )}

          {!item && (
            <div className="rounded-lg border border-dashed p-6 text-sm">
              <p className="text-base font-semibold">Không còn sản phẩm nào chờ duyệt.</p>
              <p className="mt-1 text-muted-foreground">
                {waiting > 0
                  ? "Bấm “Áp dụng vào tìm kiếm” ở trên để phần đã duyệt tới người dùng."
                  : "Sản phẩm mới nhập từ CSV sẽ xuất hiện ở đây."}
              </p>
              <Link href="/admin/entities" className={cn(buttonVariants({ variant: "outline" }), "mt-4")}>
                Xem tất cả sản phẩm
              </Link>
            </div>
          )}

          {item && (
            <>
              <div className="mb-3 flex flex-wrap items-end gap-x-4 gap-y-2">
                <div className="min-w-0 flex-1 basis-72">
                  <p className="text-xs tabular-nums text-muted-foreground sm:text-sm">
                    Sản phẩm {position + 1} / {queue.length}
                  </p>
                  <h2 ref={heading} tabIndex={-1} className="text-xl font-bold tracking-tight outline-none [overflow-wrap:anywhere] sm:text-2xl">
                    {item.name}
                  </h2>
                </div>
                <div className="flex gap-2">
                  <Button variant="outline" className="h-10 sm:h-9" disabled={queue.length < 2 || busy} onClick={() => go(-1)}>
                    Trước
                  </Button>
                  <Button variant="outline" className="h-10 sm:h-9" disabled={queue.length < 2 || busy} onClick={() => go(1)}>
                    Bỏ qua
                    <Key>S</Key>
                  </Button>
                </div>
              </div>

              {!detail &&
                (detailError?.id === item.id ? (
                  <ErrorBox message={detailError.message} onRetry={() => setAttempt((n) => n + 1)} />
                ) : (
                  <div role="status" aria-label="Đang tải sản phẩm" className="grid grid-cols-2 gap-3 sm:grid-cols-4 2xl:grid-cols-5">
                    {Array.from({ length: 8 }, (_, i) => (
                      <div key={i} className="aspect-square animate-pulse rounded-lg bg-muted" />
                    ))}
                  </div>
                ))}

              {detail && plan && (
                // The bottom padding keeps the last pictures above the phone's action bar.
                <div className="grid gap-5 pb-52 lg:grid-cols-[minmax(0,1fr)_23.5rem] lg:pb-0">
                  <div className="min-w-0">
                    <Pictures plan={plan} busy={busy} entityId={detail.id} onToggle={toggle} onZoom={setZoom} onKeepAll={() => mark({ rejected: [] })} onRestore={restore} />
                    <LabelDetails detail={detail} className="mt-4 flex lg:hidden" />
                  </div>
                  <aside className="order-first lg:order-none">
                    <div className="flex flex-col gap-3 lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)] lg:overflow-y-auto">
                      {/* Context first ("why review"), then label fields, then primary action buttons. */}
                      <div className="flex flex-col gap-3 lg:rounded-lg lg:border lg:bg-surface lg:p-4">
                        <ReviewReasons detail={detail} />
                        <LabelFields detail={detail} plan={plan} categories={categories} onMark={mark} />
                        {/* On a phone the buttons are a bar at the bottom of the screen. */}
                        <div className="fixed inset-x-0 bottom-0 z-20 flex flex-col gap-2 border-t bg-surface px-4 py-3 lg:static lg:z-auto lg:mt-1 lg:border-t lg:px-0 lg:pb-0 lg:pt-3">
                          <Button variant="brand" className="h-auto min-h-12 whitespace-normal py-2 text-base" disabled={mainDisabled} onClick={() => void approve(true)}>
                            {busy ? "Đang lưu…" : approveText(plan)}
                            <Key>A</Key>
                          </Button>
                          {plan.needed && plan.visible.length > 0 && (
                            <Button variant="outline" className="h-11 sm:h-10" disabled={imagesDisabled} onClick={() => void approve(false)}>
                              {plan.rejected.length ? "Chỉ lưu phần ảnh, để nhãn lại" : "Chỉ duyệt ảnh, để nhãn lại"}
                            </Button>
                          )}
                          {plan.needed && plan.blocked && <p className="text-sm text-warn">{plan.blocked}</p>}
                          {plan.rejected.length > 0 && plan.kept.length === 0 && (
                            <p className="text-sm text-warn">Sản phẩm sẽ không còn ảnh nào trong tìm kiếm.</p>
                          )}
                          {actionError && (
                            <p role="alert" className="text-sm text-danger">
                              {actionError}
                            </p>
                          )}
                          {undoNote}
                        </div>
                      </div>
                      <LabelDetails detail={detail} className="hidden lg:flex" />
                    </div>
                  </aside>
                </div>
              )}
            </>
          )}
        </>
      )}

      <ImageViewer
        images={plan?.visible ?? []}
        index={zoom}
        title={item?.name ?? ""}
        onIndex={setZoom}
        onClose={() => setZoom(null)}
        onKey={(event, image) => {
          if (event.key.toLowerCase() === "x" && !event.repeat) toggle(image.asset_id);
        }}
        actions={(image) => {
          const rejected = !!plan?.marked.has(image.asset_id);
          return (
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="outline" className={cn("h-11", rejected && "border-danger bg-danger-soft text-danger")} onClick={() => toggle(image.asset_id)}>
                {rejected ? "Giữ lại ảnh này" : "Loại ảnh này"}
                <Key>X</Key>
              </Button>
              <p aria-live="polite" className={rejected ? "font-medium text-danger" : "text-muted-foreground"}>
                {rejected ? "Sẽ bị loại khi bạn duyệt." : "Đang được coi là đúng."}
              </p>
            </div>
          );
        }}
      />
    </>
  );
}

function Key({ children }: { children: string }) {
  return (
    <kbd aria-hidden="true" className="ml-2 hidden rounded border border-current px-1.5 font-sans text-xs font-medium leading-5 opacity-70 sm:inline-block">
      {children}
    </kbd>
  );
}

function Pictures({
  plan,
  busy,
  entityId,
  onToggle,
  onZoom,
  onKeepAll,
  onRestore,
}: {
  plan: Plan;
  busy: boolean;
  entityId: string;
  onToggle: (assetId: string) => void;
  onZoom: (index: number) => void;
  onKeepAll: () => void;
  onRestore: (assetId: string) => void;
}) {
  return (
    <section aria-labelledby="pictures-title" className="min-w-0">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 id="pictures-title" className="text-base font-semibold sm:text-lg">
          Ảnh của sản phẩm
        </h3>
        <p aria-live="polite" className="text-sm tabular-nums">
          {plan.kept.length} giữ
          {plan.rejected.length > 0 && <span className="font-medium text-danger"> · {plan.rejected.length} sẽ loại</span>}
        </p>
        {plan.rejected.length > 0 && (
          <button type="button" onClick={onKeepAll} className="min-h-8 rounded px-1 text-sm font-medium text-brand underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand">
            Bỏ đánh dấu
          </button>
        )}
        {plan.visible.length > 0 && (
          <p className="text-xs text-muted-foreground sm:ml-auto">
            Bấm ảnh để phóng to · Chọn “Loại” nếu sai sản phẩm
          </p>
        )}
      </div>
      {plan.visible.length === 0 ? (
        <p className="mt-3 rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
          Sản phẩm không có ảnh nào đang hiện. Bạn vẫn duyệt được nhãn, hoặc{" "}
          <Link href={`/admin/entities/${entityId}`} className="text-brand underline underline-offset-4">
            tải ảnh lên ở trang sản phẩm
          </Link>
          .
        </p>
      ) : (
        <ul className="mt-2.5 grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-5">
          {plan.visible.map((image, index) => {
            const rejected = plan.marked.has(image.asset_id);
            return (
              <li
                key={image.asset_id}
                data-asset={image.asset_id}
                className={cn(
                  "flex flex-col overflow-hidden rounded-lg border bg-surface transition-colors",
                  rejected && "border-danger ring-1 ring-danger",
                )}
              >
                <button
                  type="button"
                  onClick={() => onZoom(index)}
                  aria-label={`Xem lớn ảnh ${index + 1}${rejected ? ", sẽ loại" : image.approved ? ", đã duyệt" : ""}`}
                  className="relative block aspect-square cursor-zoom-in bg-neutral-100/95 dark:bg-neutral-200/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand"
                >
                  {/* eslint-disable-next-line @next/next/no-img-element -- served by the API, sizes vary */}
                  {/* Out of flow: in a button, a tall picture would stretch the square. */}
                  <img
                    src={thumbUrl(image.asset_id)}
                    alt=""
                    width={320}
                    height={320}
                    loading={index < 8 ? "eager" : "lazy"}
                    className={cn("absolute inset-0 size-full object-contain p-2", rejected && "opacity-35 grayscale")}
                  />
                  <span className="absolute left-1.5 top-1.5 rounded bg-slate-900/75 px-1.5 text-xs font-medium tabular-nums text-white">{index + 1}</span>
                  {(rejected || image.approved) && (
                    <span className={cn("absolute right-1.5 top-1.5 rounded px-1.5 text-xs font-semibold text-white", rejected ? "bg-red-700" : "bg-emerald-800")}>
                      {rejected ? "Sẽ loại" : "Đã duyệt"}
                    </span>
                  )}
                </button>
                <button
                  type="button"
                  onClick={() => onToggle(image.asset_id)}
                  aria-label={rejected ? `Giữ lại ảnh ${index + 1}` : `Loại ảnh ${index + 1}`}
                  className={cn(
                    "flex min-h-11 items-center justify-center gap-1.5 border-t text-sm font-medium transition-colors sm:min-h-9 sm:text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand",
                    rejected ? "bg-danger-soft text-danger" : "text-muted-foreground hover:bg-danger-soft hover:text-danger",
                  )}
                >
                  <svg viewBox="0 0 16 16" className="size-3.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d={rejected ? "M3.5 6.5h6a3 3 0 0 1 0 6H7M3.5 6.5 6 4M3.5 6.5 6 9" : "M4.5 4.5l7 7M11.5 4.5l-7 7"} />
                  </svg>
                  {rejected ? "Giữ lại" : "Loại"}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {plan.hidden.length > 0 && (
        <details className="mt-4 rounded-lg border bg-surface p-3 text-sm">
          <summary className="min-h-9 cursor-pointer content-center font-medium">Ảnh đang ẩn khỏi tìm kiếm ({plan.hidden.length})</summary>
          <ul className="mt-3 grid grid-cols-3 gap-3 sm:grid-cols-4 xl:grid-cols-6">
            {plan.hidden.map((image) => (
              <li key={image.asset_id} className="flex flex-col overflow-hidden rounded-lg border border-dashed">
                <span className="relative block aspect-square bg-white">
                  {/* eslint-disable-next-line @next/next/no-img-element -- served by the API, sizes vary */}
                  <img src={thumbUrl(image.asset_id)} alt={image.hidden_reason ? `Ảnh bị ẩn: ${image.hidden_reason}` : "Ảnh bị ẩn"} width={160} height={160} loading="lazy" className="absolute inset-0 size-full object-contain p-1 opacity-50 grayscale" />
                </span>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onRestore(image.asset_id)}
                  className="min-h-11 border-t font-medium text-brand hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand disabled:opacity-50"
                >
                  Hiện lại
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function LabelFields({
  detail,
  plan,
  categories,
  onMark,
}: {
  detail: EntityDetail;
  plan: Plan;
  categories: VocabItem[];
  onMark: (change: Partial<Marks>) => void;
}) {
  const listed = categories.some((c) => c.id === plan.category);
  return (
    <section aria-labelledby="label-title" className="flex flex-col gap-3 rounded-lg border bg-surface p-4 lg:border-0 lg:p-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="label-title" className="text-lg font-semibold">
          {plan.needed ? "Nhãn AI gán" : "Nhãn"}
        </h3>
        {!plan.needed && (
          <span className="rounded bg-brand-soft px-2 py-0.5 text-xs font-semibold text-brand">
            {detail.review.waiting_release ? "Đã duyệt, chờ áp dụng" : "Đã duyệt"}
          </span>
        )}
      </div>
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        Loại hàng
        <select value={plan.category} onChange={(event) => onMark({ category: event.target.value || null })} className={cn(inputClass, "font-normal")}>
          {!plan.category && <option value="">Chọn loại hàng…</option>}
          {plan.category && !listed && <option value={plan.category}>{detail.draft.category?.name ?? plan.category}</option>}
          {categories.map((c) => (
            <option key={c.id} value={c.id}>
              {/* The leaf name alone is unique; the API appends the id of its group. */}
              {c.label.replace(/ · [a-z_]+$/, "")}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1.5 text-sm font-medium">
        Loại sản phẩm
        <input value={plan.productType} maxLength={80} onChange={(event) => onMark({ productType: event.target.value })} className={cn(inputClass, "font-normal")} />
      </label>
    </section>
  );
}

/** Why the label waits for human review — shown above the label fields so reviewers see it before approving. */
function ReviewReasons({ detail }: { detail: EntityDetail }) {
  if (!detail.review.needed || detail.review.reasons.length === 0) return null;
  return (
    <div className="rounded-md bg-warn-soft p-2.5 text-sm">
      <p className="font-medium text-warn">Vì sao cần bạn xem</p>
      <ul className="mt-0.5 list-disc pl-4">
        {detail.review.reasons.map((reason) => (
          <li key={reason}>{REVIEW_REASON[reason]?.long ?? reason}</li>
        ))}
      </ul>
    </div>
  );
}

/** Additional knowledge and review note: beside the pictures on a wide screen, under them on a phone. */
function LabelDetails({ detail, className }: { detail: EntityDetail; className: string }) {
  const known = OTHER_FIELDS.filter(([field]) => {
    const value = detail.draft[field];
    return Array.isArray(value) ? value.length > 0 : !!value;
  });
  return (
    <section aria-label="Thông tin thêm về sản phẩm" className={cn("flex-col gap-3 rounded-lg border bg-surface p-4 text-sm", className)}>
      {known.length > 0 && (
        <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-1">
          {known.map(([field, text]) => (
            <div key={field} className="contents">
              <dt className="text-muted-foreground">{text}</dt>
              <dd className="[overflow-wrap:anywhere]">{formatValue(detail.draft[field])}</dd>
            </div>
          ))}
        </dl>
      )}
      <Link
        href={`/admin/entities/${detail.id}`}
        className="self-start rounded text-sm font-medium text-brand underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
      >
        Sửa chi tiết ở trang sản phẩm
      </Link>
      <p className="border-t pt-3 text-xs leading-relaxed text-muted-foreground">
        Ảnh bị loại được ẩn ngay. Nhãn đã duyệt tới người tìm kiếm ở lần “Áp dụng” sau — bạn có thể duyệt nhiều sản phẩm rồi áp dụng một lần.
      </p>
    </section>
  );
}
