// Ретранслятор: справжня адреса відвідувача й ключ, яким бот відрізняє його від сторонніх. Запуск: node tests/test_relay.mjs
import assert from "node:assert/strict";
import worker from "../relay/worker.js";

let seen;
globalThis.fetch = async (_url, init) => { seen = init.headers; return new Response("{}"); };
const SOVA = { get: async () => "https://x.trycloudflare.com" };
const ask = (env) => worker.fetch(new Request("https://relay/api/health", {
  headers: { "CF-Connecting-IP": "192.0.2.1", "X-Sova-Client-IP": "6.6.6.6", "X-Sova-Relay": "forged" },
}), { SOVA, ...env });

await ask({ RELAY_TOKEN: "secret" });
assert.equal(seen.get("X-Sova-Client-IP"), "192.0.2.1");
assert.equal(seen.get("X-Sova-Relay"), "secret");
await ask({});
assert.equal(seen.get("X-Sova-Relay"), null, "чужий заголовок не пересилається");
console.log("relay tests passed");
