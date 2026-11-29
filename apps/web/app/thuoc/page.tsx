import type { Metadata } from "next";

import { DrugPage } from "@/components/drugs/drug-page";

export const metadata: Metadata = {
  title: "Tra thuốc · V-Lookup",
  description: "Tra thuốc và thực phẩm chức năng theo tên, công dụng, hoạt chất hoặc ảnh hộp.",
};

export default function DrugSearchPage() {
  return <DrugPage />;
}
