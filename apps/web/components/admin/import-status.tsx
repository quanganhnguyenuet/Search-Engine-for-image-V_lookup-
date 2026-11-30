import type { GroupStatus, ImportStatus, StageId, StageStatus } from "@/lib/admin";
import { cn } from "@/lib/utils";

type Tone = "brand" | "warn" | "danger" | "muted";

const TONE: Record<Tone, string> = {
  brand: "bg-brand-soft text-brand",
  warn: "bg-warn-soft text-warn",
  danger: "bg-danger-soft text-danger",
  muted: "bg-muted text-muted-foreground",
};

export const IMPORT_STATUS: Record<ImportStatus, [string, Tone]> = {
  queued: ["Đang chờ chạy", "muted"],
  running: ["Đang xử lý", "warn"],
  waiting_match: ["Cần so khớp tay", "warn"],
  waiting_release: ["Chờ áp dụng", "warn"],
  label_failed: ["Có lỗi gán nhãn", "danger"],
  done: ["Xong", "brand"],
  failed: ["Lỗi", "danger"],
};

export const GROUP_STATUS: Record<GroupStatus, [string, Tone]> = {
  processing: ["Đang xử lý", "muted"],
  waiting_match: ["Chờ so khớp", "warn"],
  no_images: ["Không còn ảnh mới", "muted"],
  publishing: ["Đang nạp ảnh", "warn"],
  published: ["Đã nạp ảnh", "brand"],
  labelling: ["Đang gán nhãn", "warn"],
  label_failed: ["Gán nhãn lỗi", "danger"],
  verify_failed: ["Chờ áp dụng, chưa kiểm chứng", "danger"],
  ready: ["Chờ áp dụng", "warn"],
  ready_unlabelled: ["Chờ áp dụng · chưa có nhãn", "danger"],
  released: ["Đã lên tìm kiếm", "brand"],
};

export const STAGE_TITLE: Record<StageId, string> = {
  read: "Đọc file CSV",
  fetch: "Tải ảnh và đọc trang nguồn",
  ocr: "Đọc chữ trên ảnh",
  match: "So khớp tên sản phẩm",
  dedupe: "Khử ảnh gần trùng",
  publish: "Nạp ảnh sản phẩm có sẵn",
  enrich: "Làm giàu thông tin",
  verify: "Kiểm chứng chất lượng",
  graph: "Sinh đồ thị quan hệ",
  publish_new: "Nạp ảnh sản phẩm mới",
};

export const STAGE_STATUS: Record<StageStatus, [string, Tone]> = {
  pending: ["Chưa tới", "muted"],
  running: ["Đang chạy", "brand"],
  done: ["Đã xong", "brand"],
  waiting: ["Chờ bạn", "warn"],
  failed: ["Có lỗi", "danger"],
  skipped: ["Bỏ qua", "muted"],
};

/** "9router:cx/gpt-6.2-sol" -> "Codex gpt-6.2-sol (qua 9router)". */
export function modelName(model: string | null | undefined): string | null {
  if (!model) return null;
  const id = model.replace(/^9router:/, "");
  const routed = /^(cx|ag)\//.exec(id);
  if (routed) return `${routed[1] === "cx" ? "Codex" : "agy"} ${id.slice(3)}, qua 9router`;
  return id.startsWith("agy:") ? `agy ${id.slice(4)}` : id;
}

export function StatusBadge({ label, tone, live }: { label: string; tone: Tone; live?: boolean }) {
  return (
    <span
      className={cn("inline-flex items-center whitespace-nowrap rounded px-2 py-0.5 text-xs font-medium", TONE[tone])}
      aria-live={live ? "polite" : undefined}
    >
      {label}
    </span>
  );
}
