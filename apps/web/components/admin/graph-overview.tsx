"use client";

import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import { ErrorBox, PageTitle } from "@/components/admin/admin-shell";
import { GraphTree, KIND_LABEL, NodeMark, type Tree, type TreeEntry, ZOOM } from "@/components/admin/graph-tree";
import { NodeGlyph, RelationGraph } from "@/components/graph/relation-graph";
import { Button, buttonVariants } from "@/components/ui/button";
import { thumbUrl } from "@/lib/admin";
import { NODE_LABEL, type NodeType, REL_SHORT, REL_TEXT, useSubgraph } from "@/lib/graph";
import { explore, type ExploreNode, type ExploreView, type GraphOverviewSize, PAGE_SIZE } from "@/lib/graph-explore";
import { cn } from "@/lib/utils";

const VIEWS: { id: ExploreView; label: string; kind: NodeType }[] = [
  { id: "category", label: "Loại hàng", kind: "category" },
  { id: "brand", label: "Hãng", kind: "brand" },
  { id: "purpose", label: "Công dụng", kind: "purpose" },
  { id: "ingredient", label: "Thành phần", kind: "ingredient" },
  { id: "model", label: "Dòng xe / thiết bị", kind: "model" },
  { id: "place", label: "Xuất xứ", kind: "place" },
];

const number = (value: number) => value.toLocaleString("vi-VN");

const WHOLE_GRAPH: ExploreNode = {
  id: "root",
  kind: "root",
  label: "Toàn đồ thị",
  children: 0,
  rel: null,
  reviewed: null,
  detail: null,
  thumb: null,
};

function entryOf(key: string, node: ExploreNode, parent: string | null): TreeEntry {
  return { key, node, parent, open: false, children: null, total: node.children, next: null, filter: "", loading: false, error: null };
}

/** The tree below one start node, loaded a level at a time as nodes are opened. */
function useTree(view: ExploreView, origin: ExploreNode) {
  const rootKey = origin.id;
  const [tree, setTree] = useState<Tree>({});
  const latest = useRef(tree);
  latest.current = tree;
  const generation = useRef(0);
  const requests = useRef(new Map<string, number>());

  const patch = useCallback((key: string, change: Partial<TreeEntry>) => {
    setTree((current) => (current[key] ? { ...current, [key]: { ...current[key], ...change } } : current));
  }, []);

  const load = useCallback(
    async (key: string, options: { offset?: number; filter?: string } = {}) => {
      const mine = generation.current;
      const entry = latest.current[key];
      if (!entry) return;
      const request = (requests.current.get(key) ?? 0) + 1;
      requests.current.set(key, request);
      const stale = () => mine !== generation.current || requests.current.get(key) !== request;
      const offset = options.offset ?? 0;
      const filter = options.filter ?? entry.filter;
      const parent = entry.parent ? latest.current[entry.parent]?.node.id : undefined;
      patch(key, { loading: true, error: null, filter });
      try {
        const page = await explore.children(entry.node.id, view, { offset, query: filter, exclude: parent });
        if (stale()) return;
        setTree((current) => {
          const target = current[key];
          if (!target) return current;
          const next = { ...current };
          const loaded = page.children.map((node) => {
            const child = `${key}>${node.id}`;
            // A node opened before keeps what is open below it.
            next[child] = next[child] ? { ...next[child], node } : entryOf(child, node, key);
            return child;
          });
          const kept = offset ? (target.children ?? []) : [];
          next[key] = {
            ...target,
            // The start node may only be known by its id: take what the server says it is.
            node: target.parent ? target.node : page.node,
            children: [...kept, ...loaded.filter((child) => !kept.includes(child))],
            total: page.total,
            next: page.next,
            loading: false,
          };
          return next;
        });
      } catch (error) {
        if (!stale()) patch(key, { loading: false, error: (error as Error).message });
      }
    },
    [view, patch],
  );

  const originRef = useRef(origin);
  originRef.current = origin;
  useEffect(() => {
    generation.current += 1;
    const start = { [rootKey]: { ...entryOf(rootKey, originRef.current, null), open: true } };
    latest.current = start;
    setTree(start);
    void load(rootKey);
  }, [rootKey, load]);

  const setOpen = useCallback(
    (key: string, open: boolean) => {
      const entry = latest.current[key];
      if (!entry || (open && entry.node.children === 0)) return;
      patch(key, { open });
      if (open && entry.children === null && !entry.loading) void load(key);
    },
    [patch, load],
  );

  const collapseAll = useCallback(() => {
    setTree((current) =>
      Object.fromEntries(Object.entries(current).map(([key, entry]) => [key, { ...entry, open: key === rootKey }])),
    );
  }, [rootKey]);

  return { tree, rootKey, load, setOpen, collapseAll };
}

/** Find any node by name and start exploring from it. */
function NodeSearch({ onPick }: { onPick: (node: ExploreNode) => void }) {
  const [text, setText] = useState("");
  const [results, setResults] = useState<ExploreNode[] | null>(null);
  const [error, setError] = useState("");
  const [at, setAt] = useState(0);
  const listId = useId();

  useEffect(() => {
    const query = text.trim();
    if (query.length < 2) {
      setResults(null);
      setError("");
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      explore.find(query, controller.signal).then(
        (nodes) => {
          setResults(nodes);
          setError("");
          setAt(0);
        },
        (e: Error) => !controller.signal.aborted && setError(e.message),
      );
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [text]);

  const pick = (node: ExploreNode) => {
    setText("");
    setResults(null);
    onPick(node);
  };

  const open = !!results && text.trim().length >= 2;
  return (
    <div className="relative min-w-0 flex-1 basis-64">
      <label className="sr-only" htmlFor={`${listId}-input`}>
        Tìm trong đồ thị
      </label>
      <input
        id={`${listId}-input`}
        type="search"
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && results[at] ? `${listId}-${at}` : undefined}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape") return setText("");
          if (!results?.length) return;
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            setAt((at + (event.key === "ArrowDown" ? 1 : results.length - 1)) % results.length);
          } else if (event.key === "Enter") {
            event.preventDefault();
            pick(results[at]);
          }
        }}
        placeholder="Tìm sản phẩm, hãng, công dụng, xuất xứ…"
        autoComplete="off"
        className="h-11 w-full rounded-md border bg-surface px-3 text-base outline-none focus-visible:ring-2 focus-visible:ring-brand"
      />
      {error && (
        <p role="alert" className="mt-1 text-sm text-danger">
          {error}
        </p>
      )}
      <ul
        id={listId}
        role="listbox"
        aria-label="Kết quả tìm trong đồ thị"
        className={cn("absolute z-20 mt-1 max-h-80 w-full overflow-auto rounded-md border bg-surface p-1 shadow-lg", !open && "hidden")}
      >
        {results?.length === 0 && <li className="px-3 py-2 text-sm text-muted-foreground">Không có nút nào tên như vậy.</li>}
        {results?.map((node, index) => (
          <li key={node.id} id={`${listId}-${index}`} role="option" aria-selected={index === at}>
            <button
              type="button"
              tabIndex={-1}
              onClick={() => pick(node)}
              onPointerEnter={() => setAt(index)}
              className={cn("flex min-h-11 w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm", index === at && "bg-brand-soft")}
            >
              <NodeMark node={node} />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{node.label}</span>
                <span className="block text-xs text-muted-foreground">
                  {KIND_LABEL[node.kind]}, {number(node.children)} {node.kind === "entity" ? "quan hệ" : "nút con"}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Narrow a long list of children by name. Mounted per node, so it starts from its filter. */
function ChildFilter({ entry, onFilter }: { entry: TreeEntry; onFilter: (filter: string) => void }) {
  const [text, setText] = useState(entry.filter);
  const apply = useRef(onFilter);
  apply.current = onFilter;
  const applied = useRef(entry.filter);
  useEffect(() => {
    const value = text.trim();
    if (value === applied.current) return;
    const timer = window.setTimeout(() => {
      applied.current = value;
      apply.current(value);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [text]);
  return (
    <label className="flex flex-col gap-1 text-sm font-medium">
      Lọc nút con theo tên
      <input
        type="search"
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder="gõ một phần tên"
        className="h-11 w-full rounded-md border bg-surface px-3 text-base font-normal outline-none focus-visible:ring-2 focus-visible:ring-brand"
      />
      {entry.filter && !entry.loading && (
        <span className="text-xs font-normal text-muted-foreground" aria-live="polite">
          {number(entry.total)} nút con khớp
        </span>
      )}
    </label>
  );
}

function NodeDetails({
  tree,
  selected,
  rootKey,
  network,
  onSelect,
  onOpen,
  onFrom,
  onFilter,
  onNetwork,
}: {
  tree: Tree;
  selected: string;
  rootKey: string;
  network: boolean;
  onSelect: (key: string) => void;
  onOpen: (key: string, open: boolean) => void;
  onFrom: (node: ExploreNode) => void;
  onFilter: (key: string, filter: string) => void;
  onNetwork: () => void;
}) {
  const entry = tree[selected];
  if (!entry) return null;
  const node = entry.node;
  const parent = entry.parent ? tree[entry.parent] : null;
  const trail: TreeEntry[] = [];
  for (let key = entry.parent; key && tree[key]; key = tree[key].parent) trail.unshift(tree[key]);
  const manyChildren = entry.open && entry.children !== null && (entry.total > PAGE_SIZE || !!entry.filter);
  // From a product the relation reads forwards; from a value, the product is what has it.
  const relation =
    node.rel && parent
      ? parent.node.kind === "entity"
        ? `${parent.node.label} ${REL_TEXT[node.rel] ?? node.rel} ${node.label}`
        : `${node.label} ${REL_TEXT[node.rel] ?? node.rel} ${parent.node.label}`
      : null;

  return (
    <aside aria-label="Chi tiết nút đang chọn" className="flex min-w-0 flex-col gap-3 rounded-lg border bg-surface p-4 text-sm">
      {trail.length > 0 && (
        <nav aria-label="Đường tới nút này">
          <ol className="flex flex-wrap items-center gap-x-1 text-xs text-muted-foreground">
            {trail.map((step) => (
              <li key={step.key} className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => onSelect(step.key)}
                  className="max-w-40 truncate rounded py-0.5 underline-offset-2 hover:text-brand hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                >
                  {step.node.label}
                </button>
                <span aria-hidden="true">/</span>
              </li>
            ))}
          </ol>
        </nav>
      )}

      <div className="flex items-start gap-3">
        {node.thumb ? (
          // eslint-disable-next-line @next/next/no-img-element -- served by the API
          <img src={thumbUrl(node.thumb)} alt={`Ảnh của ${node.label}`} width={72} height={72} className="size-[72px] shrink-0 rounded-md border bg-white object-contain" />
        ) : null}
        <div className="min-w-0">
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            {!node.thumb && <NodeMark node={node} size={16} />}
            {KIND_LABEL[node.kind]}
          </p>
          <h2 className="mt-0.5 text-base font-semibold leading-snug [overflow-wrap:anywhere]">{node.label}</h2>
          {node.detail && <p className="text-xs text-muted-foreground">{node.detail}</p>}
        </div>
      </div>

      {relation && (
        <p className="rounded-md bg-muted/60 p-2 text-xs [overflow-wrap:anywhere]">
          {relation}
          {node.reviewed !== null && (
            <span className={cn("mt-0.5 block font-medium", node.reviewed ? "text-brand" : "text-warn")}>
              {node.reviewed ? "Quan hệ đã được người duyệt" : "Quan hệ chưa được người duyệt"}
            </span>
          )}
        </p>
      )}

      <p>
        {node.children > 0 ? (
          <>
            <span className="font-semibold tabular-nums">{number(node.children)}</span>{" "}
            {node.kind === "root" || node.kind === "group" ? "nút con" : node.kind === "entity" ? "quan hệ để đi tiếp" : "sản phẩm nối với nút này"}
          </>
        ) : (
          <span className="text-muted-foreground">Không có nút con nào để đi tiếp.</span>
        )}
      </p>

      <div className="flex flex-wrap gap-2">
        {node.children > 0 && (
          <Button variant="brand" className="h-11" onClick={() => onOpen(selected, !entry.open)}>
            {entry.open ? "Thu gọn nút con" : "Hiện nút con"}
          </Button>
        )}
        {selected !== rootKey && node.kind !== "root" && (
          <Button variant="outline" className="h-11" onClick={() => onFrom(node)}>
            Xem từ nút này
          </Button>
        )}
        {node.kind === "entity" && (
          <>
            <Link href={`/admin/entities/${node.id}`} className={cn(buttonVariants({ variant: "outline" }), "h-11")}>
              Mở trang sản phẩm
            </Link>
            <Button variant="outline" className="h-11" aria-pressed={network} onClick={onNetwork}>
              {network ? "Ẩn mạng quan hệ" : "Xem mạng quan hệ"}
            </Button>
          </>
        )}
      </div>

      {manyChildren && <ChildFilter key={selected} entry={entry} onFilter={(filter) => onFilter(selected, filter)} />}
      {entry.error && (
        <p role="alert" className="text-danger">
          {entry.error}
        </p>
      )}
    </aside>
  );
}

/** A product with its values and a few other products on them, as a free-form network. */
function ProductNetwork({ node }: { node: ExploreNode }) {
  const state = useSubgraph({ ids: [node.id], siblings: 3 });
  return (
    <section aria-label={`Mạng quan hệ của ${node.label}`} className="rounded-lg border bg-surface p-4">
      <h2 className="text-base font-semibold [overflow-wrap:anywhere]">Mạng quan hệ của {node.label}</h2>
      <p className="mb-3 text-sm text-muted-foreground">Sản phẩm, các giá trị của nó và vài sản phẩm cùng dùng chung giá trị đó.</p>
      {state.status === "done" ? (
        <RelationGraph graph={state.data} thumbs={node.thumb ? { [node.id]: thumbUrl(node.thumb) } : {}} preview />
      ) : state.status === "error" ? (
        <ErrorBox message={state.message} />
      ) : (
        <div role="status" aria-label="Đang tải mạng quan hệ" className="h-72 animate-pulse rounded-md bg-muted motion-reduce:animate-none" />
      )}
    </section>
  );
}

export function GraphOverview({ initialView, initialNode }: { initialView?: string; initialNode?: string }) {
  const [view, setView] = useState<ExploreView>(VIEWS.find((v) => v.id === initialView)?.id ?? "category");
  const [origin, setOrigin] = useState<ExploreNode>(
    initialNode ? { ...WHOLE_GRAPH, id: initialNode, label: "Đang tải…" } : WHOLE_GRAPH,
  );
  const [selected, setSelected] = useState(origin.id);
  const [zoom, setZoom] = useState(1);
  const [network, setNetwork] = useState(false);
  const [size, setSize] = useState<GraphOverviewSize | null>(null);
  const [sizeError, setSizeError] = useState("");
  const { tree, rootKey, load, setOpen, collapseAll } = useTree(view, origin);

  const loadSize = useCallback(() => {
    explore.overview().then(
      (result) => {
        setSize(result);
        setSizeError("");
      },
      (e: Error) => setSizeError(e.message),
    );
  }, []);
  useEffect(loadSize, [loadSize]);

  // The address keeps the view and the start node, so a reload or a shared link comes back here.
  useEffect(() => {
    const params = new URLSearchParams();
    if (view !== "category") params.set("view", view);
    if (origin.id !== "root") params.set("node", origin.id);
    const query = params.toString();
    window.history.replaceState(null, "", query ? `?${query}` : window.location.pathname);
  }, [view, origin.id]);

  const start = (node: ExploreNode) => {
    const next = { ...node, rel: null, reviewed: null };
    setOrigin(next);
    setSelected(next.id);
    setNetwork(false);
  };
  const select = (key: string) => {
    if (key !== selected) setNetwork(false);
    setSelected(key);
  };
  // A click opens a closed node; on the open node already selected it closes it.
  const activate = (key: string) => {
    const entry = tree[key];
    if (!entry) return;
    if (!entry.open) setOpen(key, true);
    else if (selected === key) setOpen(key, false);
    select(key);
  };

  const current = tree[selected] ? selected : rootKey;
  const picked = tree[current]?.node;
  const root = tree[rootKey];
  const edges = size ? Object.values(size.relations).reduce((sum, count) => sum + count, 0) : 0;

  return (
    <>
      <PageTitle
        title="Tổng quan đồ thị"
        description="Đồ thị mà trang tìm kiếm đang dùng. Bấm vào một nút để hiện các nút con của nó; bấm lại nút đang chọn để thu gọn."
      />

      {size && (
        <p className="mb-3 text-sm text-muted-foreground">
          <span className="font-semibold tabular-nums text-foreground">{number(size.products)}</span> sản phẩm,{" "}
          <span className="font-semibold tabular-nums text-foreground">{number(edges)}</span> quan hệ:{" "}
          {Object.entries(size.relations)
            .map(([rel, count]) => `${REL_SHORT[rel] ?? rel} ${number(count)}`)
            .join(", ")}
          .
        </p>
      )}
      {sizeError && (
        <div className="mb-3">
          <ErrorBox message={sizeError} onRetry={loadSize} />
        </div>
      )}

      <div role="group" aria-label="Bắt đầu đồ thị từ" className="mb-3 flex gap-2 overflow-x-auto pb-1">
        {VIEWS.map((option) => {
          const active = origin.id === "root" && view === option.id;
          const count = size ? (option.id === "category" ? size.values.category : size.values[option.id]) : null;
          return (
            <button
              key={option.id}
              type="button"
              aria-pressed={active}
              onClick={() => {
                setView(option.id);
                start(WHOLE_GRAPH);
                // The tree restarts when the view changes while the start node stays "root".
              }}
              className={cn(
                "inline-flex min-h-11 shrink-0 items-center gap-2 rounded-md border px-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                active ? "border-brand bg-brand-soft" : "bg-surface text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              <NodeGlyph type={option.kind} />
              {option.label}
              {count !== null && <span className="text-xs tabular-nums text-muted-foreground">{number(count ?? 0)}</span>}
            </button>
          );
        })}
      </div>

      <div className="mb-3 flex flex-wrap items-start gap-2">
        <NodeSearch onPick={start} />
        <div role="group" aria-label="Phóng to, thu nhỏ" className="flex items-center gap-1">
          <Button variant="outline" className="h-11 w-11 px-0 text-lg" aria-label="Thu nhỏ" disabled={zoom <= ZOOM.min + 0.001} onClick={() => setZoom((z) => Math.max(ZOOM.min, z - ZOOM.step))}>
            −
          </Button>
          <Button variant="outline" className="h-11 w-16 px-0 tabular-nums" aria-label={`Đang ở ${Math.round(zoom * 100)}%, bấm để về 100%`} onClick={() => setZoom(1)}>
            {Math.round(zoom * 100)}%
          </Button>
          <Button variant="outline" className="h-11 w-11 px-0 text-lg" aria-label="Phóng to" disabled={zoom >= ZOOM.max - 0.001} onClick={() => setZoom((z) => Math.min(ZOOM.max, z + ZOOM.step))}>
            +
          </Button>
        </div>
        <Button
          variant="outline"
          className="h-11"
          onClick={() => {
            collapseAll();
            select(rootKey);
          }}
        >
          Thu gọn tất cả
        </Button>
      </div>

      {origin.id !== "root" && (
        <div className="mb-3 flex flex-wrap items-center gap-3 rounded-md border border-brand/40 bg-brand-soft px-3 py-2 text-sm">
          <p className="min-w-0 flex-1 [overflow-wrap:anywhere]">
            Đang xem đồ thị từ nút <span className="font-semibold">{root?.node.label ?? origin.label}</span>
          </p>
          <Button variant="outline" className="h-10" onClick={() => start(WHOLE_GRAPH)}>
            Về toàn đồ thị
          </Button>
        </div>
      )}

      {root?.error && (
        <div className="mb-3">
          <ErrorBox message={root.error} onRetry={() => void load(rootKey)} />
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_19rem]">
        <div className="min-w-0">
          <GraphTree
            tree={tree}
            rootKey={rootKey}
            selected={current}
            zoom={zoom}
            onZoom={setZoom}
            onActivate={activate}
            onSelect={select}
            onOpen={setOpen}
            onMore={(key) => void load(key, { offset: tree[key]?.next ?? 0 })}
            onRetry={(key) => void load(key)}
          />
          <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
            {(["entity", "brand", "category", "purpose", "ingredient", "model", "place"] as NodeType[]).map((type) => (
              <span key={type} className="inline-flex items-center gap-1">
                <NodeGlyph type={type} />
                {NODE_LABEL[type]}
              </span>
            ))}
            <span>Nét đứt: quan hệ chưa duyệt</span>
            <span>Kéo nền để di chuyển, Ctrl + cuộn để phóng to; phím mũi tên để đi giữa các nút</span>
          </p>
        </div>
        <NodeDetails
          tree={tree}
          selected={current}
          rootKey={rootKey}
          network={network}
          onSelect={select}
          onOpen={setOpen}
          onFrom={start}
          onFilter={(key, filter) => void load(key, { filter })}
          onNetwork={() => setNetwork((shown) => !shown)}
        />
      </div>

      {network && picked?.kind === "entity" && (
        <div className="mt-4">
          <ProductNetwork key={picked.id} node={picked} />
        </div>
      )}
    </>
  );
}
