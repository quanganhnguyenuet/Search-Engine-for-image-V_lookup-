import { authFetch } from "@/lib/api";
import type { NodeType } from "@/lib/graph";
import { API_URL } from "@/lib/search";

// Types of /api/v1/graph/{overview,explore,find} (application/graph_explore.py).

export type ExploreKind = NodeType | "root" | "group";

export type ExploreNode = {
  id: string;
  kind: ExploreKind;
  label: string;
  /** Nodes below it, not counting the one it was reached from. */
  children: number;
  /** The relation to the node it hangs below. */
  rel: string | null;
  reviewed: boolean | null;
  detail: string | null;
  /** Image asset id of a product. */
  thumb: string | null;
};

export type ExplorePage = {
  node: ExploreNode;
  children: ExploreNode[];
  total: number;
  offset: number;
  next: number | null;
};

export type GraphOverviewSize = {
  products: number;
  uncategorised: number;
  top_categories: number;
  values: Record<string, number>;
  relations: Record<string, number>;
};

export type ExploreView = "category" | "brand" | "purpose" | "ingredient" | "model" | "place";

export const PAGE_SIZE = 20;

async function call<T>(path: string, params: Record<string, string>, signal?: AbortSignal): Promise<T> {
  const query = new URLSearchParams(params).toString();
  let response: Response;
  try {
    response = await authFetch(`${API_URL}/api/v1/graph/${path}${query ? `?${query}` : ""}`, { signal });
  } catch (error) {
    if (error instanceof TypeError) throw new Error(`Chưa kết nối được máy chủ (${API_URL}).`);
    throw error;
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { error?: { code?: string } } | null;
    if (response.status === 404 && body?.error?.code !== "not_found") {
      throw new Error("Máy chủ đang chạy bản cũ, chưa có đồ thị tổng quan. Khởi động lại API rồi thử lại.");
    }
    if (response.status === 404) throw new Error("Nút này không còn trong đồ thị. Hãy tải lại trang.");
    if (response.status === 503) throw new Error("Máy chủ tìm kiếm chưa nạp dữ liệu.");
    throw new Error(`Máy chủ báo lỗi (${response.status}).`);
  }
  return (await response.json()) as T;
}

export const explore = {
  overview: (signal?: AbortSignal) => call<GraphOverviewSize>("overview", {}, signal),
  find: (q: string, signal?: AbortSignal) => call<ExploreNode[]>("find", { q, limit: "12" }, signal),
  children: (
    id: string,
    view: ExploreView,
    options: { offset?: number; query?: string; exclude?: string; limit?: number } = {},
    signal?: AbortSignal,
  ) => {
    const params: Record<string, string> = {
      id,
      view,
      offset: String(options.offset ?? 0),
      limit: String(options.limit ?? PAGE_SIZE),
    };
    if (options.query) params.q = options.query;
    if (options.exclude) params.exclude = options.exclude;
    return call<ExplorePage>("explore", params, signal);
  },
};
