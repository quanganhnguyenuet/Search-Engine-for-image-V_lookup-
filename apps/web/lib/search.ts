import { authFetch } from "@/lib/api";

// Empty means same origin: the web server rewrites /api/v1 to the API (next.config.ts).
export const API_URL = (
  process.env.NEXT_PUBLIC_API_URL ??
  (process.env.NODE_ENV === "production" ? "" : "http://localhost:8000")
).replace(/\/$/, "");

/** A hit the catalogue files as a food supplement. The filing is the system's, often a model's, so
 * the page says whose classification it is. */
export const isSupplement = (hit: { categories?: string[] }) => hit.categories?.includes("drug.supplement") ?? false;

/** The API's small WebP copy of an image, for grids. The same URL without it is the original. */
export const thumbnailOf = (url: string) => `${url}?w=480`;

/** Medium 1200 px WebP copy for detail dialogs, avoiding multi-megabyte raw originals. */
export const detailOf = (url: string) => `${url}?w=1200`;

export type MediaUrls = {
  image_url: string;
  thumb_url?: string | null;
  detail_url?: string | null;
  full_url?: string | null;
};

export const resolveMediaUrl = (url: string) =>
  url.startsWith("http://") || url.startsWith("https://") ? url : `${API_URL}${url}`;

export const hitThumbUrl = (item: MediaUrls) =>
  item.thumb_url ? resolveMediaUrl(item.thumb_url) : thumbnailOf(`${API_URL}${item.image_url}`);

export const hitDetailUrl = (item: MediaUrls) =>
  item.detail_url ? resolveMediaUrl(item.detail_url) : detailOf(`${API_URL}${item.image_url}`);

export const hitFullUrl = (item: MediaUrls) =>
  item.full_url ? resolveMediaUrl(item.full_url) : `${API_URL}${item.image_url}`;

/** Exact cosines of the query against one image; absent when the API cannot compute them. */
export type Similarity = {
  /** bge-m3: query vs the description text that was embedded. */
  text: number;
  /** SigLIP2: query text vs the image itself. Null until asked for (fetchImageSimilarity) unless
   * the search itself needed it. */
  image: number | null;
};

export type SearchHit = {
  asset_id: string;
  score: number;
  scores: SearchScores;
  similarity?: Similarity | null;
  description?: string | null;
  page_url?: string | null;
  entity_ids: string[];
  entity_names: string[];
  brand_ids?: string[] | null;
  page_title?: string | null;
  domain?: string | null;
  categories?: string[];
  market_tiers?: string[];
  image_url: string;
  thumb_url?: string | null;
  detail_url?: string | null;
  full_url?: string | null;
};

type RankedScore = { rank: number; score: number };

export type SearchScores = {
  dense: RankedScore | null;
  sparse: RankedScore | null;
  graph_prefetch: RankedScore | null;
  graph: number | null;
  category: number | null;
  img: number | null;
  rrf: number;
};

type TraceNode = { id: string; label: string };

export type TraceEdge = {
  entity_id: string;
  source_entity_id: string;
  source: string | null;
  confidence: number | null;
  reviewed: boolean;
  evidence: { field: string; text: string }[];
};

const RELATION_LABEL: Record<string, string> = {
  MADE_BY: "cùng hãng",
  TREATS: "cùng công dụng",
  HAS_INGREDIENT: "cùng hoạt chất / thành phần",
  FITS: "lắp được cho cùng dòng xe",
  ORIGIN: "cùng vùng / xuất xứ",
  IS_A: "cùng loại",
};

/** Vietnamese name of a graph relation; an unknown one is shown as the API sent it. */
export function relationLabel(relation: string | null): string {
  if (!relation) return RELATION_LABEL.MADE_BY;
  return RELATION_LABEL[relation] ?? relation;
}

/** A query for medicine without a substance ("thuốc không chứa codein"). */
export type Without = {
  ingredients: string[];
  /** False: the condition could not be checked, so nothing is returned. */
  verified: boolean;
  /** Drugs left out because none of their ingredients is recorded. */
  unlisted: number;
};

/** What every list answering "không chứa" must say: it never proves a drug is free of it. */
export function withoutNotice(without: Without): { title: string; body: string } {
  const names = without.ingredients.join(", ");
  if (!without.verified) {
    return {
      title: "Không kiểm tra được điều kiện “không chứa” nên không trả kết quả",
      body: "Hệ thống chỉ kiểm tra được hoạt chất cụ thể, ví dụ “thuốc ho không chứa codein”. Nó không kiểm tra được nhóm chất (kháng sinh, penicillin), tá dược (đường, cồn), tên biệt dược hay phần câu chưa hiểu. Hãy hỏi bác sĩ hoặc dược sĩ.",
    };
  }
  const unlisted =
    without.unlisted > 0 ? ` ${without.unlisted} sản phẩm bị loại vì chưa có dữ liệu thành phần.` : "";
  return {
    title: `Chỉ là “không thấy ghi ${names}”, chưa phải xác nhận không chứa`,
    body: `Hệ thống loại sản phẩm có nhắc ${names} trong tên, dữ liệu thành phần hoặc mô tả ảnh. Dữ liệu chưa được dược sĩ duyệt, có thể thiếu hoặc sai, và không xét hết tên gọi khác của chất này.${unlisted} Hãy đọc thành phần trên hộp và hỏi bác sĩ hoặc dược sĩ trước khi dùng.`,
  };
}

export type SearchTrace = {
  version: 1;
  /** Absent from an older API. */
  without?: Without | null;
  relation: string | null;
  cue: string | null;
  mode: "shared_value" | "value_filter" | null;
  origins: TraceNode[];
  values: (TraceNode & {
    kind: string;
    origin_edges: TraceEdge[];
    target_edges: TraceEdge[];
  })[];
  targets: TraceNode[];
  excluded: TraceNode[];
  brand_filter: TraceNode | null;
  unsupported_cues: { relation: string; cue: string }[];
  negation: {
    cue: string;
    applied: boolean;
    reason: "no_targets" | "no_origin" | "not_searched" | null;
    /** Excluded items that matched no target. Absent when every item matched one. */
    unapplied?: string[];
  } | null;
  category: {
    source: "lexicon" | "knn" | "mixed" | null;
    categories: TraceNode[];
    matches: { text: string; category: string; support: number; share: number }[];
    tiers: string[];
    ignored_tiers: { tier: string; cue: string; reason: string }[];
    segments: { text: string; categories: string[]; tiers: string[] }[];
    groups: string[];
  } | null;
  status:
    | "clarification"
    | "out_of_scope"
    | "expanded"
    | "no_target"
    | "no_edge"
    | "no_origin"
    | "unsupported_relation"
    | "category"
    | "content";
  /** "not_requested": the branch ran, its per-image scores were not fetched (withBranchScores). */
  channels: Record<Exclude<keyof SearchScores, "rrf">, "ready" | "inactive" | "unavailable" | "not_requested">;
};

export type ClarificationOption = { entity_id: string; name: string };

export type SearchPlan = {
  seeds: string[];
  hops: number;
  anchors: string[];
  relation: boolean;
  negation: boolean;
  dense_seed: boolean;
  grouped: boolean;
  seed_names: string[];
};

/** The origin of the products a query asks about ("X xuất xứ ở đâu"), from the graph. */
export type OriginAnswer = {
  products: { id: string; label: string; origins: { id: string; label: string }[]; reviewed: boolean }[];
};

export type DrugRedirect = {
  audiences: ("children" | "pregnancy" | "lactation" | "elderly")[];
  query: string;
};

export type SearchResponse = {
  query: string;
  /** Absent from an older API. */
  origin_answer?: OriginAnswer | null;
  drug_redirect?: DrugRedirect | null;
  results: SearchHit[];
  out_of_scope: boolean;
  clarification: { text: string; options: ClarificationOption[] }[] | null;
  plan: SearchPlan;
  trace: SearchTrace;
  timings: Record<string, number>;
  graph_fingerprint: string;
};

/** A product the query image looks like. `score` ranks products; `best_cosine` is a cosine. */
export type ProductMatch = {
  entity_id: string;
  name: string;
  score: number;
  best_cosine: number;
  images: number;
  asset_id: string;
  image_url: string;
  thumb_url?: string | null;
  detail_url?: string | null;
  full_url?: string | null;
};

/** Search by image: hit scores are SigLIP2 image-to-image cosines (`scores.img`). */
export type ImageSearchResponse = {
  mode: "image";
  source: "upload" | "similar";
  source_asset_id: string | null;
  results: SearchHit[];
  products: ProductMatch[];
  /** The best product clearly leads, so its images fill the page. */
  confident: boolean;
  margin: number | null;
  best_cosine: number | null;
  /** Nothing in the collection looks much like the query. */
  weak_match: boolean;
  timings: Record<string, number>;
};

export type ComposedHit = SearchHit & {
  /** The image shows a product the words name. */
  named: boolean;
};

/** Search by image and words: `scores.img` is the cosine to the query picture, `similarity` the
 * cosines of the words, `score` the fused value the page is ordered by. */
export type ComposedSearchResponse = Pick<
  ImageSearchResponse,
  "products" | "confident" | "margin" | "best_cosine" | "weak_match" | "timings"
> & {
  mode: "composed";
  query: string;
  results: ComposedHit[];
  /** Products, brands and graph values the words point at. */
  named: { id: string; label: string }[];
  named_products: number;
  excluded_products: number;
  without: Without | null;
};

export type AnySearchResponse = SearchResponse | ImageSearchResponse | ComposedSearchResponse;

export const isImageResponse = (data: AnySearchResponse): data is ImageSearchResponse =>
  (data as ImageSearchResponse).mode === "image";

export const isComposedResponse = (data: AnySearchResponse): data is ComposedSearchResponse =>
  (data as ComposedSearchResponse).mode === "composed";

const IMAGE_ERRORS: Record<string, string> = {
  empty_query: "Hãy gõ vài chữ về ảnh, hoặc tìm chỉ bằng ảnh.",
  invalid_image: "Không đọc được ảnh này. Hãy dùng ảnh JPEG, PNG hoặc WebP, cạnh ngắn từ 32 px.",
  image_too_large: "Ảnh quá lớn. Hãy chọn ảnh dưới 10 MB.",
  image_search_unavailable: "Máy chủ chưa nạp vector ảnh nên chưa tìm bằng ảnh được.",
  not_found: "Ảnh này không còn trong kho tìm kiếm.",
};

async function imageResult<T = ImageSearchResponse>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const code: string | undefined = body?.error?.code;
    throw new Error((code && IMAGE_ERRORS[code]) ?? body?.error?.message ?? `API trả về mã ${response.status}`);
  }
  return response.json();
}

/** The model sees 224 × 224 pixels: a 512 px JPEG keeps the result and cuts the upload to tens of KB. */
const UPLOAD_SIDE = 512;

/** The image as the page sends it: rotated per EXIF, longest side at most 512 px, JPEG. A format the
 * browser cannot decode (e.g. HEIC) is sent as it is, and the API answers whether it can read it. */
export async function shrinkImage(file: Blob): Promise<Blob> {
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    return file;
  }
  const scale = Math.min(1, UPLOAD_SIDE / Math.max(bitmap.width, bitmap.height));
  if (scale === 1 && file.size < 300_000 && /^image\/(jpeg|png|webp)$/.test(file.type)) {
    bitmap.close();
    return file;
  }
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d");
  if (!context) {
    bitmap.close();
    return file;
  }
  context.imageSmoothingQuality = "high";
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
  return blob ?? file;
}

function imageForm(image: Blob): FormData {
  const form = new FormData();
  form.append("file", image, image.type === "image/jpeg" ? "query.jpg" : "query");
  return form;
}

export async function searchImage(image: Blob, signal?: AbortSignal): Promise<ImageSearchResponse> {
  const body = imageForm(image);
  const response = await authFetch(`${API_URL}/api/v1/search/image`, { method: "POST", body, signal });
  return imageResult(response);
}

export async function searchComposed(image: Blob, query: string, signal?: AbortSignal): Promise<ComposedSearchResponse> {
  const body = imageForm(image);
  body.append("query", query);
  const response = await authFetch(`${API_URL}/api/v1/search/composed`, { method: "POST", body, signal });
  return imageResult<ComposedSearchResponse>(response);
}

export async function searchSimilar(assetId: string, signal?: AbortSignal): Promise<ImageSearchResponse> {
  const response = await authFetch(`${API_URL}/api/v1/search/similar/${encodeURIComponent(assetId)}`, { signal });
  return imageResult(response);
}

export async function searchText(
  query: string,
  signal?: AbortSignal,
  /** Also replays each retrieval branch for the technical trace: slower, same results. */
  withBranchScores = false,
): Promise<SearchResponse> {
  const response = await authFetch(`${API_URL}/api/v1/search/text`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(withBranchScores ? { query, branch_scores: true } : { query }),
    signal,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.error?.message ?? `API trả về mã ${response.status}`);
  }
  return response.json();
}

/** SigLIP2 cosines of the query against some results; a search leaves them out. */
export async function fetchImageSimilarity(
  query: string,
  assetIds: string[],
  signal?: AbortSignal,
): Promise<Record<string, number | null>> {
  const response = await authFetch(`${API_URL}/api/v1/search/similarity`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, asset_ids: assetIds }),
    signal,
  });
  if (!response.ok) throw new Error(`API trả về mã ${response.status}`);
  return (await response.json()).image;
}

/** ``data`` with the branch scores of a repeat of the same search, matched by image: the
 * results on the page stay as they are. */
export function withBranchScores(data: SearchResponse, traced: SearchResponse | null): SearchResponse {
  const scores = new Map(traced?.results.map((hit) => [hit.asset_id, hit.scores]));
  const channels = { ...data.trace.channels };
  for (const name of ["dense", "sparse", "graph_prefetch"] as const) {
    if (channels[name] === "not_requested") channels[name] = traced ? traced.trace.channels[name] : "unavailable";
  }
  return {
    ...data,
    trace: { ...data.trace, channels },
    results: data.results.map((hit) => {
      const found = scores.get(hit.asset_id);
      return found
        ? { ...hit, scores: { ...hit.scores, dense: found.dense, sparse: found.sparse, graph_prefetch: found.graph_prefetch } }
        : hit;
    }),
  };
}
