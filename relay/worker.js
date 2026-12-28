// Ретранслятор «Сови» на Cloudflare Workers: постійна HTTPS-адреса для сайту.
// Бот на SparkedHost відкриває тунель *.trycloudflare.com (адреса змінюється після перезапуску)
// і повідомляє її сюди, підписавши ключем Ed25519. Worker перевіряє підпис відкритим ключем бота
// (RELAY_PUBKEY у wrangler.toml) і пересилає всі запити сайту на актуальну адресу.
// Сам сайт теж відкривається звідси: /state/site/ (сторінки беруться з GitHub Pages).

const UPSTREAM_RE = /^https:\/\/([a-z0-9-]+\.trycloudflare\.com|sova-api\.family-castro\.fun)$/;  // тимчасовий або постійний тунель
const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Access-Control-Allow-Origin": "*" },
  });
}

async function verify(env, url, ts, sig, token) {
  if (!UPSTREAM_RE.test(url || "") || Math.abs(Date.now() / 1000 - Number(ts)) > 300) return false;
  const key = await crypto.subtle.importKey("raw", b64(env.RELAY_PUBKEY), { name: "Ed25519" }, false, ["verify"]);
  return crypto.subtle.verify({ name: "Ed25519" }, key, b64(sig), new TextEncoder().encode(token === undefined ? `${url}|${ts}` : `${url}|${ts}|${token}`));
}

// Сайт «Сови» з GitHub Pages: у частини людей сервери GitHub Pages недоступні, а Cloudflare працює.
const PAGES = "https://ageht-ua.github.io";

async function site(request, url) {
  if (!["GET", "HEAD"].includes(request.method)) return json({ error: "Method not allowed" }, 405);
  const headers = {};  // лише потрібне для кешу: токен відвідувача на GitHub не їде
  for (const h of ["Accept", "If-None-Match", "If-Modified-Since"]) if (request.headers.has(h)) headers[h] = request.headers.get(h);
  try {
    const resp = await fetch(PAGES + url.pathname + url.search, { method: request.method, headers, redirect: "manual" });
    const out = new Response(resp.body, resp);
    const to = resp.headers.get("Location");
    if (to) out.headers.set("Location", to.replace(PAGES, ""));
    // файли з ?v= міняють адресу з кожною версією; кеш на добу береже денний ліміт запитів Worker
    if (resp.ok && url.searchParams.has("v")) out.headers.set("Cache-Control", "public, max-age=86400");
    return out;
  } catch {
    return new Response("Сайт «Сови» тимчасово недоступний. Спробуйте за хвилину.", { status: 502, headers: { "Content-Type": "text/plain; charset=utf-8" } });
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === "/__sova/upstream") {
      if (request.method !== "POST") return json({ error: "Method not allowed" }, 405);
      const { url: upstream, ts, sig, token } = await request.json().catch(() => ({}));
      const ok = await verify(env, upstream, ts, sig, token).catch(() => false);
      if (!ok) return json({ error: "Bad signature" }, 403);
      await env.SOVA.put("upstream", upstream);
      if (token) await env.SOVA.put("token", token);
      return json({ ok: true });
    }

    if (url.pathname === "/__sova/status") {
      return json({ upstream: Boolean(await env.SOVA.get("upstream")) });
    }

    if (url.pathname === "/") return Response.redirect(new URL("/state/site/", url).href, 302);
    if (/^\/state(\/|$)/.test(url.pathname)) return site(request, url);

    // дозвіл CORS відповідаємо самі, без рейсу до бота; читати відповіді сторонні сайти все одно не зможуть — це вирішує бот
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: {
        "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Authorization, Content-Type",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS", "Access-Control-Max-Age": "7200" } });
    }

    const [upstream, token] = await Promise.all(["upstream", "token"].map((k) => env.SOVA.get(k, { cacheTtl: 30 })));
    if (!upstream) return json({ error: "Бот «Сова» зараз не на зв'язку. Спробуйте за хвилину." }, 503);

    // справжня адреса відвідувача: при пересиланні Cloudflare підміняє CF-Connecting-IP адресою самого ретранслятора
    const headers = new Headers(request.headers);
    headers.set("X-Sova-Client-IP", request.headers.get("CF-Connecting-IP") || "");
    headers.delete("X-Sova-Relay");
    if (token) headers.set("X-Sova-Relay", token);  // за ним бот вірить адресі вище
    const init = { method: request.method, headers, redirect: "manual" };
    if (!["GET", "HEAD"].includes(request.method)) {
      init.body = request.body;
      init.duplex = "half";
    }
    try {
      const resp = await fetch(upstream + url.pathname + url.search, init);
      return new Response(resp.body, resp);
    } catch {
      return json({ error: "Бот «Сова» не відповідає. Спробуйте за хвилину." }, 502);
    }
  },
};
