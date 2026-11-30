import type { Metadata } from "next";

import { SearchSettingsScreen } from "@/components/admin/search-settings";

export const metadata: Metadata = {
  title: "Cài đặt tìm kiếm · Quản trị V-Lookup",
};

export default function AdminSettingsPage() {
  return <SearchSettingsScreen />;
}
