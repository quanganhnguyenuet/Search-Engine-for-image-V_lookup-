// Where the browser sends API calls, read when the page asks rather than when the app is built:
// a quick tunnel gets a new address on every start (scripts/publish_api_url.py publishes it).
//   API_PUBLIC_URL     a fixed address (a named tunnel), wins when set
//   API_URL_SOURCE     URL of the JSON {"api_url": ...} that publish_api_url.py writes
//   API_HOST_SUFFIXES  host names accepted, comma separated (default .trycloudflare.com):
//                      the browser sends its sign-in token to this address
// Nothing usable -> {"apiUrl": null}: the browser stays on this server's /api/v1 rewrite.

const CONFIG_TTL_MS = 15_000;
const SOURCE_TIMEOUT_MS = 2_500;

let cached: { apiUrl: string | null; at: number } | null = null;

function suffixes(): string[] {
  return (process.env.API_HOST_SUFFIXES || ".trycloudflare.com")
    .split(",")
    .map((s) => s.trim().toLowerCase().replace(/^\./, ""))
    .filter(Boolean);
}

/** The origin of ``raw`` when it is a bare https address on an accepted host, else null. */
function accepted(raw: unknown): string | null {
  if (typeof raw !== "string" || !raw) return null;
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" || url.username || url.password || url.search || url.hash) return null;
  if (url.pathname !== "/" && url.pathname !== "") return null;
  const host = url.hostname.toLowerCase();
  return suffixes().some((s) => host === s || host.endsWith(`.${s}`)) ? url.origin : null;
}

async function fromSource(source: string): Promise<string | null> {
  try {
    const response = await fetch(source, {
      cache: "no-store",
      signal: AbortSignal.timeout(SOURCE_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    const data: unknown = await response.json();
    return accepted((data as { api_url?: unknown } | null)?.api_url);
  } catch {
    return null;
  }
}

async function resolveApiUrl(): Promise<string | null> {
  const fixed = accepted(process.env.API_PUBLIC_URL);
  if (fixed) return fixed;
  const source = process.env.API_URL_SOURCE;
  if (!source) return null;
  if (cached && Date.now() - cached.at < CONFIG_TTL_MS) return cached.apiUrl;
  const apiUrl = await fromSource(source);
  // A failed read keeps the last good address rather than dropping to the slower rewrite.
  cached = { apiUrl: apiUrl ?? cached?.apiUrl ?? null, at: Date.now() };
  return cached.apiUrl;
}

export async function GET() {
  return Response.json(
    { apiUrl: await resolveApiUrl() },
    { headers: { "Cache-Control": "no-store" } },
  );
}
