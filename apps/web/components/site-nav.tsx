"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

const PAGES = [
  { href: "/", label: "Tìm sản phẩm" },
  { href: "/thuoc", label: "Tra thuốc" },
];

/** The two search pages, with the current one marked. */
export function SiteNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Trang tìm kiếm" className="flex gap-1">
      {PAGES.map(({ href, label }) => (
        <Link
          key={href}
          href={href}
          aria-current={pathname === href ? "page" : undefined}
          className={cn(
            "inline-flex min-h-11 items-center rounded-md px-3 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
            pathname === href ? "bg-brand-soft text-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
          )}
        >
          {label}
        </Link>
      ))}
    </nav>
  );
}
