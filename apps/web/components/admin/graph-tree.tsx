"use client";

/** The graph overview drawn as a tree that opens to the right. A parent shares the row of its
 * first child, so opening a node never moves it: only what lies below shifts down. */

import {
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { NodeGlyph } from "@/components/graph/relation-graph";
import { REL_SHORT } from "@/lib/graph";
import type { ExploreKind, ExploreNode } from "@/lib/graph-explore";
import { thumbUrl } from "@/lib/admin";
import { cn } from "@/lib/utils";

export type TreeEntry = {
  key: string;
  node: ExploreNode;
  parent: string | null;
  open: boolean;
  /** Child keys loaded so far; null before the first load. */
  children: string[] | null;
  total: number;
  next: number | null;
  filter: string;
  loading: boolean;
  error: string | null;
};
export type Tree = Record<string, TreeEntry>;

const NODE_H = 32;
const ROW = 40;
const PAD = 24;
const SIZES = { wide: { node: 232, column: 288 }, narrow: { node: 184, column: 214 } };
export const ZOOM = { min: 0.5, max: 1.5, step: 0.1 };

type Item =
  | { type: "node"; key: string; x: number; y: number; level: number }
  /** A line under a node's children: load more, loading, nothing matches, or an error. */
  | { type: "more" | "loading" | "empty" | "error"; key: string; x: number; y: number; level: number };

type Link = { from: Item; to: Item; dashed: boolean };

function layout(tree: Tree, rootKey: string, column: number) {
  const items: Item[] = [];
  const links: Link[] = [];
  let row = 0;
  let deepest = 0;
  const place = (key: string, level: number): Item => {
    const entry = tree[key];
    const item: Item = { type: "node", key, x: PAD + level * column, y: PAD + row * ROW, level };
    items.push(item);
    deepest = Math.max(deepest, level);
    let below = 0;
    if (entry.open) {
      for (const child of entry.children ?? []) {
        const placed = place(child, level + 1);
        links.push({ from: item, to: placed, dashed: tree[child].node.reviewed === false });
        below += 1;
      }
      const tail = entry.error
        ? "error"
        : entry.loading
          ? "loading"
          : entry.next !== null
            ? "more"
            : entry.children?.length === 0
              ? "empty"
              : null;
      if (tail) {
        const line: Item = { type: tail, key, x: PAD + (level + 1) * column, y: PAD + row * ROW, level: level + 1 };
        items.push(line);
        links.push({ from: item, to: line, dashed: false });
        deepest = Math.max(deepest, level + 1);
        row += 1;
        below += 1;
      }
    }
    if (!below) row += 1;
    return item;
  };
  if (tree[rootKey]) place(rootKey, 0);
  return { items, links, rows: row, deepest };
}

const TRUNK = 22; // how far right of a parent its children's shared line goes down
const CORNER = 8;

/** The line to a child: along the trunk its siblings share, then across to it. ``stub`` is the
 * part no sibling shares, where a dashed line stays readable. */
function connector(from: Item, to: Item, nodeWidth: number): { trunk: string; stub: string } {
  const x1 = from.x + nodeWidth;
  const y1 = from.y + NODE_H / 2;
  const y2 = to.y + NODE_H / 2;
  const x = x1 + TRUNK;
  if (y2 === y1) return { trunk: `M${x1},${y1} H${x}`, stub: `M${x},${y1} H${to.x}` };
  return {
    trunk: `M${x1},${y1} H${x - CORNER} Q${x},${y1} ${x},${y1 + CORNER} V${y2 - CORNER}`,
    stub: `M${x},${y2 - CORNER} Q${x},${y2} ${x + CORNER},${y2} H${to.x}`,
  };
}

function Links({ links, path, nodeWidth }: { links: Link[]; path: Set<string>; nodeWidth: number }) {
  const onPath = (link: Link) => link.to.type === "node" && path.has(link.to.key);
  const draw = (link: Link) => {
    const { trunk, stub } = connector(link.from, link.to, nodeWidth);
    return (
      <g key={`${link.to.type}:${link.to.key}`}>
        <path d={trunk} />
        <path d={stub} strokeDasharray={link.dashed ? "4 3" : undefined} />
      </g>
    );
  };
  return (
    <>
      {/* one opacity for the group: the lines siblings share do not add up to a dark band */}
      <g fill="none" stroke="hsl(var(--muted-foreground))" strokeWidth={1.3} opacity={0.4}>
        {links.filter((link) => !onPath(link)).map(draw)}
      </g>
      <g fill="none" stroke="hsl(var(--brand))" strokeWidth={2.2}>
        {links.filter(onPath).map(draw)}
      </g>
    </>
  );
}

function Glyph({ kind }: { kind: ExploreKind }) {
  if (kind === "root") {
    return (
      <svg width={16} height={16} viewBox="0 0 16 16" aria-hidden="true" className="shrink-0">
        <circle cx={8} cy={8} r={6.5} fill="none" stroke="hsl(var(--brand))" strokeWidth={1.8} />
        <circle cx={8} cy={8} r={2.8} fill="hsl(var(--brand))" />
      </svg>
    );
  }
  if (kind === "group") {
    return (
      <svg width={16} height={16} viewBox="-8 -8 16 16" aria-hidden="true" className="shrink-0">
        <polygon points="0,-6.5 6.5,0 0,6.5 -6.5,0" fill="none" stroke="hsl(var(--node-category))" strokeWidth={2} strokeLinejoin="round" />
      </svg>
    );
  }
  return (
    <span className="shrink-0">
      <NodeGlyph type={kind} />
    </span>
  );
}

export const KIND_LABEL: Record<ExploreKind, string> = {
  root: "Toàn đồ thị",
  group: "Nhóm loại hàng",
  entity: "Sản phẩm",
  brand: "Hãng",
  category: "Loại hàng",
  purpose: "Công dụng",
  ingredient: "Thành phần",
  model: "Dòng xe / thiết bị",
  place: "Xuất xứ",
};

export function NodeMark({ node, size = 20 }: { node: ExploreNode; size?: number }) {
  const [broken, setBroken] = useState(false);
  if (node.thumb && !broken) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- served by the API, sizes vary
      <img
        src={thumbUrl(node.thumb)}
        alt=""
        width={size}
        height={size}
        loading="lazy"
        onError={() => setBroken(true)}
        className="shrink-0 rounded-full border bg-white object-cover"
        style={{ width: size, height: size }}
      />
    );
  }
  return <Glyph kind={node.kind} />;
}

const number = (value: number) => value.toLocaleString("vi-VN");

export function GraphTree({
  tree,
  rootKey,
  selected,
  zoom,
  onZoom,
  onActivate,
  onSelect,
  onOpen,
  onMore,
  onRetry,
}: {
  tree: Tree;
  rootKey: string;
  selected: string | null;
  zoom: number;
  onZoom: (zoom: number) => void;
  /** A click or Enter: select the node, and open or close it. */
  onActivate: (key: string) => void;
  onSelect: (key: string) => void;
  onOpen: (key: string, open: boolean) => void;
  onMore: (key: string) => void;
  onRetry: (key: string) => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  const [narrow, setNarrow] = useState(false);
  const [focused, setFocused] = useState<string | null>(null);
  const size = narrow ? SIZES.narrow : SIZES.wide;

  useEffect(() => {
    const query = window.matchMedia("(max-width: 639px)");
    const update = () => setNarrow(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  const { items, links, rows, deepest } = useMemo(() => layout(tree, rootKey, size.column), [tree, rootKey, size.column]);
  const width = PAD * 2 + deepest * size.column + size.node;
  const height = PAD * 2 + Math.max(rows, 1) * ROW;
  const order = useMemo(() => items.filter((i) => i.type === "node").map((i) => i.key), [items]);
  const current = focused && order.includes(focused) ? focused : selected && order.includes(selected) ? selected : rootKey;

  const path = useMemo(() => {
    const keys = new Set<string>();
    for (let key: string | null = selected; key && tree[key]; key = tree[key].parent) keys.add(key);
    return keys;
  }, [selected, tree]);

  // When a node's children arrive, bring their column into view without moving the node itself.
  const opened = useRef<string | null>(null);
  const loadedCount = selected ? (tree[selected]?.children?.length ?? 0) : 0;
  const isOpen = selected ? !!tree[selected]?.open : false;
  useEffect(() => {
    const box = scroller.current;
    const item = items.find((i) => i.type === "node" && i.key === selected);
    if (!box || !item || !isOpen || !loadedCount) return;
    const stamp = `${selected}:${loadedCount}`;
    if (opened.current === stamp) return;
    opened.current = stamp;
    const right = (item.x + size.column + size.node + PAD) * zoom;
    const childrenLeft = (item.x + size.column - PAD) * zoom;
    // Far enough to show the whole children column (on a narrow screen the node then keeps only
    // its right part, where it closes again), never past where that column starts.
    const target = Math.max(box.scrollLeft, Math.min(right - box.clientWidth, childrenLeft));
    if (target !== box.scrollLeft) {
      const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      box.scrollTo({ left: target, behavior: calm ? "auto" : "smooth" });
    }
  }, [items, selected, isOpen, loadedCount, zoom, size.column, size.node]);

  // Ctrl + wheel zooms the canvas, not the page (the listener must not be passive).
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  useEffect(() => {
    const box = scroller.current;
    if (!box) return;
    const wheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      const next = zoomRef.current + (event.deltaY > 0 ? -ZOOM.step : ZOOM.step);
      onZoom(Math.min(ZOOM.max, Math.max(ZOOM.min, next)));
    };
    box.addEventListener("wheel", wheel, { passive: false });
    return () => box.removeEventListener("wheel", wheel);
  }, [onZoom]);

  // Drag the background with the mouse to move; touch screens scroll by themselves.
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const startDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.pointerType !== "mouse" || event.button !== 0) return;
    if ((event.target as Element).closest("button")) return;
    const box = event.currentTarget;
    box.setPointerCapture(event.pointerId);
    drag.current = { x: event.clientX, y: event.clientY, left: box.scrollLeft, top: box.scrollTop };
  };
  const moveDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    const from = drag.current;
    if (!from) return;
    event.currentTarget.scrollLeft = from.left - (event.clientX - from.x);
    event.currentTarget.scrollTop = from.top - (event.clientY - from.y);
  };

  /** Keyboard movement: the node it lands on is also the one shown in the side panel. */
  const focus = (key: string) => {
    setFocused(key);
    onSelect(key);
    const button = buttons.current.get(key);
    button?.focus();
    button?.scrollIntoView({ block: "nearest", inline: "nearest" });
  };

  const onKey = (event: KeyboardEvent, key: string) => {
    const entry = tree[key];
    const at = order.indexOf(key);
    const expandable = entry.node.children > 0;
    const moves: Record<string, () => void> = {
      ArrowDown: () => order[at + 1] && focus(order[at + 1]),
      ArrowUp: () => order[at - 1] && focus(order[at - 1]),
      Home: () => focus(order[0]),
      End: () => focus(order[order.length - 1]),
      ArrowRight: () => {
        if (!expandable) return;
        if (!entry.open) onOpen(key, true);
        else if (entry.children?.[0]) focus(entry.children[0]);
      },
      ArrowLeft: () => {
        if (entry.open && expandable) onOpen(key, false);
        else if (entry.parent) focus(entry.parent);
      },
    };
    const move = moves[event.key];
    if (move) {
      event.preventDefault();
      move();
    }
  };

  return (
    <div
      ref={scroller}
      onPointerDown={startDrag}
      onPointerMove={moveDrag}
      onPointerUp={() => (drag.current = null)}
      onPointerCancel={() => (drag.current = null)}
      className="relative h-[min(68vh,44rem)] min-h-80 cursor-grab overflow-auto overscroll-contain rounded-lg border bg-surface active:cursor-grabbing"
    >
      <div style={{ width: width * zoom, height: height * zoom }}>
        <div className="relative origin-top-left" style={{ width, height, transform: `scale(${zoom})` }}>
          <svg width={width} height={height} className="pointer-events-none absolute inset-0" aria-hidden="true">
            <Links links={links} path={path} nodeWidth={size.node} />
          </svg>

          <div role="tree" aria-label="Đồ thị tổng quan">
            {items.map((item) => {
              const entry = tree[item.key];
              const style = { left: item.x, top: item.y, width: size.node, height: NODE_H };
              if (item.type !== "node") {
                const rest = entry.total - (entry.children?.length ?? 0);
                return (
                  <div key={`${item.type}:${item.key}`} role="none" className="graph-appear absolute flex items-center" style={style}>
                    {item.type === "loading" && (
                      <span role="status" className="flex h-full w-full items-center rounded-md border border-dashed px-3 text-xs text-muted-foreground">
                        <span className="h-2 w-3/5 animate-pulse rounded bg-muted motion-reduce:animate-none" />
                        <span className="sr-only">Đang tải nút con của {entry.node.label}</span>
                      </span>
                    )}
                    {item.type === "more" && (
                      <button
                        type="button"
                        onClick={() => onMore(item.key)}
                        className="h-full w-full rounded-md border border-dashed bg-surface px-3 text-left text-sm font-medium text-brand hover:bg-brand-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                      >
                        Xem thêm ({number(rest)} nút nữa)
                      </button>
                    )}
                    {item.type === "empty" && (
                      <span className="px-1 text-xs text-muted-foreground">
                        {entry.filter ? `Không có nút con nào khớp "${entry.filter}"` : "Không có nút con"}
                      </span>
                    )}
                    {item.type === "error" && (
                      <button
                        type="button"
                        onClick={() => onRetry(item.key)}
                        title={entry.error ?? undefined}
                        className="h-full w-full truncate rounded-md border border-danger/50 bg-danger-soft px-3 text-left text-sm font-medium text-danger focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-danger"
                      >
                        Tải lỗi, bấm để thử lại
                      </button>
                    )}
                  </div>
                );
              }
              const node = entry.node;
              const parent = entry.parent ? tree[entry.parent] : null;
              const relation = parent?.node.kind === "entity" && node.rel ? REL_SHORT[node.rel] : null;
              const siblings = parent?.children ?? [item.key];
              const isSelected = selected === item.key;
              const expandable = node.children > 0;
              return (
                <button
                  key={`node:${item.key}`}
                  ref={(element) => {
                    if (element) buttons.current.set(item.key, element);
                    else buttons.current.delete(item.key);
                  }}
                  type="button"
                  role="treeitem"
                  aria-level={item.level + 1}
                  aria-setsize={siblings.length}
                  aria-posinset={Math.max(0, siblings.indexOf(item.key)) + 1}
                  aria-expanded={expandable ? entry.open : undefined}
                  aria-selected={isSelected}
                  aria-label={`${KIND_LABEL[node.kind]}: ${node.label}${relation ? `, quan hệ ${relation}` : ""}${expandable ? `, ${node.children} nút con` : ""}`}
                  title={node.label}
                  tabIndex={current === item.key ? 0 : -1}
                  onClick={() => {
                    setFocused(item.key);
                    onActivate(item.key);
                  }}
                  onFocus={() => setFocused(item.key)} // a click focuses first: it must not select
                  onKeyDown={(event) => onKey(event, item.key)}
                  className={cn(
                    "graph-appear absolute flex items-center gap-1.5 rounded-md border bg-surface pl-2 pr-1.5 text-left text-sm",
                    "transition-colors hover:border-brand/60 hover:bg-brand-soft/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                    path.has(item.key) && "border-brand/70",
                    isSelected && "border-brand bg-brand-soft font-medium",
                  )}
                  style={style}
                >
                  <NodeMark node={node} />
                  <span className="min-w-0 flex-1 truncate">{node.label}</span>
                  {relation && <span className="shrink-0 text-[11px] text-muted-foreground">{relation}</span>}
                  {expandable && (
                    <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-muted px-1 text-xs tabular-nums text-muted-foreground">
                      {number(node.children)}
                      <svg viewBox="0 0 16 16" className={cn("size-3 transition-transform motion-reduce:transition-none", entry.open && "rotate-90")} fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M6 3.5 10.5 8 6 12.5" />
                      </svg>
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
