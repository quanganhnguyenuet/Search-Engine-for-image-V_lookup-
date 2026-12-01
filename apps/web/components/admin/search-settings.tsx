"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { ErrorBox } from "@/components/admin/admin-shell";
import { inputClass } from "@/components/admin/fields";
import { Button } from "@/components/ui/button";
import {
  admin,
  formatTime,
  type PreviewBranchScore,
  type SearchPreviewResult,
  type SearchSettingsGroup,
  type SearchSettingsPatch,
  type SearchSettingsState,
  type SearchSettingsValues,
  thumbUrl,
} from "@/lib/admin";
import { cn } from "@/lib/utils";

type FieldMeta = {
  key: string;
  label: string;
  help: string;
  kind: "int" | "float" | "bool";
  min?: number;
  max?: number;
  step?: number;
  sensitive?: boolean;
};

type SectionMeta = {
  title: string;
  description?: string;
  fields: FieldMeta[];
};

const TABS: { id: SearchSettingsGroup; label: string; subtitle: string }[] = [
  { id: "text", label: "Văn bản & Đồ thị", subtitle: "Luồng tìm kiếm chính bằng từ khóa (S1 → S3)" },
  { id: "fusion", label: "Hợp nhất S4", subtitle: "Kết hợp BGE-M3 văn bản + SigLIP2 hình ảnh" },
  { id: "image", label: "Tìm bằng ảnh", subtitle: "Xếp hạng ảnh tải lên & tìm ảnh tương tự" },
  { id: "composed", label: "Ảnh + Chữ", subtitle: "Tìm bằng ảnh kèm mô tả bổ sung" },
];

const SECTIONS: Record<SearchSettingsGroup, SectionMeta[]> = {
  text: [
    {
      title: "Số lượng & ngưỡng lọc",
      description: "Kiểm soát số lượng kết quả trả về và độ chặt khi chặn truy vấn ngoài phạm vi.",
      fields: [
        { key: "top_k", label: "Số kết quả hiển thị (top_k)", help: "Số ảnh tối đa trả về trên một lần tìm kiếm.", kind: "int", min: 1, max: 50, step: 1 },
        { key: "depth", label: "Độ sâu ứng viên Qdrant (depth)", help: "Số ứng viên lấy từ mỗi kênh Qdrant trước khi hợp nhất RRF.", kind: "int", min: 20, max: 500, step: 10 },
        { key: "out_of_scope_max", label: "Ngưỡng chặn ngoài phạm vi", help: "Điểm dense thấp hơn mức này sẽ báo không tìm thấy. Tăng → lọc chặt hơn.", kind: "float", min: 0.2, max: 0.8, step: 0.01, sensitive: true },
        { key: "dense_seed_min", label: "Ngưỡng nhận diện sản phẩm bằng vector", help: "Độ tương đồng tối thiểu để tự đoán sản phẩm khi không khớp tên trực tiếp.", kind: "float", min: 0.5, max: 0.98, step: 0.01 },
        { key: "dense_seed_margin", label: "Khoảng cách tối thiểu giữa top 1 và top 2", help: "Độ chênh lệch tối thiểu để xác nhận một sản phẩm vượt trội hơn phần còn lại.", kind: "float", min: 0.0, max: 0.2, step: 0.005 },
      ],
    },
    {
      title: "Trọng số xếp hạng đồ thị & danh mục",
      description: "Điều chỉnh mức điểm cộng cho sản phẩm khớp trực tiếp, qua đồ thị quan hệ hoặc đúng loại hàng.",
      fields: [
        { key: "w_seed", label: "Trọng số sản phẩm gọi tên trực tiếp", help: "Điểm cộng cho ảnh thuộc sản phẩm được nhắc tên rõ trong truy vấn.", kind: "float", min: 0, max: 5, step: 0.1 },
        { key: "w_dense_seed", label: "Trọng số sản phẩm đoán bằng vector", help: "Điểm cộng khi sản phẩm được nhận diện qua dense embedding.", kind: "float", min: 0, max: 5, step: 0.1 },
        { key: "w_hop", label: "Trọng số sản phẩm mở rộng qua đồ thị", help: "Điểm cộng cho sản phẩm liên quan (cùng hãng, cùng công dụng, phụ kiện...).", kind: "float", min: 0, max: 5, step: 0.1 },
        { key: "w_anchor", label: "Trọng số neo quan hệ (anchor)", help: "Ưu tiên sản phẩm đích trong các truy vấn đa bước hoặc phủ định.", kind: "float", min: 0, max: 5, step: 0.1 },
        { key: "w_category", label: "Trọng số khớp loại hàng", help: "Điểm cộng ưu tiên ảnh đúng danh mục đã phân loại.", kind: "float", min: 0, max: 2, step: 0.05 },
        { key: "w_tier", label: "Trọng số phân khúc thời trang", help: "Điểm cộng cho phân khúc (hàng hiệu, phổ thông...) khi truy vấn có nhắc.", kind: "float", min: 0, max: 2, step: 0.05 },
      ],
    },
    {
      title: "Công tắc nhánh xử lý",
      description: "Bật hoặc tắt nhanh từng thành phần của luồng tìm kiếm.",
      fields: [
        { key: "visual_fusion", label: "Bật hợp nhất hình ảnh S4 (SigLIP2)", help: "Xếp hạng lại truy vấn mô tả/danh mục bằng cả văn bản lẫn đặc trưng hình ảnh.", kind: "bool" },
        { key: "graph_prefetch", label: "Kênh ưu tiên tập đích đồ thị", help: "Chạy thêm nhánh Qdrant lọc theo tập sản phẩm mà đồ thị xác định.", kind: "bool" },
        { key: "group_prefetch", label: "Kênh lọc theo từng nhóm danh mục", help: "Tách nhánh tìm riêng khi câu hỏi chứa từ 2 nhóm loại hàng trở lên.", kind: "bool" },
        { key: "category_prefetch", label: "Kênh lọc cứng theo danh mục", help: "Tăng độ chính xác danh mục nhưng có thể giảm độ đa dạng ở câu mô tả.", kind: "bool" },
        { key: "type_filter", label: "Lọc loại sản phẩm trong truy vấn hãng", help: "Ví dụ “giày Nike” chỉ giữ sản phẩm loại giày của hãng Nike.", kind: "bool" },
        { key: "type_expand", label: "Mở rộng loại sản phẩm sang danh mục cha", help: "Tắt mặc định để tránh kéo nhầm sản phẩm khác loại trong cùng danh mục.", kind: "bool" },
        { key: "fill_related_only", label: "Chỉ điền kết quả liên quan khi đã có đích", help: "Tránh chèn ảnh không liên quan chỉ để lấp đầy đủ top_k.", kind: "bool" },
        { key: "condition_search", label: "Tìm thuốc theo bệnh/triệu chứng", help: "Dùng quan hệ TREATS trong đồ thị khi người dùng hỏi “thuốc đau dạ dày”.", kind: "bool" },
        { key: "condition_min_targets", label: "Số thuốc tối thiểu để kích hoạt tìm theo bệnh", help: "Ít hơn số này hệ thống sẽ chuyển về tìm kiếm nội dung thông thường.", kind: "int", min: 1, max: 20, step: 1 },
        { key: "condition_supplements", label: "Gồm cả thực phẩm chức năng trong “thuốc <bệnh>”", help: "Mặc định tắt để tách bạch thuốc điều trị với thực phẩm chức năng.", kind: "bool" },
      ],
    },
  ],
  fusion: [
    {
      title: "Tham số hợp nhất BGE-M3 + SigLIP2",
      description: "Dùng khi luồng tìm văn bản đi qua nhánh S4 Visual Fusion (đã được hiệu chỉnh trên tập eval).",
      fields: [
        { key: "text_candidates", label: "Số ứng viên từ kênh văn bản", help: "Số lượng ảnh top từ Qdrant đưa vào vòng xếp hạng lại S4.", kind: "int", min: 10, max: 300, step: 5 },
        { key: "img_candidates", label: "Số ứng viên từ kênh hình ảnh SigLIP2", help: "Số lượng ảnh bổ sung trực tiếp từ không gian vector ảnh.", kind: "int", min: 5, max: 200, step: 5 },
        { key: "alpha_attribute", label: "Tỷ trọng văn bản (truy vấn có màu/chất liệu)", help: "0.0 = hoàn toàn theo ảnh SigLIP2, 1.0 = hoàn toàn theo mô tả BGE-M3.", kind: "float", min: 0, max: 1, step: 0.05, sensitive: true },
        { key: "alpha_plain", label: "Tỷ trọng văn bản (truy vấn mô tả thường)", help: "0.0 = ưu tiên khớp thị giác, 1.0 = ưu tiên khớp văn bản.", kind: "float", min: 0, max: 1, step: 0.05, sensitive: true },
      ],
    },
  ],
  image: [
    {
      title: "Số lượng & gom nhóm theo sản phẩm",
      description: "Điều chỉnh cách gom nhiều góc chụp của cùng một sản phẩm khi tìm bằng ảnh.",
      fields: [
        { key: "top_k", label: "Số ảnh trả về (top_k)", help: "Số kết quả tối đa khi tìm bằng ảnh tải lên.", kind: "int", min: 1, max: 50, step: 1 },
        { key: "depth", label: "Số ảnh ứng viên xét trước khi gom", help: "Đủ rộng để gom nhiều sản phẩm có nhiều góc chụp.", kind: "int", min: 20, max: 500, step: 10 },
        { key: "group_by_product", label: "Gom kết quả theo sản phẩm", help: "Tránh 1 sản phẩm chiếm hết trang kết quả hoặc xếp hạng theo cụm sản phẩm.", kind: "bool" },
        { key: "group_images", label: "Số ảnh tốt nhất tính điểm sản phẩm", help: "Điểm sản phẩm = cosine cao nhất + 0.5 × trung bình N ảnh tốt nhất.", kind: "int", min: 1, max: 10, step: 1 },
        { key: "products", label: "Số sản phẩm tóm tắt hiển thị", help: "Số thẻ sản phẩm gợi ý ở phần đầu kết quả tìm bằng ảnh.", kind: "int", min: 1, max: 20, step: 1 },
        { key: "lead_slots", label: "Số ảnh cho sản phẩm dẫn đầu (khi chắc chắn)", help: "Khi sản phẩm top 1 bỏ xa top 2, ưu tiên hiển thị số ảnh này.", kind: "int", min: 1, max: 20, step: 1 },
        { key: "other_slots", label: "Số ảnh tối đa cho mỗi sản phẩm khác", help: "Giới hạn số ảnh mỗi sản phẩm còn lại để tăng độ đa dạng.", kind: "int", min: 1, max: 10, step: 1 },
      ],
    },
    {
      title: "Ngưỡng tự tin & khử ảnh trùng lặp",
      fields: [
        { key: "confident_margin", label: "Biên độ tự tin của sản phẩm top 1", help: "Khoảng cách điểm tối thiểu so với sản phẩm thứ 2 để coi là khớp chắc chắn.", kind: "float", min: 0, max: 0.2, step: 0.005 },
        { key: "weak_match", label: "Ngưỡng cảnh báo khớp yếu", help: "Dưới độ tương đồng cosine này hệ thống hiện gợi ý ảnh khớp yếu.", kind: "float", min: 0.4, max: 0.95, step: 0.01, sensitive: true },
        { key: "similar_copy", label: "Ngưỡng ẩn bản sao trùng lặp (Tìm tương tự)", help: "Ảnh có cosine lớn hơn ngưỡng này bị coi là bản copy của ảnh gốc và được ẩn đi.", kind: "float", min: 0.8, max: 1.0, step: 0.005 },
      ],
    },
  ],
  composed: [
    {
      title: "Kết hợp Ảnh + Chữ (Composed Search)",
      description: "Cân bằng giữa ảnh đầu vào và mô tả chữ đi kèm (ví dụ: ảnh áo + chữ “màu đen”).",
      fields: [
        { key: "text_weight", label: "Trọng số phần chữ so với ảnh", help: "Tính theo độ lệch chuẩn cosine ảnh. Tăng → ưu tiên yêu cầu bằng chữ hơn.", kind: "float", min: 0, max: 3, step: 0.1 },
        { key: "clip_share", label: "Tỷ trọng SigLIP2 trong tín hiệu chữ", help: "Phần còn lại (1 − clip_share) dùng điểm mô tả BGE-M3.", kind: "float", min: 0, max: 1, step: 0.05 },
        { key: "target_bonus", label: "Điểm cộng cho sản phẩm gọi tên", help: "Ưu tiên sản phẩm/hãng được nhắc đích danh trong phần chữ đi kèm.", kind: "float", min: 0, max: 3, step: 0.1 },
      ],
    },
  ],
};

const PRESETS: { id: string; label: string; description: string; patch: SearchSettingsPatch }[] = [
  {
    id: "precision",
    label: "Ưu tiên độ chính xác",
    description: "Lọc chặt ngoài phạm vi, ưu tiên sản phẩm đích và khớp danh mục.",
    patch: {
      text: { out_of_scope_max: 0.54, fill_related_only: true, type_filter: true, w_category: 0.3 },
      image: { weak_match: 0.8, confident_margin: 0.02 },
    },
  },
  {
    id: "recall",
    label: "Ưu tiên độ phủ (nhiều kết quả)",
    description: "Nới ngưỡng ngoài phạm vi, tăng ứng viên và cho phép điền thêm kết quả.",
    patch: {
      text: { out_of_scope_max: 0.4, depth: 150, fill_related_only: false, w_hop: 0.7 },
      image: { weak_match: 0.68, depth: 300 },
    },
  },
];

const SAMPLE_QUERIES = ["chuột không dây", "thuốc giảm đau", "Shimano", "bàn xếp dã ngoại"];

function cloneValues(values: SearchSettingsValues): SearchSettingsValues {
  return {
    text: { ...values.text },
    fusion: { ...values.fusion },
    image: { ...values.image },
    composed: { ...values.composed },
  };
}

function diffPatch(base: SearchSettingsValues, next: SearchSettingsValues): SearchSettingsPatch {
  const patch: SearchSettingsPatch = {};
  for (const group of ["text", "fusion", "image", "composed"] as const) {
    const changed: Record<string, number | boolean> = {};
    const baseGroup = base[group] as Record<string, number | boolean>;
    const nextGroup = next[group] as Record<string, number | boolean>;
    for (const key of Object.keys(baseGroup)) {
      if (baseGroup[key] !== nextGroup[key]) changed[key] = nextGroup[key];
    }
    if (Object.keys(changed).length > 0) {
      (patch as Record<string, Record<string, number | boolean>>)[group] = changed;
    }
  }
  return patch;
}

function countPatchFields(patch: SearchSettingsPatch): number {
  return Object.values(patch).reduce((sum, group) => sum + (group ? Object.keys(group).length : 0), 0);
}

export function SearchSettingsScreen() {
  const [state, setState] = useState<SearchSettingsState | null>(null);
  const [draft, setDraft] = useState<SearchSettingsValues | null>(null);
  const [tab, setTab] = useState<SearchSettingsGroup>("text");
  const [note, setNote] = useState("");
  const [loadError, setLoadError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [savedBanner, setSavedBanner] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setLoadError("");
    admin.searchSettings().then(
      (data) => {
        setState(data);
        setDraft(cloneValues(data.current));
      },
      (error: Error) => setLoadError(error.message),
    );
  }, []);

  useEffect(load, [load]);

  const pendingPatch = useMemo(
    () => (state && draft ? diffPatch(state.current, draft) : {}),
    [state, draft],
  );
  const pendingCount = useMemo(() => countPatchFields(pendingPatch), [pendingPatch]);

  const overrideCounts = useMemo(() => {
    const counts: Record<SearchSettingsGroup, number> = { text: 0, fusion: 0, image: 0, composed: 0 };
    if (!state || !draft) return counts;
    for (const group of ["text", "fusion", "image", "composed"] as const) {
      const def = state.defaults[group] as Record<string, number | boolean>;
      const cur = draft[group] as Record<string, number | boolean>;
      counts[group] = Object.keys(def).filter((k) => def[k] !== cur[k]).length;
    }
    return counts;
  }, [state, draft]);

  const setField = (group: SearchSettingsGroup, key: string, value: number | boolean) => {
    setSavedBanner("");
    setSaveError("");
    setDraft((prev) => {
      if (!prev) return prev;
      return { ...prev, [group]: { ...prev[group], [key]: value } };
    });
  };

  const applyPreset = (patch: SearchSettingsPatch) => {
    if (!state) return;
    setSavedBanner("");
    setSaveError("");
    setDraft((prev) => {
      if (!prev) return prev;
      const next = cloneValues(prev);
      for (const group of ["text", "fusion", "image", "composed"] as const) {
        if (patch[group]) Object.assign(next[group], patch[group]);
      }
      return next;
    });
  };

  const save = async () => {
    if (!pendingCount || busy) return;
    setBusy(true);
    setSaveError("");
    setSavedBanner("");
    try {
      const next = await admin.updateSearchSettings(pendingPatch, note);
      setState(next);
      setDraft(cloneValues(next.current));
      setNote("");
      setSavedBanner("Đã lưu và áp dụng ngay vào luồng tìm kiếm.");
    } catch (error) {
      setSaveError((error as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const resetGroup = async (group: SearchSettingsGroup | null) => {
    if (busy) return;
    setBusy(true);
    setSaveError("");
    setSavedBanner("");
    try {
      const next = await admin.resetSearchSettings(group);
      setState(next);
      setDraft(cloneValues(next.current));
      setSavedBanner(
        group
          ? `Đã khôi phục mặc định cho nhóm "${TABS.find((t) => t.id === group)?.label}".`
          : "Đã khôi phục toàn bộ tham số về mặc định đã hiệu chỉnh.",
      );
    } catch (error) {
      setSaveError((error as Error).message);
    } finally {
      setBusy(false);
    }
  };

  if (loadError) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-bold tracking-tight sm:text-2xl">Cài đặt tham số tìm kiếm</h1>
        <ErrorBox message={loadError} onRetry={load} />
      </div>
    );
  }

  if (!state || !draft) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-bold tracking-tight sm:text-2xl">Cài đặt tham số tìm kiếm</h1>
        <div role="status" aria-label="Đang tải cấu hình tìm kiếm" className="h-96 animate-pulse rounded-lg bg-muted" />
      </div>
    );
  }

  const totalOverrides = Object.values(overrideCounts).reduce((a, b) => a + b, 0);
  const currentTabMeta = TABS.find((t) => t.id === tab)!;

  return (
    <div className="space-y-4 pb-24 lg:pb-6">
      {/* Compact top bar */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border bg-surface px-4 py-3 text-sm">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-lg font-bold tracking-tight">Cài đặt tham số tìm kiếm</h1>
            {totalOverrides > 0 ? (
              <span className="rounded bg-warn-soft px-2 py-0.5 text-xs font-semibold text-warn">
                {totalOverrides} tham số đang khác mặc định
              </span>
            ) : (
              <span className="rounded bg-brand-soft px-2 py-0.5 text-xs font-semibold text-brand">
                Đang dùng mặc định đã hiệu chỉnh
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Thay đổi có hiệu lực ngay sau khi lưu, không cần khởi động lại máy chủ.
            {state.updated_at && (
              <>
                {" "}
                · Cập nhật gần nhất: {formatTime(state.updated_at)}
                {state.updated_by?.email ? ` (${state.updated_by.email})` : ""}
              </>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {PRESETS.map((preset) => (
            <Button
              key={preset.id}
              variant="outline"
              className="h-9 px-3 text-xs"
              title={preset.description}
              disabled={busy}
              onClick={() => applyPreset(preset.patch)}
            >
              {preset.label}
            </Button>
          ))}
          <Button
            variant="outline"
            className="h-9 px-3 text-xs"
            disabled={busy || (totalOverrides === 0 && pendingCount === 0)}
            onClick={() => void resetGroup(null)}
          >
            Khôi phục tất cả
          </Button>
        </div>
      </div>

      {savedBanner && (
        <div role="status" className="flex items-center justify-between gap-3 rounded-md border border-brand/40 bg-brand-soft px-3.5 py-2 text-sm">
          <p className="font-medium text-brand">{savedBanner}</p>
          <Button variant="outline" className="h-8 px-3 text-xs" onClick={() => setSavedBanner("")}>
            Đóng
          </Button>
        </div>
      )}
      {saveError && <ErrorBox message={saveError} />}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_26rem]">
        {/* Left: Tabs + parameter sections */}
        <div className="min-w-0 space-y-4">
          <div role="tablist" aria-label="Nhóm tham số tìm kiếm" className="flex gap-1.5 overflow-x-auto pb-0.5">
            {TABS.map((item) => {
              const active = tab === item.id;
              const modified = overrideCounts[item.id];
              return (
                <button
                  key={item.id}
                  role="tab"
                  type="button"
                  aria-selected={active}
                  onClick={() => setTab(item.id)}
                  className={cn(
                    "inline-flex min-h-10 shrink-0 items-center gap-2 rounded-md border px-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                    active
                      ? "border-brand bg-brand-soft text-foreground"
                      : "bg-surface text-muted-foreground hover:bg-muted hover:text-foreground",
                  )}
                >
                  {item.label}
                  {modified > 0 && (
                    <span className="rounded bg-warn-soft px-1.5 py-0.5 text-[11px] font-semibold tabular-nums text-warn">
                      {modified}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
            <p className="text-sm text-muted-foreground">{currentTabMeta.subtitle}</p>
            <Button
              variant="outline"
              className="h-8 px-2.5 text-xs"
              disabled={busy || overrideCounts[tab] === 0}
              onClick={() => void resetGroup(tab)}
            >
              Khôi phục mặc định nhóm này
            </Button>
          </div>

          {SECTIONS[tab].map((section) => (
            <section key={section.title} className="rounded-lg border bg-surface p-4">
              <div className="mb-3 border-b pb-2.5">
                <h2 className="text-base font-semibold">{section.title}</h2>
                {section.description && <p className="mt-0.5 text-xs text-muted-foreground">{section.description}</p>}
              </div>
              <div className="divide-y">
                {section.fields.map((field) => {
                  const defaultVal = (state.defaults[tab] as Record<string, number | boolean>)[field.key];
                  const savedVal = (state.current[tab] as Record<string, number | boolean>)[field.key];
                  const value = (draft[tab] as Record<string, number | boolean>)[field.key];
                  const isOverridden = value !== defaultVal;
                  const isDirty = value !== savedVal;
                  return (
                    <div key={field.key} className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <label htmlFor={`setting-${tab}-${field.key}`} className="text-sm font-medium">
                            {field.label}
                          </label>
                          <code className="rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">{field.key}</code>
                          {isDirty && (
                            <span className="rounded bg-brand-soft px-1.5 py-0.5 text-[11px] font-semibold text-brand">
                              Chưa lưu
                            </span>
                          )}
                          {!isDirty && isOverridden && (
                            <span className="rounded bg-warn-soft px-1.5 py-0.5 text-[11px] font-semibold text-warn">
                              Đã sửa
                            </span>
                          )}
                          {field.sensitive && (
                            <span className="rounded border px-1.5 py-0.5 text-[11px] text-muted-foreground" title="Tham số đã hiệu chỉnh theo bộ eval — nên thử nghiệm trước khi lưu">
                              Nhạy cảm
                            </span>
                          )}
                        </div>
                        <p className="mt-0.5 text-xs text-muted-foreground">{field.help}</p>
                      </div>

                      <div className="flex shrink-0 items-center gap-2">
                        {field.kind === "bool" ? (
                          <button
                            id={`setting-${tab}-${field.key}`}
                            type="button"
                            role="switch"
                            aria-checked={Boolean(value)}
                            onClick={() => setField(tab, field.key, !value)}
                            className={cn(
                              "relative inline-flex h-7 w-12 shrink-0 cursor-pointer items-center rounded-full border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                              value ? "border-brand bg-brand" : "border-border bg-muted",
                            )}
                          >
                            <span
                              className={cn(
                                "pointer-events-none block size-5 rounded-full bg-white shadow transition-transform",
                                value ? "translate-x-6" : "translate-x-1",
                              )}
                            />
                          </button>
                        ) : (
                          <>
                            <input
                              type="range"
                              aria-label={field.label}
                              min={field.min}
                              max={field.max}
                              step={field.step}
                              value={Number(value)}
                              onChange={(event) =>
                                setField(
                                  tab,
                                  field.key,
                                  field.kind === "int" ? parseInt(event.target.value, 10) : parseFloat(event.target.value),
                                )
                              }
                              className="w-28 accent-brand sm:w-32"
                            />
                            <input
                              id={`setting-${tab}-${field.key}`}
                              type="number"
                              min={field.min}
                              max={field.max}
                              step={field.step}
                              value={Number(value)}
                              onChange={(event) => {
                                const parsed =
                                  field.kind === "int" ? parseInt(event.target.value, 10) : parseFloat(event.target.value);
                                if (!Number.isNaN(parsed)) setField(tab, field.key, parsed);
                              }}
                              className={cn(inputClass, "h-9 w-20 px-2 text-right font-mono text-sm tabular-nums")}
                            />
                          </>
                        )}
                        {isOverridden && (
                          <button
                            type="button"
                            onClick={() => setField(tab, field.key, defaultVal)}
                            title={`Về mặc định (${String(defaultVal)})`}
                            className="rounded px-1.5 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
                          >
                            ↺
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          ))}

          {/* Save bar */}
          {pendingCount > 0 && (
            <div className="fixed inset-x-0 bottom-0 z-20 border-t bg-surface px-4 py-3 shadow-lg lg:sticky lg:bottom-4 lg:rounded-lg lg:border">
              <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-2.5">
                <span className="text-sm font-medium">
                  <strong className="tabular-nums text-brand">{pendingCount}</strong> thay đổi chưa lưu
                </span>
                <input
                  type="text"
                  value={note}
                  maxLength={200}
                  onChange={(event) => setNote(event.target.value)}
                  placeholder="Ghi chú lý do chỉnh (không bắt buộc)…"
                  className={cn(inputClass, "h-9 min-w-48 flex-1 text-sm")}
                />
                <Button
                  variant="outline"
                  className="h-9 px-3 text-sm"
                  disabled={busy}
                  onClick={() => {
                    setDraft(cloneValues(state.current));
                    setSaveError("");
                  }}
                >
                  Hủy nháp
                </Button>
                <Button variant="brand" className="h-9 px-4 text-sm" disabled={busy} onClick={() => void save()}>
                  {busy ? "Đang lưu…" : "Lưu & áp dụng ngay"}
                </Button>
              </div>
            </div>
          )}
        </div>

        {/* Right: Sticky Live Sandbox Preview + Change History */}
        <aside className="space-y-4">
          <div className="space-y-4 lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)] lg:overflow-y-auto">
            <LivePreviewPanel draftPatch={pendingPatch} hasDraft={pendingCount > 0} />
            <HistoryPanel history={state.history} />
          </div>
        </aside>
      </div>
    </div>
  );
}

function formatBranchScore(value: PreviewBranchScore | undefined): string | null {
  if (value == null) return null;
  if (typeof value === "number") return Number.isFinite(value) ? value.toFixed(2) : null;
  if (typeof value === "object" && typeof value.score === "number") {
    return typeof value.rank === "number" ? `${value.score.toFixed(2)} (#${value.rank})` : value.score.toFixed(2);
  }
  return null;
}

function numericScore(value: PreviewBranchScore | undefined): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (value && typeof value === "object" && typeof value.score === "number") return value.score;
  return null;
}

function LivePreviewPanel({ draftPatch, hasDraft }: { draftPatch: SearchSettingsPatch; hasDraft: boolean }) {
  const [query, setQuery] = useState("chuột không dây");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<SearchPreviewResult | null>(null);

  const run = async (text = query) => {
    const clean = text.trim();
    if (!clean || loading) return;
    setLoading(true);
    setError("");
    try {
      const data = await admin.previewSearchSettings(clean, draftPatch);
      setResult(data);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <section aria-label="Thử nghiệm tham số tìm kiếm" className="rounded-lg border bg-surface p-4 text-sm">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-base font-semibold">Thử nghiệm trực tiếp</h2>
        <span className={cn("rounded px-2 py-0.5 text-[11px] font-medium", hasDraft ? "bg-brand-soft text-brand" : "bg-muted text-muted-foreground")}>
          {hasDraft ? "Dùng tham số nháp" : "Dùng tham số hiện tại"}
        </span>
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        Chạy thử truy vấn văn bản với cấu hình bên trái mà không ảnh hưởng đến người dùng thật.
      </p>

      <form
        className="mt-3 flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void run();
        }}
      >
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Nhập câu truy vấn thử…"
          className={cn(inputClass, "h-9 min-w-0 flex-1 text-sm")}
        />
        <Button type="submit" variant="brand" className="h-9 shrink-0 px-3 text-sm" disabled={loading || !query.trim()}>
          {loading ? "Đang chạy…" : "Thử"}
        </Button>
      </form>

      <div className="mt-2 flex flex-wrap gap-1.5">
        {SAMPLE_QUERIES.map((sample) => (
          <button
            key={sample}
            type="button"
            onClick={() => {
              setQuery(sample);
              void run(sample);
            }}
            className="rounded-md border bg-background px-2 py-0.5 text-xs text-muted-foreground hover:border-brand/50 hover:text-foreground"
          >
            {sample}
          </button>
        ))}
      </div>

      {error && (
        <p role="alert" className="mt-3 rounded-md border border-danger/40 bg-danger-soft p-2.5 text-xs text-danger">
          {error}
        </p>
      )}

      {result && (
        <div className="mt-3 space-y-2.5 border-t pt-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="tabular-nums text-muted-foreground">
              <strong className="text-foreground">{result.total}</strong> kết quả
              {typeof result.timings.total === "number" && <> · {Math.round(result.timings.total)} ms</>}
            </span>
            {result.out_of_scope && (
              <span className="rounded bg-warn-soft px-1.5 py-0.5 font-semibold text-warn">Ngoài phạm vi</span>
            )}
          </div>

          {result.results.length === 0 ? (
            <p className="rounded-md border border-dashed p-3 text-xs text-muted-foreground">
              Không có kết quả nào được trả về với bộ tham số này.
            </p>
          ) : (
            <ul className="max-h-[26rem] space-y-2 overflow-y-auto pr-1">
              {result.results.map((hit, idx) => (
                <li key={hit.asset_id} className="flex items-start gap-2.5 rounded-md border bg-background/60 p-2">
                  {/* eslint-disable-next-line @next/next/no-img-element -- served by the API */}
                  <img
                    src={thumbUrl(hit.asset_id)}
                    alt=""
                    width={48}
                    height={48}
                    className="size-12 shrink-0 rounded border bg-neutral-100 object-contain p-0.5"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-baseline justify-between gap-2">
                      <p className="truncate text-xs font-semibold">
                        <span className="mr-1 tabular-nums text-muted-foreground">#{idx + 1}</span>
                        {hit.product_names[0] ?? hit.asset_id.slice(0, 10)}
                      </p>
                      <span className="shrink-0 font-mono text-[11px] font-semibold tabular-nums text-brand">
                        {Number(hit.score ?? 0).toFixed(3)}
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-1 font-mono text-[10px] text-muted-foreground">
                      {formatBranchScore(hit.scores?.dense) && (
                        <span className="rounded bg-muted px-1">dense {formatBranchScore(hit.scores?.dense)}</span>
                      )}
                      {formatBranchScore(hit.scores?.sparse) && (
                        <span className="rounded bg-muted px-1">bm25 {formatBranchScore(hit.scores?.sparse)}</span>
                      )}
                      {numericScore(hit.scores?.graph) != null && numericScore(hit.scores?.graph) !== 0 && (
                        <span className="rounded bg-brand-soft px-1 text-brand">
                          graph {formatBranchScore(hit.scores?.graph)}
                        </span>
                      )}
                      {numericScore(hit.scores?.category) != null && numericScore(hit.scores?.category) !== 0 && (
                        <span className="rounded bg-muted px-1">cat {formatBranchScore(hit.scores?.category)}</span>
                      )}
                      {formatBranchScore(hit.scores?.img) && (
                        <span className="rounded bg-muted px-1">img {formatBranchScore(hit.scores?.img)}</span>
                      )}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}

function HistoryPanel({ history }: { history: SearchSettingsState["history"] }) {
  return (
    <section aria-label="Lịch sử thay đổi tham số" className="rounded-lg border bg-surface p-4 text-sm">
      <h2 className="text-base font-semibold">Lịch sử thay đổi</h2>
      {history.length === 0 ? (
        <p className="mt-1.5 text-xs text-muted-foreground">Chưa có lần chỉnh sửa tham số nào.</p>
      ) : (
        <ul className="mt-2.5 max-h-60 space-y-2.5 overflow-y-auto pr-1 text-xs">
          {history.map((entry, idx) => (
            <li key={`${entry.at}-${idx}`} className="border-b pb-2 last:border-0 last:pb-0">
              <div className="flex flex-wrap items-center justify-between gap-1 text-muted-foreground">
                <span className="truncate font-medium text-foreground">{entry.actor?.email ?? "Admin"}</span>
                <span className="tabular-nums">{formatTime(entry.at)}</span>
              </div>
              {entry.note && <p className="mt-0.5 text-muted-foreground">{entry.note}</p>}
              <ul className="mt-1 space-y-0.5 font-mono text-[11px]">
                {entry.changes.slice(0, 5).map((change, i) => (
                  <li key={`${change.group}-${change.field}-${i}`} className="truncate text-muted-foreground">
                    <span className="text-foreground">{change.group}.{change.field}</span>:{" "}
                    {String(change.before)} → <span className="text-brand">{String(change.after)}</span>
                  </li>
                ))}
                {entry.changes.length > 5 && (
                  <li className="text-muted-foreground">… và {entry.changes.length - 5} tham số khác</li>
                )}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
