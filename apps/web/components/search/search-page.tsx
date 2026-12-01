"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  type DragEvent,
  type FormEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";

import { AccountBar } from "@/components/auth/account-bar";
import { QueryGraph } from "@/components/graph/query-graph";
import { Button, buttonVariants } from "@/components/ui/button";
import { AUDIENCE_LABEL } from "@/lib/drugs";
import { ImageDetail } from "@/components/search/image-detail";
import { OriginAnswerCard } from "@/components/search/origin-answer";
import { SiteNav } from "@/components/site-nav";
import { PlanChips } from "@/components/search/plan-chips";
import { SearchIntro } from "@/components/search/search-intro";
import { ThemeToggle } from "@/components/theme/theme-toggle";
import { SearchTracePanel } from "@/components/search/search-trace";
import {
  API_URL,
  type ComposedSearchResponse,
  hitThumbUrl,
  type ImageSearchResponse,
  isSupplement,
  type ProductMatch,
  type SearchHit,
  type SearchResponse,
  searchComposed,
  searchImage,
  searchSimilar,
  searchText,
  shrinkImage,
  thumbnailOf,
  withBranchScores,
  withoutNotice,
} from "@/lib/search";
import { cn } from "@/lib/utils";

const STAGES: [string, string][] = [
  ["embed_query", "embed"],
  ["s1_spotting", "S1"],
  ["s2_expand", "S2"],
  ["qdrant", "Qdrant"],
  ["total", "tổng"],
];

const IMAGE_STAGES: [string, string][] = [
  ["decode", "đọc ảnh"],
  ["embed_image", "SigLIP2"],
  ["rank", "so khớp"],
  ["total", "tổng"],
];

const COMPOSED_STAGES: [string, string][] = [
  ["decode", "đọc ảnh"],
  ["embed_image", "SigLIP2 ảnh"],
  ["embed_query", "embed chữ"],
  ["embed_text_image", "SigLIP2 chữ"],
  ["understand", "S1+S2"],
  ["rank", "so khớp"],
  ["total", "tổng"],
];

/** The image a search started from: the user's file, or an image of the collection. */
type QueryImage = { preview: string; label: string };

/** The user's picture, kept at the search box so that words can be added to it. */
type Attached = { file: Blob; preview: string };

type State =
  | { kind: "idle" }
  | { kind: "loading"; query: string }
  | { kind: "loading-image"; image: QueryImage; words?: string }
  | { kind: "error"; query: string; message: string; retry: () => void }
  | { kind: "done"; data: SearchResponse; clientMs: number }
  | { kind: "done-image"; data: ImageSearchResponse; clientMs: number; image: QueryImage }
  | { kind: "done-composed"; data: ComposedSearchResponse; clientMs: number; image: QueryImage };

function failure(error: unknown): string {
  return error instanceof TypeError
    ? `Chưa kết nối được máy chủ tìm kiếm (${API_URL}). Kiểm tra máy chủ đang chạy rồi thử lại.`
    : (error as Error).message;
}

const imageUrlOf = (assetId: string) => `${API_URL}/api/v1/images/${assetId}`;

export function SearchPage() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [state, setState] = useState<State>({ kind: "idle" });
  const [openIndex, setOpenIndex] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const [attached, setAttached] = useState<Attached | null>(null);
  const controller = useRef<AbortController | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const objectUrl = useRef<string | null>(null);

  // The query whose branch scores are being fetched, so one opening asks only once.
  const tracing = useRef<string | null>(null);

  /** Fetches the per-branch scores of the results on the page, once someone wants to see them. */
  const loadBranchScores = async (data: SearchResponse) => {
    const waiting = Object.values(data.trace.channels).includes("not_requested");
    if (!waiting || tracing.current === data.query) return;
    tracing.current = data.query;
    const traced = await searchText(data.query, undefined, true).catch(() => null);
    tracing.current = null;
    // Another search may have replaced the page meanwhile.
    setState((current) =>
      current.kind === "done" && current.data.query === data.query
        ? { ...current, data: withBranchScores(current.data, traced) }
        : current,
    );
  };

  /** Cancels the running search and returns the signal of the next one. */
  const begin = () => {
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    setOpenIndex(null);
    return current.signal;
  };

  const setUrl = (key: "q" | "similar" | null, value?: string) => {
    const url = new URL(window.location.href);
    url.searchParams.delete("q");
    url.searchParams.delete("similar");
    if (key && value) url.searchParams.set(key, value);
    window.history.replaceState(null, "", url);
  };

  const run = useCallback(async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed) {
      input.current?.focus();
      return;
    }
    const signal = begin();
    setAttached(null);
    setQuery(trimmed);
    setState({ kind: "loading", query: trimmed });
    setUrl("q", trimmed);
    const started = performance.now();
    try {
      const data = await searchText(trimmed, signal);
      setState({ kind: "done", data, clientMs: performance.now() - started });
      if (data.drug_redirect) {
        router.push(`/thuoc?q=${encodeURIComponent(trimmed)}`);
      }
    } catch (error) {
      if (signal.aborted) return;
      setState({ kind: "error", query: trimmed, message: failure(error), retry: () => void run(trimmed) });
    }
  }, []);

  const runImage = useCallback(async (file: Blob) => {
    if (file.type && !file.type.startsWith("image/")) {
      setState({ kind: "error", query: "ảnh", message: "Tệp này không phải ảnh.", retry: () => fileInput.current?.click() });
      return;
    }
    const signal = begin();
    if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
    objectUrl.current = URL.createObjectURL(file);
    const image = { preview: objectUrl.current, label: "ảnh của bạn" };
    setAttached({ file, preview: objectUrl.current });
    setQuery("");
    setState({ kind: "loading-image", image });
    setUrl(null);
    const started = performance.now();
    try {
      const data = await searchImage(await shrinkImage(file), signal);
      setState({ kind: "done-image", data, clientMs: performance.now() - started, image });
    } catch (error) {
      if (signal.aborted) return;
      setState({ kind: "error", query: "ảnh", message: failure(error), retry: () => void runImage(file) });
    }
  }, []);

  const runComposed = useCallback(async (picture: Attached, words: string) => {
    const signal = begin();
    const image = { preview: picture.preview, label: "ảnh của bạn" };
    setQuery(words);
    setState({ kind: "loading-image", image, words });
    setUrl(null);
    const started = performance.now();
    try {
      const data = await searchComposed(await shrinkImage(picture.file), words, signal);
      setState({ kind: "done-composed", data, clientMs: performance.now() - started, image });
    } catch (error) {
      if (signal.aborted) return;
      setState({ kind: "error", query: words, message: failure(error), retry: () => void runComposed(picture, words) });
    }
  }, []);

  const runSimilar = useCallback(async (assetId: string) => {
    const signal = begin();
    setAttached(null);
    const image = { preview: thumbnailOf(imageUrlOf(assetId)), label: "ảnh đã chọn" };
    setQuery("");
    setState({ kind: "loading-image", image });
    setUrl("similar", assetId);
    const started = performance.now();
    try {
      const data = await searchSimilar(assetId, signal);
      setState({ kind: "done-image", data, clientMs: performance.now() - started, image });
    } catch (error) {
      if (signal.aborted) return;
      setState({ kind: "error", query: "ảnh", message: failure(error), retry: () => void runSimilar(assetId) });
    }
  }, []);

  // React StrictMode (dev) mounts effects twice; the first request would be aborted client-side
  // but the API still runs it, and its single worker then queues the real one behind it.
  const initialRun = useRef(false);

  useEffect(() => {
    const params = new URL(window.location.href).searchParams;
    const initial = params.get("q");
    const similar = params.get("similar");
    if ((initial || similar) && !initialRun.current) {
      initialRun.current = true;
      void (similar ? runSimilar(similar) : run(initial!));
    }
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.key === "/" && target?.tagName !== "INPUT") {
        event.preventDefault();
        input.current?.focus();
      }
    };
    // Ctrl+V of a copied image (a screenshot, an image copied from a web page) searches with it.
    const onPaste = (event: ClipboardEvent) => {
      const file = Array.from(event.clipboardData?.files ?? []).find((item) => item.type.startsWith("image/"));
      if (!file) return;
      event.preventDefault();
      void runImage(file);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("paste", onPaste);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("paste", onPaste);
    };
  }, [run, runImage, runSimilar]);

  const reset = () => {
    controller.current?.abort();
    setAttached(null);
    setQuery("");
    setOpenIndex(null);
    setState({ kind: "idle" });
    setUrl(null);
    input.current?.focus();
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    const file = Array.from(event.dataTransfer.files).find((item) => item.type.startsWith("image/"));
    if (file) void runImage(file);
  };

  const similarTo = (hit: SearchHit) => void runSimilar(hit.asset_id);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!attached) return void run(query);
    // With a picture attached, words make it a text + image search.
    const words = query.trim();
    void (words ? runComposed(attached, words) : runImage(attached.file));
  };

  const detach = () => {
    setAttached(null);
    input.current?.focus();
  };

  const idle = state.kind === "idle";

  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-6xl flex-col gap-5 px-4 py-4 sm:px-6">
      <header className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <button
          type="button"
          onClick={reset}
          aria-label="V-Lookup, về trang tìm kiếm ban đầu"
          className="min-h-11 rounded text-xl font-bold tracking-tight text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
        >
          V-Lookup
        </button>
        <SiteNav />
        <div className="ml-auto flex flex-wrap items-center justify-end gap-x-3 gap-y-1">
          <ThemeToggle />
          <AccountBar />
        </div>
      </header>

      <main className="flex flex-col gap-8">
        <div
          onDragOver={(event) => {
            if (!event.dataTransfer.types.includes("Files")) return;
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
          }}
          onDrop={onDrop}
          className={cn(
            "flex flex-col rounded-lg border border-panel-border bg-panel transition-colors",
            idle ? "gap-6 px-5 py-8 sm:px-10 sm:py-12" : "gap-2 p-4 sm:px-6",
            dragging && "border-dashed border-brand bg-brand-soft",
          )}
        >
          <div className={idle ? "flex flex-col gap-3" : "sr-only"}>
            <h1 className="text-3xl font-bold leading-tight tracking-tight sm:text-5xl sm:leading-tight">
              Tìm ảnh sản phẩm bằng tiếng Việt
            </h1>
            <p className="max-w-[62ch] text-muted-foreground sm:text-lg">
              Đồ điện tử, thuốc, món đặc sản, phụ tùng, đồ thủ công. Mỗi kết quả là ảnh sản phẩm,
              xem được trang nguồn.
            </p>
          </div>

          <form onSubmit={onSubmit} role="search" className="flex flex-col gap-2">
            <label htmlFor="q" className={idle ? "text-sm font-medium" : "sr-only"}>
              Bạn đang tìm sản phẩm gì?
            </label>
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                ref={input}
                id="q"
                name="q"
                type="search"
                autoComplete="off"
                enterKeyHint="search"
                maxLength={300}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={attached ? "Thêm chữ về ảnh này: loại hàng, hãng, màu sắc…" : "Tên, mô tả, hãng hoặc đặc sản…"}
                className={cn(
                  "w-full min-w-0 rounded-md border bg-surface px-4 text-base outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-brand",
                  idle ? "min-h-14 sm:text-lg" : "min-h-12",
                )}
              />
              <input
                ref={fileInput}
                type="file"
                accept="image/*"
                tabIndex={-1}
                aria-hidden="true"
                className="sr-only"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = ""; // choosing the same file again must search again
                  if (file) void runImage(file);
                }}
              />
              <Button
                type="button"
                variant="outline"
                size="lg"
                onClick={() => fileInput.current?.click()}
                disabled={state.kind === "loading-image"}
                title="Tìm sản phẩm giống một ảnh (chọn tệp, kéo thả hoặc dán ảnh)"
                className={cn("shrink-0 gap-2 text-base focus-visible:ring-brand", idle ? "h-14" : "h-12")}
              >
                <ImageIcon />
                {state.kind === "loading-image" ? "Đang so ảnh…" : "Bằng ảnh"}
              </Button>
              <Button
                type="submit"
                variant="brand"
                size="lg"
                className={cn(
                  "shrink-0 text-base font-semibold focus-visible:ring-brand",
                  idle ? "h-14" : "h-12",
                )}
                disabled={state.kind === "loading"}
              >
                {state.kind === "loading" ? "Đang tìm…" : "Tìm kiếm"}
              </Button>
            </div>
            {attached && <AttachedImage image={attached} words={query.trim()} onRemove={detach} />}
            {idle && (
              <p className="text-sm text-muted-foreground">
                <span className="hidden sm:inline">
                  Mẹo: nhấn phím <kbd className="rounded border bg-surface px-1.5">/</kbd> để gõ vào ô tìm
                  kiếm.{" "}
                </span>
                Có ảnh sản phẩm? Kéo thả vào đây hoặc dán (Ctrl+V) để tìm sản phẩm giống nó, rồi gõ thêm chữ
                nếu muốn tìm bằng cả ảnh và chữ.
              </p>
            )}
          </form>
        </div>

        {idle && <SearchIntro onPick={(text) => void run(text)} />}

        <section
          aria-live="polite"
          aria-busy={state.kind === "loading" || state.kind === "loading-image"}
          className={cn("flex flex-col gap-4", idle && "sr-only")}
        >
          {state.kind === "loading" && (
            <>
              <p className="text-muted-foreground">Đang tìm “{state.query}”…</p>
              <ResultSkeleton />
            </>
          )}
          {state.kind === "loading-image" && (
            <>
              <QueryImageHeading image={state.image}>
                <p className="text-muted-foreground">
                  {state.words
                    ? `Đang tìm bằng ${state.image.label} và “${state.words}”…`
                    : `Đang tìm ảnh giống ${state.image.label}…`}
                </p>
              </QueryImageHeading>
              <ResultSkeleton />
            </>
          )}
          {state.kind === "error" && (
            <div role="alert" className="rounded-lg border border-danger/40 bg-danger-soft p-4">
              <p className="font-semibold text-danger">Chưa tìm được</p>
              <p className="mt-1 text-sm">{state.message}</p>
              <Button variant="outline" className="mt-3 h-11" onClick={state.retry}>
                Thử lại
              </Button>
            </div>
          )}
          {state.kind === "done" && (
            <>
              <Results data={state.data} onPick={run} onOpen={setOpenIndex} />
              <SearchTracePanel data={state.data} onNeedBranchScores={() => void loadBranchScores(state.data)} />
              <Timings stages={STAGES} timings={state.data.timings} clientMs={state.clientMs} />
              <ImageDetail
                data={state.data}
                index={openIndex}
                onIndex={setOpenIndex}
                onClose={() => setOpenIndex(null)}
                onSimilar={similarTo}
                onNeedBranchScores={() => void loadBranchScores(state.data)}
              />
            </>
          )}
          {state.kind === "done-image" && (
            <>
              <ImageResults data={state.data} image={state.image} onPick={run} onOpen={setOpenIndex} />
              <Timings stages={IMAGE_STAGES} timings={state.data.timings} clientMs={state.clientMs} />
              <ImageDetail
                data={state.data}
                queryImage={state.image.preview}
                index={openIndex}
                onIndex={setOpenIndex}
                onClose={() => setOpenIndex(null)}
                onSimilar={similarTo}
              />
            </>
          )}
          {state.kind === "done-composed" && (
            <>
              <ComposedResults data={state.data} image={state.image} onPick={run} onOpen={setOpenIndex} />
              <Timings stages={COMPOSED_STAGES} timings={state.data.timings} clientMs={state.clientMs} />
              <ImageDetail
                data={state.data}
                queryImage={state.image.preview}
                index={openIndex}
                onIndex={setOpenIndex}
                onClose={() => setOpenIndex(null)}
                onSimilar={similarTo}
              />
            </>
          )}
        </section>
      </main>
    </div>
  );
}

function Results({
  data,
  onPick,
  onOpen,
}: {
  data: SearchResponse;
  onPick: (text: string) => void;
  onOpen: (index: number) => void;
}) {
  if (data.drug_redirect) {
    const who = data.drug_redirect.audiences.map((a) => AUDIENCE_LABEL[a] ?? a).join(", ");
    return (
      <div role="note" className="rounded-lg border border-warn/40 bg-warn-soft p-4 text-sm">
        <p className="text-base font-semibold">
          Đang chuyển sang mục Thuốc để kiểm tra cảnh báo cho {who}
        </p>
        <p className="mt-1">
          Trang tìm kiếm chung không kiểm tra cảnh báo hoạt chất theo đối tượng nhạy cảm. Hãy xem kết quả tại mục Thuốc để tách riêng các thuốc cần tránh hoặc cần hỏi bác sĩ.
        </p>
        <Link
          href={`/thuoc?q=${encodeURIComponent(data.query)}`}
          className={cn(buttonVariants({ variant: "brand" }), "mt-3 h-10")}
        >
          Xem trong mục Thuốc
        </Link>
      </div>
    );
  }
  if (data.clarification) {
    return (
      <div className="rounded-lg border border-warn/40 bg-warn-soft p-4">
        <p className="font-medium">Tên này khớp nhiều sản phẩm. Bạn muốn tìm cái nào?</p>
        {data.clarification.map((item) => (
          <div key={item.text} className="mt-3 flex flex-wrap gap-2">
            {item.options.map((option) => (
              <Button key={option.entity_id} variant="outline" onClick={() => onPick(option.name)}>
                {option.name}
              </Button>
            ))}
          </div>
        ))}
      </div>
    );
  }
  if (data.out_of_scope) {
    return (
      <div className="rounded-lg border bg-surface p-4 text-sm">
        <p className="text-base font-semibold">Câu này không nói về sản phẩm nào trong kho.</p>
        <p className="mt-1 text-muted-foreground">
          Hãy nêu tên hoặc mô tả một sản phẩm: đồ điện tử, thuốc, món đặc sản, phụ tùng hay đồ thủ công.
        </p>
      </div>
    );
  }
  const without = data.trace.without ? withoutNotice(data.trace.without) : null;
  return (
    <>
      <div className="flex flex-col gap-2">
        <h2 className="text-lg font-semibold sm:text-2xl">
          {data.results.length} ảnh cho “{data.query}”
        </h2>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <p className="text-sm text-muted-foreground">Hệ thống hiểu là:</p>
          <PlanChips data={data} />
        </div>
        {without && (
          <div role="note" className="max-w-[75ch] rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-sm">
            <p className="font-semibold">{without.title}</p>
            <p className="mt-1">{without.body}</p>
          </div>
        )}
        {data.origin_answer && <OriginAnswerCard answer={data.origin_answer} />}
      </div>
      {data.results.length === 0 && without ? (
        <p className="rounded-lg border border-dashed p-6 text-sm text-muted-foreground">
          Không có ảnh nào được hiển thị cho câu này.
        </p>
      ) : data.results.length === 0 && data.trace.status === "no_target" ? (
        <p className="rounded-lg border border-dashed p-6 text-sm text-muted-foreground">
          Trong kho, {data.trace.values.map((value) => value.label).join(", ") || "hãng này"} chưa có sản
          phẩm nào khác ngoài {data.trace.origins.map((node) => node.label).join(", ")}.
        </p>
      ) : data.results.length === 0 ? (
        <p className="rounded-lg border border-dashed p-6 text-sm text-muted-foreground">
          Chưa có ảnh phù hợp. Thử bỏ bớt chi tiết, hoặc gõ tên sản phẩm.
        </p>
      ) : (
        <ResultGrid hits={data.results} onOpen={onOpen} />
      )}
      {data.results.length > 0 && <QueryGraph key={data.query} data={data} />}
    </>
  );
}

function ResultGrid({
  hits,
  onOpen,
  badge,
}: {
  hits: SearchHit[];
  onOpen: (index: number) => void;
  /** Extra text on each card, e.g. the image cosine. */
  badge?: (hit: SearchHit) => string | null;
}) {
  return (
    <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
      {hits.map((hit, index) => (
        <li key={hit.asset_id}>
          <button
            type="button"
            onClick={() => onOpen(index)}
            aria-haspopup="dialog"
            aria-label={`Xem chi tiết ảnh ${index + 1}: ${hit.entity_names.join(", ")}`}
            className="group flex h-full w-full flex-col overflow-hidden rounded-lg border bg-surface text-left transition-shadow hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
          >
            <span className="relative block aspect-square bg-white">
              {/* eslint-disable-next-line @next/next/no-img-element -- served by the API, sizes vary */}
              <img
                src={hitThumbUrl(hit)}
                alt=""
                width={320}
                height={320}
                decoding="async"
                fetchPriority={index < 5 ? "high" : "auto"}
                className="h-full w-full object-contain p-2 transition-transform duration-200 group-hover:scale-[1.03]"
              />
              <span className="absolute left-2 top-2 rounded bg-slate-900/75 px-2 text-xs font-medium text-white">
                {index + 1}
              </span>
            </span>
            <span className="flex flex-1 flex-col gap-1 border-t p-3">
              <span className="line-clamp-2 text-sm font-medium leading-snug">{hit.entity_names.join(" · ")}</span>
              {isSupplement(hit) && (
                <span className="w-fit rounded border border-warn/40 bg-warn-soft px-1.5 text-xs">
                  Xếp nhóm thực phẩm chức năng
                </span>
              )}
              <span className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                {hit.domain && <span className="truncate">{hit.domain.replace(/^www\./, "")}</span>}
                {badge?.(hit) && <span className="shrink-0 font-mono tabular-nums">{badge(hit)}</span>}
              </span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function QueryImageHeading({ image, children }: { image: QueryImage; children: ReactNode }) {
  return (
    <div className="flex items-center gap-3">
      {/* eslint-disable-next-line @next/next/no-img-element -- a local object URL or an API thumbnail */}
      <img
        src={image.preview}
        alt={`Ảnh dùng để tìm (${image.label})`}
        className="h-16 w-16 shrink-0 rounded-md border bg-white object-contain p-1 sm:h-20 sm:w-20"
      />
      <div className="min-w-0">{children}</div>
    </div>
  );
}

const cosine = (value: number | null | undefined) =>
  value === null || value === undefined ? "—" : value.toFixed(3).replace(".", ",");

function ImageResults({
  data,
  image,
  onPick,
  onOpen,
}: {
  data: ImageSearchResponse;
  image: QueryImage;
  onPick: (text: string) => void;
  onOpen: (index: number) => void;
}) {
  return (
    <>
      <div className="flex flex-col gap-3">
        <QueryImageHeading image={image}>
          <h2 className="text-lg font-semibold sm:text-2xl">
            {data.results.length} ảnh giống {image.label}
          </h2>
          <p className="text-sm text-muted-foreground">
            So vector ảnh SigLIP2 với mọi ảnh trong kho, rồi gom theo sản phẩm.
          </p>
        </QueryImageHeading>
        {data.weak_match ? (
          <p role="note" className="max-w-[75ch] rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-sm">
            Chưa thấy ảnh nào trong kho thật sự giống ảnh này (cosine cao nhất {cosine(data.best_cosine)}). Có thể sản
            phẩm chưa có trong kho; dưới đây là các ảnh gần nhất.
          </p>
        ) : (
          !data.confident && (
            <p className="text-sm text-muted-foreground">
              Ảnh gần với vài sản phẩm cùng lúc, nên kết quả chia cho các sản phẩm đó.
            </p>
          )
        )}
        {data.products.length > 0 && <ProductList products={data.products} onPick={onPick} />}
      </div>
      {data.results.length === 0 ? (
        <p className="rounded-lg border border-dashed p-6 text-sm text-muted-foreground">
          Chưa có ảnh nào trong kho để so.
        </p>
      ) : (
        <ResultGrid hits={data.results} onOpen={onOpen} badge={(hit) => cosine(hit.scores.img)} />
      )}
    </>
  );
}

function AttachedImage({ image, words, onRemove }: { image: Attached; words: string; onRemove: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md border border-brand/40 bg-brand-soft p-2">
      {/* eslint-disable-next-line @next/next/no-img-element -- a local object URL */}
      <img
        src={image.preview}
        alt="Ảnh đang gắn kèm"
        className="h-11 w-11 shrink-0 rounded border bg-white object-contain"
      />
      <p className="min-w-0 flex-1 basis-48 text-sm">
        <span className="block font-semibold">Chế độ: {words ? "chữ + ảnh → ảnh" : "ảnh → ảnh"}</span>
        <span className="block text-muted-foreground">
          {words
            ? "Nhấn Tìm kiếm để tìm bằng cả ảnh và chữ."
            : "Gõ thêm loại hàng, hãng hoặc màu sắc để tìm bằng cả ảnh và chữ."}
        </span>
      </p>
      <Button type="button" variant="outline" className="h-11 shrink-0 focus-visible:ring-brand" onClick={onRemove}>
        Bỏ ảnh
      </Button>
    </div>
  );
}

function ComposedResults({
  data,
  image,
  onPick,
  onOpen,
}: {
  data: ComposedSearchResponse;
  image: QueryImage;
  onPick: (text: string) => void;
  onOpen: (index: number) => void;
}) {
  const without = data.without ? withoutNotice(data.without) : null;
  return (
    <>
      <div className="flex flex-col gap-3">
        <QueryImageHeading image={image}>
          <h2 className="text-lg font-semibold sm:text-2xl">
            {data.results.length} ảnh cho {image.label} và “{data.query}”
          </h2>
          <p className="text-sm text-muted-foreground">So cả ảnh lẫn chữ với mọi ảnh trong kho, rồi gom theo sản phẩm.</p>
        </QueryImageHeading>
        {data.named.length > 0 && (
          <p className="text-sm text-muted-foreground">
            Chữ bạn gõ nhắc tới{" "}
            <span className="font-medium text-foreground">{data.named.map((node) => node.label).join(", ")}</span>: ảnh
            của {data.named_products} sản phẩm liên quan được ưu tiên.
          </p>
        )}
        {data.excluded_products > 0 && (
          <p className="text-sm text-muted-foreground">Đã bỏ {data.excluded_products} sản phẩm theo yêu cầu loại trừ.</p>
        )}
        {without && (
          <div role="note" className="max-w-[75ch] rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-sm">
            <p className="font-semibold">{without.title}</p>
            <p className="mt-1">{without.body}</p>
          </div>
        )}
        {data.results.length > 0 && data.weak_match && (
          <p role="note" className="max-w-[75ch] rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-sm">
            Chưa thấy ảnh nào trong kho thật sự giống ảnh này (cosine ảnh cao nhất {cosine(data.best_cosine)}). Kết quả
            có thể dựa nhiều vào chữ bạn gõ.
          </p>
        )}
        {data.products.length > 0 && (
          <ProductList products={data.products} onPick={onPick} note="Xếp theo cả ảnh và chữ; cosine chỉ đo độ giống ảnh." />
        )}
      </div>
      {data.results.length === 0 ? (
        <p className="rounded-lg border border-dashed p-6 text-sm text-muted-foreground">
          Không có ảnh nào được hiển thị cho ảnh và chữ này.
        </p>
      ) : (
        <ResultGrid hits={data.results} onOpen={onOpen} badge={(hit) => cosine(hit.scores.img)} />
      )}
    </>
  );
}

function ProductList({
  products,
  onPick,
  note,
}: {
  products: ProductMatch[];
  onPick: (text: string) => void;
  /** How the list is ordered, when it is not by the cosine each product shows. */
  note?: string;
}) {
  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-sm font-medium">Sản phẩm khớp nhất</h3>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
      <ol className="flex flex-wrap gap-2" aria-label="Sản phẩm khớp nhất, xếp theo độ giống">
        {products.map((product, index) => (
          <li key={product.entity_id}>
            <button
              type="button"
              onClick={() => onPick(product.name)}
              title={`Tìm theo tên “${product.name}” để xem thêm ảnh và quan hệ của sản phẩm`}
              className={cn(
                "flex min-h-11 max-w-[18rem] items-center gap-2 rounded-lg border bg-surface p-1.5 pr-3 text-left transition-shadow hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                index === 0 && "border-brand/40 bg-brand-soft",
              )}
            >
              {/* eslint-disable-next-line @next/next/no-img-element -- served by the API */}
              <img
                src={hitThumbUrl(product)}
                alt=""
                width={40}
                height={40}
                decoding="async"
                className="h-10 w-10 shrink-0 rounded bg-white object-contain"
              />
              <span className="min-w-0">
                <span className="line-clamp-1 text-sm font-medium">{product.name}</span>
                <span className="block text-xs tabular-nums text-muted-foreground">
                  cosine {cosine(product.best_cosine)} · {product.images} ảnh gần
                </span>
              </span>
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
}

function ImageIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="3" width="18" height="18" rx="2" />
      <circle cx="9" cy="9" r="2" />
      <path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21" />
    </svg>
  );
}

function Timings({
  stages,
  timings,
  clientMs,
}: {
  stages: [string, string][];
  timings: Record<string, number>;
  clientMs: number;
}) {
  return (
    <dl aria-label="Thời gian xử lý" className="flex flex-wrap gap-x-3 gap-y-1 text-xs tabular-nums text-muted-foreground">
      {stages.filter(([key]) => key in timings).map(([key, label]) => (
        <div key={key} className="flex gap-1">
          <dt>{label}</dt>
          <dd className="text-foreground">{Math.round(timings[key])} ms</dd>
        </div>
      ))}
      <div className="flex gap-1">
        <dt>trình duyệt</dt>
        <dd className="text-foreground">{Math.round(clientMs)} ms</dd>
      </div>
    </dl>
  );
}

function ResultSkeleton() {
  return (
    <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5" aria-label="Đang tải kết quả">
      {Array.from({ length: 10 }, (_, index) => (
        <li key={index} className="overflow-hidden rounded-lg border bg-surface">
          <div className="aspect-square animate-pulse bg-muted" />
          <div className="space-y-2 p-3">
            <div className="h-3 w-4/5 animate-pulse rounded bg-muted" />
            <div className="h-3 w-1/2 animate-pulse rounded bg-muted" />
          </div>
        </li>
      ))}
    </ul>
  );
}
