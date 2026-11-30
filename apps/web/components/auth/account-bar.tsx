"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { linkClass } from "@/components/auth/ui";
import { Button } from "@/components/ui/button";
import { createClient } from "@/lib/supabase/client";

/** Signed-in address with the account actions. */
export function AccountBar() {
  const router = useRouter();
  const pathname = usePathname();
  const [email, setEmail] = useState("");
  // Only decides whether to show the link; the admin pages and API check the role themselves.
  const [isAdmin, setIsAdmin] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    void createClient()
      .auth.getClaims()
      .then(({ data }) => {
        setEmail(data?.claims.email ?? "");
        setIsAdmin(data?.claims.user_role === "admin");
      });
  }, []);

  const signOut = async () => {
    setLeaving(true);
    setFailed(false);
    // "local" signs out this browser only.
    const { error } = await createClient().auth.signOut({ scope: "local" });
    if (error) {
      setFailed(true);
      setLeaving(false);
      return;
    }
    router.replace("/login");
    router.refresh();
  };

  return (
    <nav aria-label="Tài khoản" className="ml-auto flex flex-wrap items-center justify-end gap-x-3 gap-y-1 text-sm lg:flex-nowrap">
      <span title={email} className="hidden max-w-40 min-w-0 truncate text-muted-foreground sm:inline xl:max-w-56">
        {email}
      </span>
      {isAdmin && !pathname.startsWith("/admin") && (
        <Link href="/admin" className={linkClass}>
          Quản trị
        </Link>
      )}
      <Link href="/account/password" className={`${linkClass} whitespace-nowrap`}>
        Đổi mật khẩu
      </Link>
      <Button variant="outline" className="h-9 px-3 sm:h-9" onClick={() => void signOut()} disabled={leaving}>
        {leaving ? "Đang đăng xuất…" : "Đăng xuất"}
      </Button>
      {failed && (
        <p role="alert" className="w-full text-right text-danger">
          Chưa đăng xuất được. Thử lại.
        </p>
      )}
    </nav>
  );
}
