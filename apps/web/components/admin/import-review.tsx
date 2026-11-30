"use client";

import { RELATION_LABEL } from "@/components/admin/import-pipeline";
import { modelName } from "@/components/admin/import-status";
import { Button } from "@/components/ui/button";
import type { ClaimCheck, GraphDraft, Review } from "@/lib/admin";
import { cn } from "@/lib/utils";

const CLAIM_FIELD: Record<string, string> = {
  category: "Loại hàng",
  product_type: "Loại sản phẩm",
  brand: "Hãng",
  origin: "Xuất xứ",
  form_factor: "Dạng",
  target_audience: "Đối tượng",
  material: "Chất liệu",
  treats: "Công dụng",
  ingredients: "Thành phần",
  fits: "Lắp cho",
};

const OUTCOME: Record<ClaimCheck["outcome"], [string, string]> = {
  kept: ["Xác nhận", "bg-brand-soft text-brand"],
  removed: ["Bác bỏ, đã loại", "bg-danger-soft text-danger"],
  held: ["Chưa chắc, tạm giữ", "bg-warn-soft text-warn"],
  corrected: ["Đã sửa phân loại", "bg-warn-soft text-warn"],
  flagged: ["Cần người xem", "bg-warn-soft text-warn"],
};

const ATTRIBUTE: Record<string, string> = {
  form_factor: "Dạng",
  target_audience: "Đối tượng",
  material: "Chất liệu",
};

function Claim({ check }: { check: ClaimCheck }) {
  const [label, tone] = OUTCOME[check.outcome];
  return (
    <li className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 py-1.5">
      <span className="w-24 shrink-0 text-xs text-muted-foreground">{CLAIM_FIELD[check.field] ?? check.field}</span>
      <span className="min-w-0 flex-1 basis-40 [overflow-wrap:anywhere]">
        <span className={cn(check.outcome === "removed" && "line-through decoration-danger/70")}>{check.value}</span>
        {check.fix && <span className="font-medium">, đổi thành {check.fix}</span>}
        {check.reason && <span className="block text-xs text-muted-foreground">{check.reason}</span>}
      </span>
      <span className={cn("whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium", tone)}>{label}</span>
    </li>
  );
}

/** What the second model said about every value the first one proposed. What it did not confirm
 * is listed; the confirmed values fold away. */
export function ReviewResult({
  review,
  busy,
  canRetry,
  onRetry,
}: {
  review: Review;
  busy: boolean;
  canRetry: boolean;
  onRetry: () => void;
}) {
  const model = modelName(review.model);
  if (review.status === "failed") {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md bg-danger-soft p-3 text-sm">
        <p className="min-w-0 flex-1 [overflow-wrap:anywhere]">
          <span className="font-medium">Chưa kiểm chứng được, nên các quan hệ đang bị giữ lại.</span>{" "}
          {canRetry && "Kiểm chứng lại trước khi áp dụng; nếu áp dụng ngay, sản phẩm vào đồ thị mà không có quan hệ."}
          {review.error && <span className="mt-1 block text-xs text-muted-foreground">{review.error}</span>}
        </p>
        {canRetry && (
          <Button variant="outline" disabled={busy} onClick={onRetry}>
            Kiểm chứng lại
          </Button>
        )}
      </div>
    );
  }
  const confirmed = review.checks.filter((c) => c.outcome === "kept");
  const other = review.checks.filter((c) => c.outcome !== "kept");
  return (
    <div className="text-sm">
      <p className="font-medium">
        {other.length === 0
          ? `Cả ${confirmed.length} khẳng định đều được xác nhận`
          : `${confirmed.length}/${review.checks.length} khẳng định được xác nhận`}
        {model && <span className="font-normal text-muted-foreground"> bởi {model}</span>}
      </p>
      {other.length > 0 && (
        <ul className="mt-1 divide-y rounded-md border px-3">
          {other.map((check) => (
            <Claim key={`${check.field}:${check.value}`} check={check} />
          ))}
        </ul>
      )}
      {confirmed.length > 0 && (
        <details className="mt-1">
          <summary className="inline-flex min-h-9 cursor-pointer items-center rounded text-xs font-medium text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand">
            Xem {confirmed.length} mục đã xác nhận
          </summary>
          <ul className="divide-y rounded-md border px-3">
            {confirmed.map((check) => (
              <Claim key={`${check.field}:${check.value}`} check={check} />
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** The relations the next apply adds for a new product. */
export function GraphDraftView({ graph, live }: { graph: GraphDraft; live: boolean }) {
  const attributes = Object.entries(graph.attributes);
  return (
    <div className="text-sm">
      <p className="font-medium">
        {live ? "Đã thêm vào đồ thị" : "Sẽ thêm vào đồ thị"}
        <span className="font-normal text-muted-foreground"> ({graph.relations.length} quan hệ)</span>
      </p>
      <ul className="mt-1.5 flex flex-wrap gap-1.5">
        {graph.relations.map((relation) => (
          <li
            key={`${relation.rel}:${relation.label}`}
            className="inline-flex max-w-full items-baseline gap-1.5 rounded-md border bg-panel px-2 py-1"
          >
            <span className="shrink-0 text-xs text-muted-foreground">{RELATION_LABEL[relation.rel] ?? relation.rel}</span>
            <span className="min-w-0 truncate font-medium">{relation.label}</span>
          </li>
        ))}
      </ul>
      {attributes.length > 0 && (
        <p className="mt-1.5 text-xs text-muted-foreground">
          {attributes.map(([key, value]) => `${ATTRIBUTE[key] ?? key}: ${value}`).join(", ")}
        </p>
      )}
    </div>
  );
}
