"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

import { CautionList, PURPOSE_TITLE, reasonText, reviewText } from "@/components/drugs/drug-values";
import { RelationGraph } from "@/components/graph/relation-graph";
import { Description, FullImage } from "@/components/search/image-detail";
import { Button } from "@/components/ui/button";
import { type DrugCard, type DrugValue, type Section, SECTION_LABEL } from "@/lib/drugs";
import { useLazyVisible, useSubgraph } from "@/lib/graph";
import { hitDetailUrl, hitFullUrl, hitThumbUrl } from "@/lib/search";
import { cn } from "@/lib/utils";

type Props = {
  /** The open product, or null when closed. */
  drug: DrugCard | null;
  section: Section;
  fuzzyName: boolean;
  onClose: () => void;
  /** Closes the dialog and searches the same section. */
  onSearch: (query: string) => void;
};

export function DrugDetail({ drug, section, fuzzyName, onClose, onSearch }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const open = drug !== null;

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
    document.body.style.overflow = open ? "hidden" : "";
    return () => {
      document.body.style.overflow = "";
    };
  }, [open]);

  return (
    <dialog
      ref={dialog}
      aria-labelledby="drug-title"
      onClose={onClose}
      onClick={(event) => event.target === event.currentTarget && onClose()}
      className="m-auto max-h-[94dvh] w-[min(76rem,calc(100%-1rem))] overflow-hidden rounded-xl border bg-background p-0 text-foreground shadow-2xl backdrop:bg-black/55"
    >
      {drug && (
        <div className="flex max-h-[94dvh] flex-col">
          <header className="flex items-center justify-between gap-3 border-b px-4 py-2">
            <p className="text-sm text-muted-foreground">Chi tiết sản phẩm</p>
            <Button variant="outline" className="h-11 px-4" onClick={onClose} aria-label="Đóng (phím Esc)">
              Đóng
            </Button>
          </header>
          <Body
            key={drug.entity_id}
            drug={drug}
            section={section}
            fuzzyName={fuzzyName}
            onSearch={(query) => {
              onClose();
              onSearch(query);
            }}
          />
        </div>
      )}
    </dialog>
  );
}

function Body({
  drug,
  section,
  fuzzyName,
  onSearch,
}: {
  drug: DrugCard;
  section: Section;
  fuzzyName: boolean;
  onSearch: (query: string) => void;
}) {
  const [shown, setShown] = useState(0);
  const image = drug.images[shown];
  const matched = [...drug.ingredients, ...drug.purposes].filter((value) => value.matched);

  return (
    <div className="grid min-h-0 flex-1 overflow-y-auto lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:overflow-hidden">
      <div className="flex flex-col gap-3 bg-white p-4 lg:overflow-y-auto">
        {image && (
          <FullImage
            key={image.asset_id}
            url={hitFullUrl(image)}
            thumbUrl={hitThumbUrl(image)}
            detailUrl={hitDetailUrl(image)}
            alt={`Ảnh của ${drug.name}`}
          />
        )}
        {drug.images.length > 1 && (
          <ul className="flex justify-center gap-2" aria-label="Các ảnh của sản phẩm">
            {drug.images.map((item, index) => (
              <li key={item.asset_id}>
                <button
                  type="button"
                  onClick={() => setShown(index)}
                  aria-pressed={index === shown}
                  aria-label={`Xem ảnh ${index + 1}`}
                  className={cn(
                    "block h-16 w-16 overflow-hidden rounded-md border-2 border-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                    index === shown && "border-brand",
                  )}
                >
                  {/* eslint-disable-next-line @next/next/no-img-element -- served by S3 or the API */}
                  <img src={hitThumbUrl(item)} alt="" decoding="async" className="h-full w-full object-contain" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="space-y-6 p-4 sm:p-6 lg:overflow-y-auto">
        <div className="space-y-2">
          <h2 id="drug-title" className="text-xl font-semibold leading-snug">
            {drug.name}
          </h2>
          <p className="text-sm text-muted-foreground">
            {drug.group_label} · {drug.form ?? drug.form_label}
            {!drug.group_reviewed && " · phân loại chưa được người duyệt"}
          </p>
          <p className="text-sm">{reasonText(drug.reason, matched, fuzzyName, section)}</p>
        </div>

        <p role="note" className="max-w-[70ch] rounded-md border border-warn/40 bg-warn-soft px-3 py-2 text-sm">
          {section === "supplement"
            ? "Hệ thống xếp sản phẩm này vào nhóm thực phẩm chức năng. Thực phẩm chức năng không phải là thuốc và không thay thế thuốc chữa bệnh."
            : "Thông tin dưới đây không phải hướng dẫn dùng thuốc. Đọc nhãn trên hộp và hỏi bác sĩ hoặc dược sĩ trước khi dùng."}
        </p>

        {drug.cautions && drug.cautions.length > 0 && (
          <Block title="Cảnh báo cho đối tượng bạn hỏi">
            <CautionList cautions={drug.cautions} />
            <p className="max-w-[70ch] text-xs text-muted-foreground">
              Bảng cảnh báo do AI lập từ nguồn công khai, chưa được dược sĩ duyệt và chưa đầy đủ.
            </p>
          </Block>
        )}

        <Block title="Thông tin hệ thống ghi nhận">
          <p className="max-w-[70ch] text-xs text-muted-foreground">
            Phần lớn do AI gắn từ tên, chữ trên ảnh và trang bán hàng, có thể sai hoặc thiếu. Đối chiếu với nhãn trên
            hộp.
          </p>
          <Values title="Hoạt chất / thành phần" values={drug.ingredients} />
          <Values title={PURPOSE_TITLE[section]} values={drug.purposes} />
        </Block>

        {related(drug, section).length > 0 && (
          <Block title={`Tìm sản phẩm liên quan trong mục ${SECTION_LABEL[section]}`}>
            <div className="flex flex-wrap gap-2">
              {related(drug, section).map(({ label, query }) => (
                <Button key={label} variant="outline" className="h-11 px-4" onClick={() => onSearch(query)}>
                  {label}
                </Button>
              ))}
            </div>
            <p className="max-w-[70ch] text-xs text-muted-foreground">
              Cùng hoạt chất hay cùng công dụng không có nghĩa là thay thế được cho nhau.
            </p>
          </Block>
        )}

        {image && (
          <Block title="Trên trang nguồn của ảnh đang xem">
            <p className="text-sm text-muted-foreground">
              {image.domain?.replace(/^www\./, "") ?? "không rõ nguồn"}
              {image.page_url && (
                <>
                  {" · "}
                  <a
                    href={image.page_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="rounded text-brand underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                  >
                    Mở trang nguồn
                  </a>
                </>
              )}
              {" · "}
              <a
                href={hitFullUrl(image)}
                target="_blank"
                rel="noopener noreferrer"
                className="rounded text-brand underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
              >
                Xem ảnh gốc
              </a>
            </p>
            <p className="max-w-[70ch] text-xs text-muted-foreground">
              Đây là chữ thu thập từ trang bán hàng. Trang có thể ghi nhầm hoặc nói về sản phẩm khác.
            </p>
            <Description key={image.asset_id} text={image.description} />
          </Block>
        )}

        <Block title="Quan hệ của sản phẩm">
          <ProductGraph drug={drug} />
        </Block>
      </div>
    </div>
  );
}

/** Searches for products sharing a value with this one, worded as the search understands them. */
function related(drug: DrugCard, section: Section): { label: string; query: string }[] {
  const out: { label: string; query: string }[] = [];
  if (drug.ingredients.length) {
    out.push(
      section === "medicine"
        ? { label: "Thuốc cùng hoạt chất", query: `thuốc cùng hoạt chất với ${drug.name}` }
        : { label: "Sản phẩm cùng thành phần", query: `sản phẩm cùng thành phần với ${drug.name}` },
    );
  }
  // A supplement treats nothing, so there is no "same purpose" search for it.
  if (section === "medicine" && drug.purposes.length) {
    out.push({ label: "Thuốc cùng công dụng", query: `thuốc khác chữa cùng bệnh với ${drug.name}` });
  }
  return out;
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3" aria-label={title}>
      <h3 className="text-base font-semibold">{title}</h3>
      {children}
    </section>
  );
}

function Values({ title, values }: { title: string; values: DrugValue[] }) {
  return (
    <div>
      <h4 className="text-sm font-medium">{title}</h4>
      {values.length === 0 ? (
        <p className="mt-1 text-sm text-muted-foreground">Chưa ghi nhận.</p>
      ) : (
        <ul className="mt-1 divide-y border-y">
          {values.map((value) => (
            <li key={value.id} className="flex flex-wrap items-baseline justify-between gap-x-3 py-2">
              <span className={cn("text-sm", value.matched && "font-semibold")}>
                {value.label}
                {value.matched && " · khớp câu tìm"}
              </span>
              <span className="text-xs text-muted-foreground">{reviewText(value)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The product's own relations. No sibling products: the graph does not keep the sections apart. */
function ProductGraph({ drug }: { drug: DrugCard }) {
  const { ref, ready } = useLazyVisible<HTMLDivElement>(true, 120);
  const state = useSubgraph(ready ? { ids: [drug.entity_id] } : null);
  const first = drug.images[0];
  const thumbs = first ? { [drug.entity_id]: hitThumbUrl(first) } : {};
  return (
    <div ref={ref}>
      {state.status === "error" ? (
        <p role="alert" className="rounded-md border border-danger/40 bg-danger-soft p-3 text-sm">
          {state.message}
        </p>
      ) : state.status !== "done" ? (
        <div className="h-[22rem] animate-pulse rounded-lg bg-muted" role="status" aria-label="Đang tải đồ thị" />
      ) : (
        <RelationGraph graph={state.data} thumbs={thumbs} layout="stacked" />
      )}
    </div>
  );
}
