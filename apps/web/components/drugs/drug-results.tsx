"use client";

import type { ReactNode } from "react";

import { CautionList, PURPOSE_TITLE, reasonText, ValueChips } from "@/components/drugs/drug-values";
import { Button } from "@/components/ui/button";
import {
  AUDIENCE_LABEL,
  CAUTION_AUDIENCES,
  type DrugCard,
  type DrugImageSearchResponse,
  type DrugSearchResponse,
  type Section,
  SECTION_LABEL,
} from "@/lib/drugs";
import { hitThumbUrl, withoutNotice } from "@/lib/search";
import { cn } from "@/lib/utils";

const NOUN: Record<Section, string> = { medicine: "thuốc", supplement: "sản phẩm" };

const RELATION_TITLE: Record<string, string> = {
  TREATS: "công dụng",
  HAS_INGREDIENT: "hoạt chất / thành phần",
};

const other = (section: Section): Section => (section === "medicine" ? "supplement" : "medicine");

const cosine = (value: number) => value.toFixed(3).replace(".", ",");

function Note({ tone, children }: { tone: "warn" | "plain"; children: ReactNode }) {
  return (
    <div
      role="note"
      className={cn(
        "max-w-[75ch] rounded-md border px-3 py-2 text-sm",
        tone === "warn" ? "border-warn/40 bg-warn-soft" : "bg-muted",
      )}
    >
      {children}
    </div>
  );
}

export function TextResults({
  data,
  onOpen,
  onSearch,
  onSwitch,
}: {
  data: DrugSearchResponse;
  onOpen: (drug: DrugCard) => void;
  onSearch: (query: string) => void;
  /** Runs the same search in another section. */
  onSwitch: (section: Section) => void;
}) {
  const { section } = data;
  const noun = NOUN[section];
  const audience = data.audience ?? [];
  const who = audience.map((group) => AUDIENCE_LABEL[group]).join(", ");
  const covered = audience.some((group) => CAUTION_AUDIENCES.includes(group));
  // Drugs the caution table flags for the people asked for are set apart, whatever matched.
  const flagged = data.drugs.filter((drug) => (drug.cautions?.length ?? 0) > 0);
  const rest = data.drugs.filter((drug) => !drug.cautions?.length);
  // A card listed only because its text and pictures are close is no match: it stays apart.
  const direct = rest.filter((drug) => drug.reason !== "content");
  const close = rest.filter((drug) => drug.reason === "content");
  const warning = who && (
    <Note tone="warn">
      <p className="font-semibold">Chưa kiểm tra độ phù hợp cho {who}</p>
      <p className="mt-1">
        {covered
          ? `Chỉ ${noun} có hoạt chất trong bảng cần tránh mới được tách xuống nhóm riêng. Bảng do AI lập từ nguồn công khai, chưa được dược sĩ duyệt, chưa đầy đủ và không xét liều hay hàm lượng: ${noun} không bị đánh dấu không có nghĩa là an toàn.`
          : `Chưa có bảng cảnh báo cho ${who} nên danh sách không được lọc.`}{" "}
        Công dụng trên mỗi thẻ phần lớn do AI ghi nhận. Hãy đọc tờ hướng dẫn sử dụng và hỏi bác sĩ hoặc dược sĩ trước
        khi dùng.
      </p>
    </Note>
  );

  const without = data.without ? withoutNotice(data.without) : null;
  const withoutNote = without && (
    <Note tone="warn">
      <p className="font-semibold">{without.title}</p>
      <p className="mt-1">{without.body}</p>
    </Note>
  );

  if (data.clarification) {
    return (
      <div className="flex flex-col gap-3">
        {warning}
        <div className="rounded-lg border border-warn/40 bg-warn-soft p-4">
          <p className="font-medium">Tên này khớp nhiều sản phẩm. Bạn muốn tìm cái nào?</p>
          {data.clarification.map((item) => (
            <div key={item.text} className="mt-3 flex flex-wrap gap-2">
              {item.options.map((option) => (
                <Button key={option.entity_id} variant="outline" className="h-11" onClick={() => onSearch(option.name)}>
                  {option.name}
                </Button>
              ))}
            </div>
          ))}
        </div>
      </div>
    );
  }

  const outside = data.outside_scope.length > 0 && (
    <Note tone="plain">
      <p>
        {data.outside_scope.map((name) => `“${name}”`).join(", ")} không nằm trong mục {SECTION_LABEL[section]}.
      </p>
      <Button variant="outline" className="mt-2 h-11" onClick={() => onSwitch(other(section))}>
        Tìm trong mục {SECTION_LABEL[other(section)]}
      </Button>
    </Note>
  );

  if (data.drugs.length === 0) {
    return (
      <div className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold sm:text-xl">
          Chưa có {noun} nào cho “{data.query}”
        </h2>
        {withoutNote}
        {warning}
        {outside}
        <p className="rounded-lg border border-dashed p-5 text-sm text-muted-foreground">
          {data.out_of_scope
            ? "Câu này không nói về sản phẩm nào trong kho. Hãy gõ tên thuốc, hoạt chất hoặc công dụng."
            : data.no_target
              ? `Mục ${SECTION_LABEL[section]} không có sản phẩm đáp ứng câu này.`
              : "Thử bỏ bớt bộ lọc, bỏ bớt chi tiết, hoặc gõ tên sản phẩm."}
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <h2 className="text-lg font-semibold sm:text-xl">
          {data.without && !who
            ? `${direct.length} ${noun} không thấy ghi ${data.without.ingredients.join(", ")}`
            : who
            ? direct.length > 0
              ? `${direct.length} ${noun} cần kiểm tra cho “${data.query}”`
              : `Chưa có ${noun} nào để đề xuất cho “${data.query}”`
            : direct.length > 0
              ? `${direct.length} ${noun} khớp “${data.query}”`
              : `Chưa có ${noun} khớp trực tiếp với “${data.query}”`}
        </h2>
        {withoutNote}
        {warning}
        {direct.length + flagged.length > 0 && data.relation && data.matched.length > 0 && (
          <p className="text-sm text-muted-foreground">
            Hệ thống tìm theo {RELATION_TITLE[data.relation] ?? "quan hệ"}: {data.matched.slice(0, 6).join(", ")}
            {data.matched.length > 6 && ` và ${data.matched.length - 6} mục gần nghĩa`}
          </p>
        )}
        {!who && direct.length === 0 && (
          <p className="max-w-[75ch] text-sm text-muted-foreground">
            Hệ thống không tìm được kết quả theo tên sản phẩm, công dụng hay quan hệ từ câu này, nên chỉ so chữ và ảnh.
            Các sản phẩm bên dưới có thể đúng hoặc không liên quan: hãy kiểm tra từng sản phẩm.
          </p>
        )}
        {who && direct.length === 0 && close.length > 0 && !data.relation && (
          <p className="max-w-[75ch] text-sm text-muted-foreground">
            Không tìm được {noun} theo công dụng cho câu này. Nhóm “Gần giống” bên dưới chỉ gần về chữ và ảnh, có thể
            không liên quan.
          </p>
        )}
        {outside}
        {!who && direct.length > 0 && data.relation === "TREATS" && (
          <Note tone="warn">
            {section === "medicine"
              ? "Danh sách dựa trên công dụng do AI ghi nhận, phần lớn chưa được dược sĩ duyệt, và không xét độ tuổi, thai kỳ hay bệnh nền. Đây không phải lời khuyên dùng thuốc."
              : "Danh sách dựa trên nội dung AI ghi nhận từ trang bán hàng. Thực phẩm chức năng không chữa bệnh."}
          </Note>
        )}
      </div>

      {direct.length > 0 && (
        <CardList
          label={who ? `${SECTION_LABEL[section]} cần kiểm tra cho ${who}` : `${SECTION_LABEL[section]} khớp trực tiếp`}
          drugs={direct}
          section={section}
          fuzzyName={data.fuzzy_name}
          onOpen={onOpen}
        />
      )}

      {flagged.length > 0 && (
        <details key={`flagged-${data.query}-${section}`} className="rounded-lg border border-danger/40">
          <summary className="flex min-h-11 cursor-pointer items-center px-4 py-2 text-sm font-semibold text-danger focus-visible:outline-brand">
            Nên tránh hoặc cần bác sĩ quyết định cho {who} ({flagged.length})
          </summary>
          <div className="border-t border-danger/40 p-3">
            <CardList
              label={`Nên tránh hoặc cần bác sĩ quyết định cho ${who}`}
              drugs={flagged}
              section={section}
              fuzzyName={data.fuzzy_name}
              onOpen={onOpen}
            />
          </div>
        </details>
      )}

      {close.length > 0 && (
        // For an audience, what only resembles the query is not even offered open.
        <details key={`${data.query}-${section}`} open={!who && direct.length === 0} className="rounded-lg border">
          <summary className="flex min-h-11 cursor-pointer items-center px-4 py-2 text-sm font-medium focus-visible:outline-brand">
            Gần giống, chưa chắc liên quan ({close.length})
          </summary>
          <div className="border-t bg-muted/60 p-3">
            <CardList
              label="Gần giống, chưa chắc liên quan"
              drugs={close}
              section={section}
              fuzzyName={false}
              onOpen={onOpen}
            />
          </div>
        </details>
      )}
    </div>
  );
}

export function ImageResults({
  data,
  preview,
  onOpen,
  onSwitch,
}: {
  data: DrugImageSearchResponse;
  preview: string;
  onOpen: (drug: DrugCard) => void;
  onSwitch: (section: Section) => void;
}) {
  const { section, other_section: closer } = data;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <QueryPhoto preview={preview} />
        <h2 className="text-lg font-semibold sm:text-xl">
          {data.drugs.length === 0
            ? `Không có ảnh nào trong mục ${SECTION_LABEL[section]} để so`
            : data.weak_match
              ? "Chưa thấy sản phẩm nào thật sự giống ảnh này"
              : `${SECTION_LABEL[section]} gần ảnh của bạn nhất`}
        </h2>
      </div>
      <Note tone="warn">
        Ảnh giống không có nghĩa là cùng một sản phẩm: nhiều hộp thuốc trông giống nhau nhưng khác hàm lượng hoặc hoạt
        chất. Hãy so tên, hoạt chất và hàm lượng trên hộp.
      </Note>
      {closer && (
        <Note tone="plain">
          <p>
            Mục {SECTION_LABEL[closer.section]} có ảnh giống hơn: “{closer.name}” (độ giống{" "}
            {cosine(closer.best_cosine)}).
          </p>
          <Button variant="outline" className="mt-2 h-11" onClick={() => onSwitch(closer.section)}>
            Xem trong mục {SECTION_LABEL[closer.section]}
          </Button>
        </Note>
      )}
      {data.drugs.length > 0 && (
        <CardList
          label="Sản phẩm gần ảnh của bạn nhất"
          drugs={data.drugs}
          section={section}
          fuzzyName={false}
          onOpen={onOpen}
        />
      )}
    </div>
  );
}

export function QueryPhoto({ preview }: { preview: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- a local object URL
    <img
      src={preview}
      alt="Ảnh bạn dùng để tìm"
      className="h-16 w-16 shrink-0 rounded-md border bg-white object-contain p-1 sm:h-20 sm:w-20"
    />
  );
}

function CardList({
  label,
  drugs,
  section,
  fuzzyName,
  onOpen,
}: {
  label: string;
  drugs: DrugCard[];
  section: Section;
  fuzzyName: boolean;
  onOpen: (drug: DrugCard) => void;
}) {
  return (
    <ol className="grid gap-3 xl:grid-cols-2" aria-label={label}>
      {drugs.map((drug, index) => (
        <li key={drug.entity_id}>
          <Card drug={drug} index={index} section={section} fuzzyName={fuzzyName} onOpen={() => onOpen(drug)} />
        </li>
      ))}
    </ol>
  );
}

function Card({
  drug,
  index,
  section,
  fuzzyName,
  onOpen,
}: {
  drug: DrugCard;
  index: number;
  section: Section;
  fuzzyName: boolean;
  onOpen: () => void;
}) {
  const image = drug.images[0];
  const matched = [...drug.ingredients, ...drug.purposes].filter((value) => value.matched);
  return (
    <article className="flex h-full gap-3 rounded-lg border bg-surface p-3">
      <button
        type="button"
        onClick={onOpen}
        aria-haspopup="dialog"
        aria-label={`Xem chi tiết ${drug.name}`}
        className="block h-24 w-24 shrink-0 self-start overflow-hidden rounded-md border bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand sm:h-32 sm:w-32"
      >
        {image && (
          // eslint-disable-next-line @next/next/no-img-element -- served by S3 or the API, sizes vary
          <img
            src={hitThumbUrl(image)}
            alt=""
            width={128}
            height={128}
            decoding="async"
            loading={index < 4 ? "eager" : "lazy"}
            fetchPriority={index < 2 ? "high" : "auto"}
            className="h-full w-full object-contain p-1"
          />
        )}
      </button>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div>
          <h3 className="font-semibold leading-snug [overflow-wrap:anywhere]">{drug.name}</h3>
          <p className="text-xs text-muted-foreground">
            {drug.group_label} · {drug.form_label}
            {!drug.group_reviewed && " · phân loại chưa duyệt"}
          </p>
        </div>
        <p className={cn("text-sm", drug.reason === "content" ? "text-muted-foreground" : "font-medium")}>
          {reasonText(drug.reason, matched, fuzzyName, section)}
          {drug.reason === "image" && ` · độ giống ${cosine(drug.score)}`}
        </p>
        <dl className="space-y-1.5">
          <div>
            <dt className="text-xs text-muted-foreground">Hoạt chất / thành phần</dt>
            <dd className="mt-0.5">
              <ValueChips values={drug.ingredients} limit={3} label="Hoạt chất / thành phần" />
            </dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">{PURPOSE_TITLE[section]}</dt>
            <dd className="mt-0.5">
              <ValueChips values={drug.purposes} limit={4} label={PURPOSE_TITLE[section]} />
            </dd>
          </div>
        </dl>
        {drug.cautions && drug.cautions.length > 0 && <CautionList cautions={drug.cautions} />}
        <Button variant="outline" className="mt-auto h-11 self-start px-4" onClick={onOpen} aria-haspopup="dialog">
          Xem chi tiết
        </Button>
      </div>
    </article>
  );
}
