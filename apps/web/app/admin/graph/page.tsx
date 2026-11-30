import { GraphOverview } from "@/components/admin/graph-overview";

export default async function AdminGraphPage({
  searchParams,
}: {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
}) {
  const { view, node } = await searchParams;
  return (
    <GraphOverview
      initialView={typeof view === "string" ? view : undefined}
      initialNode={typeof node === "string" ? node : undefined}
    />
  );
}
