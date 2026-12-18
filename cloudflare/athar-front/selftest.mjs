// node cloudflare/athar-front/selftest.mjs — Athar front door: app failover between our servers + metadata order (no network).
import assert from "node:assert/strict";
import worker, { appOrigins, serveApp, registryOrigins, _resetRegistry } from "../athar-front-worker.js";

const X = "https://3100-abc.instabox.tech", O = "https://athar.89-168-89-15.sslip.io", V = "https://ttbik.vercel.app/api/athar";
let plan = {}, calls = [];
globalThis.fetch = async (url, init = {}) => {
  calls.push([String(url), init.method || "GET"]);
  const host = Object.keys(plan).find((k) => String(url).startsWith(k));
  const act = host ? plan[host] : 200;
  if (act === "refuse") throw new TypeError("connection refused");
  if (act === "timeout") { const e = new Error("aborted"); e.name = "AbortError"; throw e; }
  if (act === 302) return new Response(null, { status: 302, headers: { location: host + "/ar/home" } });
  return new Response("from " + host, { status: act, headers: { "content-type": "text/plain" } });
};
const store = new Map();
globalThis.caches = { default: { match: async (k) => store.get(k.url)?.clone(), put: async (k, r) => { store.set(k.url, r); } } };
const env = { ATHAR_APP_ORIGINS: `${X}, ${O}/, http://bad.example, ${X}` };
const ctx = { waitUntil: () => {} };
const req = (p, init) => new Request("https://athar-meta.example.dev" + p, init);
const reset = (p) => { plan = p; calls = []; };

assert.deepEqual(appOrigins(env), [X, O]);
assert.deepEqual(appOrigins({}), [O]);

reset({ [X]: 200 });
let r = await worker.fetch(req("/ar"), env, ctx);
assert.equal(await r.text(), "from " + X); assert.equal(r.headers.get("x-athar-served-by"), "app-1");

reset({ [X]: 409, [O]: 200 });                       // InstaBox in cooldown → Oracle
r = await worker.fetch(req("/ar?x=1"), env, ctx);
assert.equal(await r.text(), "from " + O); assert.equal(calls[1][0], O + "/ar?x=1");

reset({ [X]: "timeout", [O]: 200 });                 // a read is retried after a timeout
r = await serveApp(req("/tonconnect-manifest.json"), env);
assert.equal(r.status, 200);

reset({ [X]: "timeout", [O]: 200 });                 // a write is NOT replayed after a timeout
r = await serveApp(req("/api/x", { method: "POST", body: "{}" }), env);
assert.equal(r.status, 504); assert.equal(calls.length, 1);

reset({ [X]: "refuse", [O]: 200 });                  // a write the first server never took goes on
r = await serveApp(req("/api/x", { method: "POST", body: "{}" }), env);
assert.equal(r.status, 200); assert.equal(calls.length, 2);

reset({ [X]: 500, [O]: 200 });                       // an app error is the answer, not a failover
r = await serveApp(req("/ar"), env);
assert.equal(r.status, 500); assert.equal(calls.length, 1);

reset({ [X]: 409, [O]: 503 });                       // all down → the last server's answer
r = await serveApp(req("/ar"), env);
assert.equal(r.status, 503);

reset({ [X]: 302 });                                  // redirects stay on the front door
r = await serveApp(req("/"), env);
assert.equal(r.headers.get("location"), "https://athar-meta.example.dev/ar/home");

reset({ [X]: 409, [O]: 200 });                       // metadata: our servers in order, then the mirror
r = await worker.fetch(req("/collection"), env, ctx);
assert.equal(await r.text(), "from " + O); assert.deepEqual(calls.map((c) => c[0]), [X + "/api/collection", O + "/api/collection"]);
reset({ [X]: 409, [O]: 503, [V]: 200 });
store.clear();
r = await worker.fetch(req("/m/7.json"), env, ctx);
assert.equal(calls.at(-1)[0], V + "/m/7.json");
reset({});
r = await worker.fetch(req("/m/7.json", { method: "POST", body: "x" }), env, ctx);
assert.equal(r.status, 405);                          // metadata stays read-only
console.log("athar-front: all checks passed");

// the view-only Lightning backup from the registry: last, and only while ready, fresh and a tunnel address
const L = "https://a-b-c.trycloudflare.com", REG = "https://raw.githubusercontent.com/jonsnow-org/ttbik/model-endpoints/";
const regEnv = { ...env, ATHAR_REGISTRY_ORIGINS: "lightning-athar" };
const realFetch = globalThis.fetch;
const withReg = (rec) => { globalThis.fetch = async (url, init) => (String(url).startsWith(REG) ? new Response(JSON.stringify(rec), { status: 200 }) : realFetch(url, init)); };
_resetRegistry(); withReg({ url: L, phase: "ready", t: Date.now() / 1000 });
assert.deepEqual(await registryOrigins(regEnv), [L]);
for (const rec of [{ url: L, phase: "starting", t: Date.now() / 1000 }, { url: L, phase: "ready", t: Date.now() / 1000 - 700 }, { url: "https://evil.example.com", phase: "ready", t: Date.now() / 1000 }]) {
  _resetRegistry(); withReg(rec); assert.deepEqual(await registryOrigins(regEnv), []);
}
_resetRegistry(); withReg({ url: L, phase: "ready", t: Date.now() / 1000 });
reset({ [X]: 409, [O]: "refuse", [L]: 200 });       // InstaBox and Oracle down -> the Lightning backup answers the read
r = await serveApp(req("/ar"), regEnv);
assert.equal(await r.text(), "from " + L); assert.equal(r.headers.get("x-athar-served-by"), "app-3");
_resetRegistry(); globalThis.fetch = realFetch;
assert.deepEqual(await registryOrigins(env), []);    // unset = nothing changes
console.log("athar-front registry backup: ok");
