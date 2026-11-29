"use client";

import Link from "next/link";
import { type DragEvent, type FormEvent, type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";

import { AccountBar } from "@/components/auth/account-bar";
import { DrugDetail } from "@/components/drugs/drug-detail";
import { ImageResults, QueryPhoto, TextResults } from "@/components/drugs/drug-results";
import { SiteNav } from "@/components/site-nav";
import { ThemeToggle } from "@/components/theme/theme-toggle";
import { Button } from "@/components/ui/button";
import {
  type DrugCard,
  type DrugFacet,
  type DrugFacets,
  type DrugFilters,
  type DrugImageSearchResponse,
  type DrugSearchResponse,
  fetchDrugFacets,
  NO_FILTERS,
  searchDrugImage,
  searchDrugs,
  type Section,
  SECTION_LABEL,
  SECTIONS,
} from "@/lib/drugs";
import { API_URL, shrinkImage } from "@/lib/search";
import { cn } from "@/lib/utils";

/** What was searched last: changing the section or a filter runs it again. */
type Asked = { kind: "text"; query: string } | { kind: "image"; file: Blob; preview: string };

type State =
  | { kind: "idle" }
  | { kind: "loading"; asked: Asked }
  | { kind: "error"; message: string }
  | { kind: "done"; data: DrugSearchResponse; ms: number }
  | { kind: "done-image"; data: DrugImageSearchResponse; preview: string; ms: number };

const PARAM: Record<Section, string | null> = { medicine: null, supplement: "tpcn" };

function failure(error: unknown): string {
  return error instanceof TypeError
    ? `Chưa kết nối được máy chủ tìm kiếm (${API_URL}). Kiểm tra máy chủ đang chạy rồi thử lại.`
    : (error as Error).message;
}

function writeUrl(section: Section, query: string | null) {
  const url = new URL(window.location.href);
  url.search = "";
  const tab = PARAM[section];
  if (tab) url.searchParams.set("muc", tab);
  if (query) url.searchParams.set("q", query);
  window.history.replaceState(null, "", url);
}

export function DrugPage() {
  const [section, setSection] = useState<Section>("medicine");
  const [filters, setFilters] = useState<DrugFilters>(NO_FILTERS);
  const [query, setQuery] = useState("");
  const [state, setState] = useState<State>({ kind: "idle" });
  const [facets, setFacets] = useState<DrugFacets | null>(null);
  const [facetError, setFacetError] = useState<string | null>(null);
  const [facetTry, setFacetTry] = useState(0);
  const [open, setOpen] = useState<DrugCard | null>(null);
  const [showFilters, setShowFilters] = useState(false);
  const [dragging, setDragging] = useState(false);

  const input = useRef<HTMLInputElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const controller = useRef<AbortController | null>(null);
  const asked = useRef<Asked | null>(null);
  const preview = useRef<string | null>(null);
  // The paste listener is set up once, so it reads the current section and filters from here.
  const view = useRef({ section: "medicine" as Section, filters: NO_FILTERS });

  const run = useCallback(async (next: Asked, target: Section, chosen: DrugFilters) => {
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    asked.current = next;
    view.current = { section: target, filters: chosen };
    setSection(target);
    setFilters(chosen);
    setOpen(null);
    setState({ kind: "loading", asked: next });
    writeUrl(target, next.kind === "text" ? next.query : null);
    const started = performance.now();
    try {
      if (next.kind === "text") {
        const data = await searchDrugs(next.query, target, chosen, current.signal);
        if (current.signal.aborted) return;
        setState({ kind: "done", data, ms: performance.now() - started });
      } else {
        const data = await searchDrugImage(await shrinkImage(next.file), target, chosen, current.signal);
        if (current.signal.aborted) return;
        setState({ kind: "done-image", data, preview: next.preview, ms: performance.now() - started });
      }
    } catch (error) {
      if (current.signal.aborted) return;
      setState({ kind: "error", message: failure(error) });
    }
  }, []);

  const searchText = (text: string) => {
    const trimmed = text.trim();
    if (!trimmed) {
      input.current?.focus();
      return;
    }
    setQuery(trimmed);
    void run({ kind: "text", query: trimmed }, view.current.section, view.current.filters);
  };

  const searchPhoto = useCallback(
    (file: File) => {
      if (file.type && !file.type.startsWith("image/")) {
        setState({ kind: "error", message: "Tệp này không phải ảnh." });
        asked.current = null;
        return;
      }
      if (preview.current) URL.revokeObjectURL(preview.current);
      preview.current = URL.createObjectURL(file);
      setQuery("");
      void run({ kind: "image", file, preview: preview.current }, view.current.section, view.current.filters);
    },
    [run],
  );

  /** Filters belong to one section, so switching drops them. */
  const switchTo = (target: Section) => {
    if (target === view.current.section) return;
    if (asked.current) {
      void run(asked.current, target, NO_FILTERS);
      return;
    }
    controller.current?.abort();
    view.current = { section: target, filters: NO_FILTERS };
    setSection(target);
    setFilters(NO_FILTERS);
    setState({ kind: "idle" });
    writeUrl(target, null);
  };

  const applyFilters = (chosen: DrugFilters) => {
    if (asked.current) {
      void run(asked.current, view.current.section, chosen);
      return;
    }
    view.current = { ...view.current, filters: chosen };
    setFilters(chosen);
  };

  useEffect(() => {
    const abort = new AbortController();
    setFacetError(null);
    fetchDrugFacets(abort.signal)
      .then(setFacets)
      .catch((error: unknown) => {
        if (!abort.signal.aborted) setFacetError(failure(error));
      });
    return () => abort.abort();
  }, [facetTry]);

  // React StrictMode (dev) mounts effects twice; the first request would still run on the API.
  const initialRun = useRef(false);

  useEffect(() => {
    const params = new URL(window.location.href).searchParams;
    if (!initialRun.current) {
      initialRun.current = true;
      const target: Section = params.get("muc") === PARAM.supplement ? "supplement" : "medicine";
      view.current = { section: target, filters: NO_FILTERS };
      setSection(target);
      const initial = params.get("q")?.trim();
      if (initial) {
        setQuery(initial);
        void run({ kind: "text", query: initial }, target, NO_FILTERS);
      }
    }
    const onPaste = (event: ClipboardEvent) => {
      const file = Array.from(event.clipboardData?.files ?? []).find((item) => item.type.startsWith("image/"));
      if (!file) return;
      event.preventDefault();
      searchPhoto(file);
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [run, searchPhoto]);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    searchText(query);
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    const file = Array.from(event.dataTransfer.files).find((item) => item.type.startsWith("image/"));
    if (file) searchPhoto(file);
  };

  const onTabKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const target = SECTIONS.find((item) => item !== view.current.section)!;
    switchTo(target);
    document.getElementById(`tab-${target}`)?.focus();
  };

  const loading = state.kind === "loading";
  const facet = facets?.[section];
  const active = filters.groups.length + filters.forms.length;

  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-6xl flex-col gap-5 px-4 py-4 sm:px-6">
      <header className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <Link
          href="/"
          className="inline-flex min-h-11 items-center rounded text-xl font-bold tracking-tight text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
        >
          V-Lookup
        </Link>
        <SiteNav />
        <div className="ml-auto flex flex-wrap items-center justify-end gap-x-3 gap-y-1">
          <ThemeToggle />
          <AccountBar />
        </div>
      </header>

      <main className="flex flex-col gap-5">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Tra thuốc và thực phẩm chức năng</h1>
          <p className="max-w-[80ch] text-sm text-muted-foreground">
            Công cụ tra ảnh và thông tin sản phẩm thu thập từ web, không thay thế bác sĩ hay dược sĩ.
          </p>
        </div>

        <div role="tablist" aria-label="Nhóm sản phẩm" onKeyDown={onTabKey} className="flex gap-1 border-b">
          {SECTIONS.map((item) => (
            <button
              key={item}
              id={`tab-${item}`}
              type="button"
              role="tab"
              aria-selected={section === item}
              aria-controls="section-panel"
              tabIndex={section === item ? 0 : -1}
              onClick={() => switchTo(item)}
              className={cn(
                "-mb-px min-h-11 border-b-2 px-3 text-sm font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand sm:px-4 sm:text-base",
                section === item ? "border-brand text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {SECTION_LABEL[item]}
              {facets && <span className="font-normal tabular-nums text-muted-foreground"> {facets[item].products}</span>}
            </button>
          ))}
        </div>

        <div id="section-panel" role="tabpanel" aria-labelledby={`tab-${section}`} className="flex flex-col gap-5">
          {section === "supplement" && (
            <p role="note" className="rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-sm">
              <strong>Thực phẩm chức năng không phải là thuốc</strong> và không thay thế thuốc chữa bệnh.
            </p>
          )}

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
              "flex flex-col gap-3 rounded-lg border border-panel-border bg-panel p-4",
              dragging && "border-dashed border-brand bg-brand-soft",
            )}
          >
            <form onSubmit={onSubmit} role="search" className="flex flex-col gap-2 sm:flex-row">
              <label htmlFor="drug-q" className="sr-only">
                Tìm trong mục {SECTION_LABEL[section]}
              </label>
              <input
                ref={input}
                id="drug-q"
                type="search"
                autoComplete="off"
                enterKeyHint="search"
                maxLength={300}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={section === "medicine" ? "Tên thuốc, hoặc “thuốc” + bệnh…" : "Tên hoặc mô tả sản phẩm…"}
                className="min-h-12 w-full min-w-0 rounded-md border bg-surface px-4 text-base outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-brand"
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
                  if (file) searchPhoto(file);
                }}
              />
              <Button
                type="button"
                variant="outline"
                size="lg"
                className="h-12 shrink-0 text-base focus-visible:ring-brand"
                onClick={() => fileInput.current?.click()}
                disabled={loading}
                title="Tìm bằng ảnh hộp (chọn tệp, kéo thả hoặc dán ảnh)"
              >
                Ảnh hộp
              </Button>
              <Button
                type="submit"
                variant="brand"
                size="lg"
                className="h-12 shrink-0 text-base font-semibold focus-visible:ring-brand"
                disabled={loading}
              >
                {loading ? "Đang tìm…" : "Tìm kiếm"}
              </Button>
            </form>
            {/* Shortcuts for a start: once there are results they would only push them down. */}
            {state.kind === "idle" && section === "medicine" && facets && facets.complaints.length > 0 && (
              <div className="flex flex-col gap-1.5">
                <p className="text-xs text-muted-foreground">
                  Công dụng có nhiều thuốc trong kho (số thuốc được gắn, chưa duyệt):
                </p>
                <ul className="flex flex-wrap gap-1.5">
                  {facets.complaints.map((item) => (
                    <li key={item.id}>
                      <button
                        type="button"
                        onClick={() => searchText(`thuốc ${item.label}`)}
                        className="min-h-11 rounded-full border bg-surface px-3 text-sm hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                      >
                        {item.label} <span className="tabular-nums text-muted-foreground">{item.products}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {facetError && (
            <div role="alert" className="rounded-lg border border-danger/40 bg-danger-soft p-4 text-sm">
              <p>Chưa tải được bộ lọc. {facetError}</p>
              <Button variant="outline" className="mt-2 h-11" onClick={() => setFacetTry((n) => n + 1)}>
                Thử lại
              </Button>
            </div>
          )}

          <div className="grid items-start gap-4 lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-6">
            <div className="flex flex-col gap-3">
              <Button
                variant="outline"
                className="h-11 self-start lg:hidden"
                aria-expanded={showFilters}
                aria-controls="drug-filters"
                onClick={() => setShowFilters((value) => !value)}
              >
                Bộ lọc{active > 0 && ` (${active})`}
              </Button>
              <aside id="drug-filters" aria-label="Bộ lọc" className={cn("flex-col gap-4 lg:flex", showFilters ? "flex" : "hidden")}>
                {facet && facet.groups.length > 1 && (
                  <FilterGroup
                    title="Nhóm"
                    options={facet.groups}
                    chosen={filters.groups}
                    onChange={(groups) => applyFilters({ ...filters, groups })}
                  />
                )}
                {facet && (
                  <FilterGroup
                    title="Dạng bào chế"
                    options={facet.forms}
                    chosen={filters.forms}
                    onChange={(forms) => applyFilters({ ...filters, forms })}
                  />
                )}
                {active > 0 && (
                  <Button variant="outline" className="h-11 self-start" onClick={() => applyFilters(NO_FILTERS)}>
                    Bỏ bộ lọc
                  </Button>
                )}
                {facet && (
                  <p className="text-xs text-muted-foreground">Nhóm và dạng do hệ thống phân loại, có thể sai.</p>
                )}
              </aside>
            </div>

            <section aria-live="polite" aria-busy={loading} className="flex min-w-0 flex-col gap-4">
              {state.kind === "idle" && (
                <p className="rounded-lg border border-dashed p-6 text-sm text-muted-foreground">
                  {section === "medicine"
                    ? "Gõ tên thuốc, hoặc “thuốc” kèm bệnh. Bạn cũng có thể kéo thả, dán hoặc chọn ảnh hộp thuốc."
                    : "Gõ tên hoặc mô tả sản phẩm. Bạn cũng có thể kéo thả, dán hoặc chọn ảnh hộp sản phẩm."}
                </p>
              )}
              {state.kind === "loading" && (
                <>
                  <div className="flex items-center gap-3">
                    {state.asked.kind === "image" && <QueryPhoto preview={state.asked.preview} />}
                    <p className="text-muted-foreground">
                      {state.asked.kind === "text" ? `Đang tìm “${state.asked.query}”…` : "Đang so ảnh của bạn…"}
                    </p>
                  </div>
                  <Skeleton />
                </>
              )}
              {state.kind === "error" && (
                <div role="alert" className="rounded-lg border border-danger/40 bg-danger-soft p-4">
                  <p className="font-semibold text-danger">Chưa tìm được</p>
                  <p className="mt-1 text-sm">{state.message}</p>
                  <Button
                    variant="outline"
                    className="mt-3 h-11"
                    onClick={() =>
                      asked.current
                        ? void run(asked.current, view.current.section, view.current.filters)
                        : fileInput.current?.click()
                    }
                  >
                    Thử lại
                  </Button>
                </div>
              )}
              {(state.kind === "done" || state.kind === "done-image") && state.data.drugs.length > 0 && <Legend />}
              {state.kind === "done" && (
                <TextResults data={state.data} onOpen={setOpen} onSearch={searchText} onSwitch={switchTo} />
              )}
              {state.kind === "done-image" && (
                <ImageResults data={state.data} preview={state.preview} onOpen={setOpen} onSwitch={switchTo} />
              )}
              {(state.kind === "done" || state.kind === "done-image") && (
                <p className="text-xs tabular-nums text-muted-foreground">
                  máy chủ {Math.round(state.data.timings.total ?? 0)} ms · trình duyệt {Math.round(state.ms)} ms
                </p>
              )}
            </section>
          </div>
        </div>
      </main>

      <DrugDetail
        drug={open}
        section={state.kind === "done" || state.kind === "done-image" ? state.data.section : section}
        fuzzyName={state.kind === "done" && state.data.fuzzy_name && open?.reason === "name"}
        onClose={() => setOpen(null)}
        onSearch={searchText}
      />
    </div>
  );
}

/** What the marks on the ingredient and purpose labels mean. */
function Legend() {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="Chú thích nhãn">
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="h-4 w-6 rounded border border-dashed border-muted-foreground/60" />
        chưa được người duyệt
      </li>
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="h-4 w-6 rounded border border-foreground/40" />
        đã được người duyệt
      </li>
      <li className="flex items-center gap-1.5">
        <span aria-hidden="true" className="h-4 w-6 rounded border border-brand bg-brand-soft" />
        khớp câu tìm
      </li>
    </ul>
  );
}

function FilterGroup({
  title,
  options,
  chosen,
  onChange,
}: {
  title: string;
  options: DrugFacet[];
  chosen: string[];
  onChange: (next: string[]) => void;
}) {
  return (
    <fieldset>
      <legend className="text-sm font-semibold">{title}</legend>
      <div className="mt-1 grid grid-cols-2 gap-x-3 sm:grid-cols-3 lg:grid-cols-1">
        {options.map((option) => (
          <label key={option.id} className="flex min-h-11 cursor-pointer items-center gap-2 text-sm lg:min-h-9">
            <input
              type="checkbox"
              checked={chosen.includes(option.id)}
              onChange={(event) =>
                onChange(event.target.checked ? [...chosen, option.id] : chosen.filter((id) => id !== option.id))
              }
              className="size-4 shrink-0 accent-[hsl(var(--brand))]"
            />
            <span className="min-w-0 flex-1">{option.label}</span>
            <span className="tabular-nums text-muted-foreground">{option.products}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Skeleton() {
  return (
    <ul className="grid gap-3 xl:grid-cols-2" aria-label="Đang tải kết quả">
      {Array.from({ length: 4 }, (_, index) => (
        <li key={index} className="flex gap-3 rounded-lg border bg-surface p-3">
          <div className="h-24 w-24 shrink-0 animate-pulse rounded-md bg-muted sm:h-32 sm:w-32" />
          <div className="flex-1 space-y-3 py-1">
            <div className="h-4 w-3/5 animate-pulse rounded bg-muted" />
            <div className="h-3 w-2/5 animate-pulse rounded bg-muted" />
            <div className="h-3 w-4/5 animate-pulse rounded bg-muted" />
          </div>
        </li>
      ))}
    </ul>
  );
}
