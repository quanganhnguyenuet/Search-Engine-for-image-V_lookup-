import { SOURCE_LABEL } from "@/lib/admin";
import { AUDIENCE_LABEL, type DrugCaution, type DrugValue, type Reason, type Section } from "@/lib/drugs";
import { cn } from "@/lib/utils";

/** Why a drug is set apart for the people asked for, each reason with the page it comes from. */
export function CautionList({ cautions }: { cautions: DrugCaution[] }) {
  return (
    <ul
      className="space-y-1.5 rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-sm"
      aria-label="Lý do cần tránh hoặc thận trọng"
    >
      {cautions.map((caution) => (
        <li key={`${caution.rule}-${caution.audience}`} className="[overflow-wrap:anywhere]">
          <span className="font-semibold">
            {caution.label}, với {AUDIENCE_LABEL[caution.audience]}:
          </span>{" "}
          {caution.reason}{" "}
          {caution.sources.map((source) => (
            <a
              key={source.url}
              href={source.url}
              target="_blank"
              rel="noopener noreferrer"
              title={source.title}
              className="whitespace-nowrap underline underline-offset-2 focus-visible:outline-brand"
            >
              Nguồn: {source.publisher}
            </a>
          ))}
        </li>
      ))}
    </ul>
  );
}

export function reviewText(value: DrugValue): string {
  if (value.reviewed) return "đã được người duyệt";
  const source = value.source ? (SOURCE_LABEL[value.source] ?? value.source) : "không rõ nguồn";
  return `chưa duyệt, do ${source} gắn`;
}

/** What a purpose is called in each section: a supplement does not treat anything. */
export const PURPOSE_TITLE: Record<Section, string> = {
  medicine: "Công dụng ghi nhận",
  supplement: "Nội dung hỗ trợ ghi nhận",
};

/** Why a product is listed. */
export function reasonText(reason: Reason, matched: DrugValue[], fuzzyName: boolean, section: Section): string {
  const labels = matched.map((value) => value.label).join(", ");
  const detail = labels ? `: ${labels}` : "";
  switch (reason) {
    case "name":
      return fuzzyName ? "Tên gần giống từ bạn gõ" : "Khớp tên bạn gõ";
    case "purpose":
      return `${section === "medicine" ? "Khớp công dụng" : "Khớp nội dung hỗ trợ"}${detail}`;
    case "ingredient":
      return `Khớp hoạt chất${detail}`;
    case "relation":
      return "Liên quan qua đồ thị";
    case "without":
      return "Không thấy ghi chất bạn muốn tránh";
    case "form":
      return "Khớp nhóm và dạng bào chế bạn tìm";
    case "image":
      // "Close", not "alike": the nearest pictures are listed even when none looks much like it.
      return "Ảnh gần ảnh bạn gửi";
    case "content":
      return "Chỉ gần giống về chữ và ảnh";
  }
}

/** Values of one relation. A dashed border marks one no person has checked, as in the graph. */
export function ValueChips({ values, limit, label }: { values: DrugValue[]; limit?: number; label: string }) {
  const shown = limit ? values.slice(0, limit) : values;
  if (!values.length) return <span className="text-sm text-muted-foreground">chưa ghi nhận</span>;
  return (
    <ul className="inline-flex flex-wrap gap-1.5" aria-label={label}>
      {shown.map((value) => (
        <li
          key={value.id}
          title={reviewText(value)}
          className={cn(
            "rounded-md border px-2 py-0.5 text-xs leading-5",
            !value.reviewed && "border-dashed border-muted-foreground/60",
            value.matched && "border-brand bg-brand-soft font-semibold",
          )}
        >
          {value.label}
          <span className="sr-only">
            {" "}
            ({value.matched ? "khớp câu tìm, " : ""}
            {reviewText(value)})
          </span>
        </li>
      ))}
      {values.length > shown.length && (
        <li className="px-1 text-xs leading-6 text-muted-foreground">+{values.length - shown.length}</li>
      )}
    </ul>
  );
}
