import { createClient } from "@/lib/supabase/client";

const EXPIRY_BUFFER_MS = 60_000;

let cachedSession: { token: string; expiresAtMs: number } | null = null;
let subscribed = false;

function ensureAuthListener() {
  if (subscribed || typeof window === "undefined") return;
  subscribed = true;
  createClient().auth.onAuthStateChange((_event, session) => {
    cachedSession =
      session?.access_token && session.expires_at
        ? { token: session.access_token, expiresAtMs: session.expires_at * 1000 }
        : null;
  });
}

async function getAccessToken(forceRefresh = false): Promise<string | null> {
  ensureAuthListener();
  if (!forceRefresh && cachedSession && cachedSession.expiresAtMs - Date.now() > EXPIRY_BUFFER_MS) {
    return cachedSession.token;
  }
  const { data } = await createClient().auth.getSession();
  const session = data.session;
  cachedSession =
    session?.access_token && session.expires_at
      ? { token: session.access_token, expiresAtMs: session.expires_at * 1000 }
      : null;
  return session?.access_token ?? null;
}

let runtimeBase: Promise<string> | null = null;

/** The API's own address for same-origin /api/v1 paths, asked of the web server once per page
 * load (app/api/runtime-config): calling the tunnel directly skips the web server's rewrite,
 * a round trip through Render on every search. "" keeps the rewrite. */
function apiBase(): Promise<string> {
  if (typeof window === "undefined") return Promise.resolve("");
  runtimeBase ??= fetch("/api/runtime-config", { cache: "no-store" })
    .then((response) => (response.ok ? response.json() : null))
    .then((data: { apiUrl?: unknown } | null) => {
      const base = typeof data?.apiUrl === "string" ? data.apiUrl.replace(/\/$/, "") : "";
      if (base) {
        // Open the TLS connection before the first search needs it.
        const link = document.createElement("link");
        link.rel = "preconnect";
        link.href = base;
        link.crossOrigin = "";
        document.head.appendChild(link);
      }
      return base;
    })
    .catch(() => "");
  return runtimeBase;
}

if (typeof window !== "undefined") void apiBase();

/** ``url`` itself, or on the API's runtime address when it is a same-origin /api/v1 path. */
async function send(url: string, init: RequestInit): Promise<Response> {
  const base = url.startsWith("/api/v1/") ? await apiBase() : "";
  if (!base) return fetch(url, init);
  try {
    return await fetch(`${base}${url}`, init);
  } catch (error) {
    // Unreachable or refused by CORS: use the rewrite for the rest of this page load rather
    // than paying the failed attempt on every call.
    if (!(error instanceof TypeError)) throw error;
    runtimeBase = Promise.resolve("");
    return fetch(url, init);
  }
}

/** fetch for the API routes that need a signed-in user. */
export async function authFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const token = await getAccessToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let response = await send(url, { ...init, headers });
  if (response.status === 401 && cachedSession) {
    cachedSession = null;
    const fresh = await getAccessToken(true);
    if (fresh && fresh !== token) {
      headers.set("Authorization", `Bearer ${fresh}`);
      response = await send(url, { ...init, headers });
    }
  }
  if (response.status === 401) {
    throw new Error(
      "Máy chủ tìm kiếm không chấp nhận phiên đăng nhập này. Hãy đăng xuất rồi đăng nhập lại.",
    );
  }
  return response;
}
