import type { OriginAnswer } from "@/lib/search";

/** "X xuất xứ ở đâu": what the graph records, with who recorded it. Nothing is inferred. */
export function OriginAnswerCard({ answer }: { answer: OriginAnswer }) {
  const unreviewed = answer.products.some((product) => product.origins.length > 0 && !product.reviewed);
  return (
    <section aria-label="Xuất xứ theo đồ thị" className="max-w-[75ch] rounded-lg border border-brand/30 bg-brand-soft p-4">
      <h3 className="text-sm font-semibold">Xuất xứ theo đồ thị</h3>
      <ul className="mt-2 flex flex-col gap-1.5">
        {answer.products.map((product) => (
          <li key={product.id} className="text-base">
            {product.label}:{" "}
            {product.origins.length > 0 ? (
              <strong>{product.origins.map((origin) => origin.label).join(", ")}</strong>
            ) : (
              <span className="text-muted-foreground">đồ thị chưa ghi xuất xứ.</span>
            )}
          </li>
        ))}
      </ul>
      {unreviewed && (
        <p className="mt-2 text-sm text-muted-foreground">
          Xuất xứ do AI ghi nhận, chưa được người duyệt. Hãy kiểm tra trên nhãn hoặc trang nguồn.
        </p>
      )}
    </section>
  );
}
