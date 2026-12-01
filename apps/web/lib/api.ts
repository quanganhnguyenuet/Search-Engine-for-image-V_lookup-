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

/** fetch for the API routes that need a signed-in user. */
export async function authFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const token = await getAccessToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let response = await fetch(url, { ...init, headers });
  if (response.status === 401 && cachedSession) {
    cachedSession = null;
    const fresh = await getAccessToken(true);
    if (fresh && fresh !== token) {
      headers.set("Authorization", `Bearer ${fresh}`);
      response = await fetch(url, { ...init, headers });
    }
  }
  if (response.status === 401) {
    throw new Error(
      "Máy chủ tìm kiếm không chấp nhận phiên đăng nhập này. Hãy đăng xuất rồi đăng nhập lại.",
    );
  }
  return response;
}
