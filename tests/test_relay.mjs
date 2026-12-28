// Ретранслятор: справжня адреса відвідувача й ключ, яким бот відрізняє його від сторонніх. Запуск: node tests/test_relay.mjs
import assert from "node:assert/strict";
import worker from "../relay/worker.js";

let seen;
globalThis.fetch = async (_url, init) => { seen = init.headers; return new Response("{}"); };
const store = new Map();
const pair = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const env = {
  SOVA: { get: async (k) => store.get(k) ?? null, put: async (k, v) => void store.set(k, v) },
  RELAY_PUBKEY: Buffer.from(await crypto.subtle.exportKey("raw", pair.publicKey)).toString("base64"),
};
const url = "https://x.trycloudflare.com", ts = Math.floor(Date.now() / 1000);
const announce = async (signed, body) => {
  const sig = Buffer.from(await crypto.subtle.sign("Ed25519", pair.privateKey, new TextEncoder().encode(signed))).toString("base64");
  return (await worker.fetch(new Request("https://relay/__sova/upstream", {
    method: "POST", body: JSON.stringify({ url, ts, sig, ...body }) }), env)).status;
};
const visit = () => worker.fetch(new Request("https://relay/api/health", {
  headers: { "CF-Connecting-IP": "192.0.2.1", "X-Sova-Client-IP": "6.6.6.6", "X-Sova-Relay": "forged" } }), env);

assert.equal(await announce(`${url}|${ts}`, {}), 200, "оголошення без ключа приймається");
await visit();
assert.equal(seen.get("X-Sova-Client-IP"), "192.0.2.1");
assert.equal(seen.get("X-Sova-Relay"), null, "чужий заголовок не пересилається");

assert.equal(await announce(`${url}|${ts}`, { token: "evil" }), 403, "ключ поза підписом відхиляється");
assert.equal(await announce(`${url}|${ts}|good`, { token: "good" }), 200);
await visit();
assert.equal(seen.get("X-Sova-Relay"), "good");

seen = null;
const preflight = await worker.fetch(new Request("https://relay/api/me", { method: "OPTIONS" }), env);
assert.equal(preflight.status, 204);
assert.match(preflight.headers.get("Access-Control-Allow-Headers"), /Authorization/, "* не охоплює Authorization");
assert.equal(seen, null, "дозвіл CORS не їде до бота");
console.log("relay tests passed");
