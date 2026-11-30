"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { AccountBar } from "@/components/auth/account-bar";
import { ThemeToggle } from "@/components/theme/theme-toggle";
import { cn } from "@/lib/utils";

const NAV: [string, string][] = [
  ["/admin", "Tổng quan"],
  ["/admin/entities", "Sản phẩm"],
  ["/admin/review", "Duyệt"],
  ["/admin/graph", "Đồ thị"],
  ["/admin/imports", "Nhập CSV"],
  ["/admin/settings", "Cài đặt"],
];

export function AdminShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const current = (href: string) =>
    href === "/admin" ? pathname === "/admin" : pathname === href || pathname.startsWith(`${href}/`);

  return (
    <div className="min-h-dvh">
      <header className="border-b bg-surface">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2.5 sm:px-6 lg:flex-nowrap">
          <div className="flex shrink-0 items-center gap-2">
            <Link href="/" className="rounded text-lg font-bold tracking-tight text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand">
              V-Lookup
            </Link>
            <span className="rounded bg-brand-soft px-2 py-0.5 text-xs font-semibold uppercase tracking-wide text-brand">
              Quản trị
            </span>
          </div>
          <nav aria-label="Quản trị" className="order-last flex w-full gap-1 overflow-x-auto lg:order-none lg:w-auto lg:min-w-0">
            {NAV.map(([href, label]) => (
              <Link
                key={href}
                href={href}
                aria-current={current(href) ? "page" : undefined}
                className={cn(
                  "inline-flex min-h-10 shrink-0 items-center whitespace-nowrap rounded-md px-2.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
                  current(href) ? "bg-muted text-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                {label}
              </Link>
            ))}
            <Link
              href="/"
              className="inline-flex min-h-10 shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-2.5 text-sm font-medium text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
            >
              <svg viewBox="0 0 16 16" className="size-3.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M10 3.5 5.5 8l4.5 4.5" />
              </svg>
              Tìm kiếm
            </Link>
          </nav>
          <div className="ml-auto flex shrink-0 items-center gap-2.5">
            <ThemeToggle />
            <AccountBar />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-[1600px] px-4 py-4 sm:px-6 sm:py-5">{children}</main>
    </div>
  );
}

export function PageTitle({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0 max-w-3xl">
        <h1 className="text-2xl font-bold tracking-tight [overflow-wrap:anywhere] sm:text-3xl">{title}</h1>
        {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions}
    </div>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="rounded-lg border border-danger/40 bg-danger-soft p-4 text-sm">
      <p>{message}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="mt-2 font-medium text-brand underline-offset-4 hover:underline">
          Thử lại
        </button>
      )}
    </div>
  );
}

export function PendingBadge({ children = "Chờ áp dụng" }: { children?: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded bg-warn-soft px-1.5 py-0.5 text-xs font-medium text-warn">
      <span aria-hidden="true">●</span>
      {children}
    </span>
  );
}
