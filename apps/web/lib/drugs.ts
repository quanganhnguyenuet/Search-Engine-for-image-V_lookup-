import { authFetch } from "@/lib/api";
import { API_URL, type Without } from "@/lib/search";

// Types of /api/v1/drugs (services/api/src/visualseek_api/schemas/drugs.py).

/** Medicines and food supplements are searched apart: a supplement is not a medicine. */
export type Section = "medicine" | "supplement";

export const SECTIONS: Section[] = ["medicine", "supplement"];

export const SECTION_LABEL: Record<Section, string> = {
  medicine: "Thuốc",
  supplement: "Thực phẩm chức năng",
};

export type DrugValue = {
  id: string;
  label: string;
  source: string | null;
  /** A person checked this very relation. */
  reviewed: boolean;
  /** It is what the query asked for. */
  matched: boolean;
};

export type DrugImage = {
  asset_id: string;
  image_url: string;
  thumb_url?: string | null;
  detail_url?: string | null;
  full_url?: string | null;
  page_url: string | null;
  domain: string | null;
  description: string | null;
};

export type Reason = "name" | "purpose" | "ingredient" | "relation" | "without" | "form" | "content" | "image";

export type Audience = "children" | "pregnancy" | "lactation" | "elderly";

export const AUDIENCE_LABEL: Record<Audience, string> = {
  children: "trẻ em",
  pregnancy: "phụ nữ mang thai",
  lactation: "người đang cho con bú",
  elderly: "người cao tuổi",
};

/** Why a drug is set apart for the people a query names. No pharmacist has reviewed the table. */
export type DrugCaution = {
  rule: string;
  label: string;
  audience: Audience;
  reason: string;
  sources: { publisher: string; title: string; url: string }[];
};

/** The audiences the caution table covers; there is none for elderly people. */
export const CAUTION_AUDIENCES: Audience[] = ["children", "pregnancy", "lactation"];

export type DrugCard = {
  entity_id: string;
  name: string;
  group: string | null;
  group_label: string;
  /** A person checked the category, which decides the section. */
  group_reviewed: boolean;
  form: string | null;
  form_group: string;
  form_label: string;
  reason: Reason;
  ingredients: DrugValue[];
  purposes: DrugValue[];
  images: DrugImage[];
  /** A ranking score, or the image cosine for a search by photo. */
  score: number;
  /** For a query naming children, pregnancy or breastfeeding; absent from an older API. */
  cautions?: DrugCaution[];
};

export type DrugSearchResponse = {
  query: string;
  section: Section;
  drugs: DrugCard[];
  relation: string | null;
  matched: string[];
  /** Who the query asks for: the drugs flagged for them are set apart. Absent from an older API. */
  audience?: Audience[];
  /** The name in the query only resembles a product's. */
  fuzzy_name: boolean;
  outside_scope: string[];
  out_of_scope: boolean;
  no_target: boolean;
  clarification: { text: string; options: { entity_id: string; name: string }[] }[] | null;
  /** For "thuốc không chứa X"; absent from an older API. */
  without?: Without | null;
  timings: Record<string, number>;
};

export type DrugImageSearchResponse = {
  section: Section;
  drugs: DrugCard[];
  confident: boolean;
  best_cosine: number | null;
  weak_match: boolean;
  other_section: { section: Section; name: string; best_cosine: number } | null;
  timings: Record<string, number>;
};

export type DrugFacet = { id: string; label: string; products: number };

export type DrugFacets = Record<Section, { products: number; groups: DrugFacet[]; forms: DrugFacet[] }> & {
  complaints: DrugFacet[];
};

export type DrugFilters = { groups: string[]; forms: string[] };

export const NO_FILTERS: DrugFilters = { groups: [], forms: [] };

const ERRORS: Record<string, string> = {
  drugs_unavailable: "Máy chủ chưa nạp danh mục thuốc.",
  invalid_image: "Không đọc được ảnh này. Hãy dùng ảnh JPEG, PNG hoặc WebP, cạnh ngắn từ 32 px.",
  image_too_large: "Ảnh quá lớn. Hãy chọn ảnh dưới 10 MB.",
  image_search_unavailable: "Máy chủ chưa nạp vector ảnh nên chưa tìm bằng ảnh được.",
};

async function result<T>(response: Response): Promise<T> {
  // An API started before the drug routes existed answers 404 on them.
  if (response.status === 404) {
    throw new Error("API chưa có mục thuốc. Khởi động lại API để nạp phiên bản mới.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const code: string | undefined = body?.error?.code;
    throw new Error((code && ERRORS[code]) ?? body?.error?.message ?? `API trả về mã ${response.status}`);
  }
  return response.json();
}

export async function fetchDrugFacets(signal?: AbortSignal): Promise<DrugFacets> {
  return result(await authFetch(`${API_URL}/api/v1/drugs/facets`, { signal }));
}

export async function searchDrugs(
  query: string,
  section: Section,
  filters: DrugFilters,
  signal?: AbortSignal,
): Promise<DrugSearchResponse> {
  const response = await authFetch(`${API_URL}/api/v1/drugs/search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      query,
      section,
      groups: filters.groups.length ? filters.groups : null,
      forms: filters.forms.length ? filters.forms : null,
    }),
    signal,
  });
  return result(response);
}

export async function searchDrugImage(
  image: Blob,
  section: Section,
  filters: DrugFilters,
  signal?: AbortSignal,
): Promise<DrugImageSearchResponse> {
  const form = new FormData();
  form.append("file", image, image.type === "image/jpeg" ? "query.jpg" : "query");
  form.append("section", section);
  for (const group of filters.groups) form.append("groups", group);
  for (const item of filters.forms) form.append("forms", item);
  return result(await authFetch(`${API_URL}/api/v1/drugs/search/image`, { method: "POST", body: form, signal }));
}
