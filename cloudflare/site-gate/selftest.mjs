// Run: node cloudflare/site-gate/selftest.mjs   (no network: fake origins, fake KV)
import assert from "node:assert/strict";
import gate, { _state, _reg, extraOrigins, planChain, registryOrigins, oracleOff } from "./worker.js";

const kvData = new Map();
const env = { GATE: { get: async (k) => kvData.get(k) ?? null, put: async (k, v) => { kvData.set(k, v); } } };
const P = "https://89-168-89-15.sslip.io", S = "https://ttbik.vercel.app", X = "https://3000-abc.instabox.tech", M = "https://x--web.modal.run";
const NONCE = "a".repeat(32);
const L = "https://abc-def.trycloudflare.com";
let calls = [], script = {};
globalThis.fetch = async (url, init = {}) => {
  const u = String(url);
  calls.push({ url: u, method: init.method || "GET", body: init.body, headers: init.headers });
  const o = u.startsWith(P) ? "oracle" : u.startsWith(X) ? "instabox" : u.startsWith(M) ? "modal" : u.startsWith("https://raw.githubusercontent.com/") ? "registry" : u.startsWith(L) ? "lightning" : "vercel";
  const s = script[o] ?? (() => new Response(o + " ok"));
  return s(u, init);
};
const ctx = { waitUntil: (p) => p };
const reset = (mode = "auto") => { calls = []; script = {}; kvData.clear(); kvData.set("mode", mode); _state.modeAt = 0; _state.downUntil = 0; _state.until = 0; _state.standbyPausedUntil = 0; _state.down = {}; };
const get = (path, init, e = env) => gate.fetch(new Request("https://gate.test" + path, init), e, ctx);
const hdr = (i) => new Headers(calls[i].headers);

// a tiny in-memory Cache API for the icon tests
const store = new Map();
globalThis.caches = { default: { match: async (r) => { const v = store.get(r.url); return v ? v.clone() : undefined; }, put: async (r, v) => { store.set(r.url, v.clone()); } } };
const WEBP = (u) => new Response(new Uint8Array([82, 73, 70, 70, 1, 2, 3, 4, 87, 69, 66, 80]), { headers: { "content-type": "image/webp" } });

// --- forwarding
reset();
let r = await get("/hello?x=1");
assert.equal(await r.text(), "oracle ok"); assert.equal(r.headers.get("x-gate-origin"), "oracle");
assert.equal(calls[0].url, P + "/hello?x=1");
assert.equal(hdr(0).get("x-forwarded-host"), "gate.test"); assert.equal(hdr(0).get("x-gate-served"), "oracle"); assert.equal(hdr(0).get("x-gate-failover"), null);

// Vercel is the standby: its outage must not affect requests while Oracle is healthy.
reset();
script.vercel = () => { throw new TypeError("vercel unavailable"); };
r = await get("/during-vercel-outage");
assert.equal(await r.text(), "oracle ok");
assert.equal(r.headers.get("x-gate-origin"), "oracle");
assert.equal(calls.length, 1, "a healthy primary must not contact the failed standby");
assert.ok(calls[0].url.startsWith(P));

// If both origins are down, return an explicit upstream error rather than a false success.
reset();
script.oracle = () => { throw new TypeError("oracle unavailable"); };
script.vercel = () => { throw new TypeError("vercel unavailable"); };
r = await get("/both-origins-down");
assert.equal(r.status, 502);
assert.equal(calls.length, 3, "Oracle twice (one quick retry), then the standby");

// a one-second blip on Oracle (Cloudflare 530 / refused once) is retried and does NOT fail over or alert
reset(); { let n = 0; script.oracle = () => (n++ === 0 ? new Response("err", { status: 530 }) : new Response("oracle ok")); }
r = await get("/blip"); assert.equal(await r.text(), "oracle ok"); assert.equal(r.headers.get("x-gate-origin"), "oracle");
assert.equal(calls.length, 2); assert.equal(_state.downUntil, 0, "a blip does not mark Oracle down");
// writes are never replayed
reset(); script.oracle = () => new Response("err", { status: 530 });
r = await get("/w", { method: "POST", body: "x" }); assert.equal(calls.filter((c) => c.url.startsWith(P)).length, 1, "a POST reaches Oracle once");

reset(); script.oracle = () => { throw new TypeError("refused"); };
r = await get("/a"); assert.equal(await r.text(), "vercel ok"); assert.equal(r.headers.get("x-gate-origin"), "vercel");
assert.equal(hdr(2).get("x-gate-failover"), "1", "the standby is told it is serving because Oracle is down");
assert.ok(_state.downUntil > Date.now());
calls = []; await get("/b"); assert.equal(calls[0].url, S + "/b", "primary is skipped while marked down");
assert.equal(hdr(0).get("x-gate-failover"), "1");

reset(); script.oracle = () => new Response("bad gateway", { status: 502 });
r = await get("/x"); assert.equal(await r.text(), "vercel ok");

// Cloudflare's own «Error 1016 Origin DNS error» (HTTP 530) and the other 520-530 pages are "the primary is down": the standby answers (owner saw 1016 inside the Mini App)
for (const code of [520, 522, 523, 530]) {
  reset(); script.oracle = () => new Response("error code: 1016", { status: code });
  r = await get("/coder-app"); assert.equal(await r.text(), "vercel ok", "status " + code + " falls back to the standby");
}
reset(); script.oracle = () => new Response("error code: 1016", { status: 530 }); await get("/x"); r = await get("/y"); assert.equal(calls.filter((c) => c.url.startsWith("https://89-168-89-15")).length, 2, "Oracle is asked twice for /x (one quick retry), then skipped for a while after a 530");

reset(); script.oracle = () => new Response("boom", { status: 500 });
r = await get("/x"); assert.equal(r.status, 500); assert.equal(calls.length, 1, "an application error is not retried elsewhere");

reset(); script.oracle = () => { const e = new Error("t"); e.name = "AbortError"; throw e; };
r = await get("/hook", { method: "POST", body: "{}" }); assert.equal(r.status, 504); assert.equal(calls.length, 1, "a timed-out write is never replayed");

reset(); script.oracle = () => { throw new TypeError("refused"); };
r = await get("/hook", { method: "POST", body: '{"u":1}', headers: { "x-telegram-bot-api-secret-token": "s" } });
assert.equal(await r.text(), "vercel ok"); assert.equal(calls[1].body.byteLength, 7, "body replayed on the standby");
assert.equal(hdr(1).get("x-telegram-bot-api-secret-token"), "s");

reset("vercel"); await get("/m"); assert.equal(calls.length, 1); assert.ok(calls[0].url.startsWith(S));
reset("oracle"); script.oracle = () => { throw new TypeError("refused"); };
r = await get("/m"); assert.equal(r.status, 502); assert.equal(calls.length, 1, "oracle-only mode never falls back");

reset(); script.oracle = () => new Response(null, { status: 302, headers: { location: P + "/login?next=/a" } });
r = await get("/p"); assert.equal(r.headers.get("location"), "https://gate.test/login?next=/a");

reset(); script.oracle = () => new Response("missing", { status: 404 });
r = await get("/_next/static/chunks/a.js"); assert.equal(await r.text(), "vercel ok", "a static file missing on one build is asked of the other");

reset(); r = await get("/api/media-stream?id=1");
assert.equal(r.status, 307); assert.equal(r.headers.get("location"), P + "/api/media-stream?id=1"); assert.equal(calls.length, 0, "streams are redirected, never carried");
reset("vercel"); r = await get("/api/media-stream?id=1"); assert.equal(r.headers.get("location"), S + "/api/media-stream?id=1");

// a client can never forge the gate's own headers
reset(); await get("/z", { headers: { "x-gate-failover": "1", "x-gate-served": "vercel" } });
assert.equal(hdr(0).get("x-gate-failover"), null); assert.equal(hdr(0).get("x-gate-served"), "oracle");

// --- the public state and the nonce flow (no secret anywhere)
reset();
r = await get("/__gate"); assert.equal(r.status, 200); assert.match(await r.text(), /Gate/);
r = await get("/__gate/state"); let j = await r.json(); assert.equal(j.mode, "auto"); assert.equal(j.kv, true);

script.oracle = (u) => u.includes("/api/ops/gate-verify") ? Response.json({ ok: true, action: "mode:vercel" }) : new Response("x");
r = await get("/__gate/apply", { method: "POST", body: JSON.stringify({ nonce: NONCE }) }); j = await r.json();
assert.equal(r.status, 200); assert.equal(j.mode, "vercel"); assert.equal(kvData.get("mode"), "vercel"); assert.ok(Number(kvData.get("until")) > Date.now());
assert.ok(calls.some((c) => c.url === P + "/api/ops/gate-verify?nonce=" + NONCE));
calls = []; await get("/after"); assert.ok(calls[0].url.startsWith(S), "the new mode applies at once");

// a nonce the servers do not know changes nothing
reset(); script.oracle = () => Response.json({ ok: false }); script.vercel = () => Response.json({ ok: false });
r = await get("/__gate/apply", { method: "POST", body: JSON.stringify({ nonce: NONCE }) }); assert.equal(r.status, 403); assert.equal(kvData.get("mode"), "auto");
// malformed nonce is refused before any server is asked
reset(); r = await get("/__gate/apply", { method: "POST", body: JSON.stringify({ nonce: "../x" }) }); assert.equal(r.status, 400); assert.equal(calls.length, 0);
// an unrelated action is not a mode
reset(); script.oracle = () => Response.json({ ok: true, action: "env-window" });
r = await get("/__gate/apply", { method: "POST", body: JSON.stringify({ nonce: NONCE }) }); assert.equal(r.status, 403);
// Oracle down: the other server (same database) answers the verification
reset(); script.oracle = () => new Response("down", { status: 502 }); script.vercel = () => Response.json({ ok: true, action: "mode:auto" });
r = await get("/__gate/apply", { method: "POST", body: JSON.stringify({ nonce: NONCE }) }); assert.equal(r.status, 200);

// a pinned mode returns to auto after its time
reset("vercel"); kvData.set("until", String(Date.now() - 1000));
calls = []; await get("/exp"); assert.ok(calls[0].url.startsWith(P), "an expired pin is auto again (Oracle first)");

// optional key path still works when a GATE_KEY exists, and is closed when it does not
reset(); r = await get("/__gate/status"); assert.equal(r.status, 401);
const keyed = { ...env, GATE_KEY: "k3y" };
r = await get("/__gate/mode", { method: "POST", headers: { "x-gate-key": "k3y" }, body: JSON.stringify({ mode: "oracle" }) }, keyed); assert.equal(r.status, 200); assert.equal(kvData.get("mode"), "oracle");
r = await get("/__gate/mode", { method: "POST", headers: { "x-gate-key": "nope" }, body: JSON.stringify({ mode: "vercel" }) }, keyed); assert.equal(r.status, 401);
// --- the coin icon: never fails
const ICON = "/api/zenobia/znbt/icon";
store.clear(); reset(); script.oracle = WEBP;
r = await get(ICON); assert.equal(r.headers.get("content-type"), "image/webp"); assert.equal(r.headers.get("x-gate-origin"), "oracle"); assert.equal((await r.arrayBuffer()).byteLength, 12);
calls = []; r = await get(ICON); assert.equal(r.headers.get("x-gate-origin"), "kept-fresh"); assert.equal(calls.length, 0, "a fresh copy spares the servers");
// both servers down, an old copy exists -> the old copy
for (const v of store.values()) { /* age the kept copy */ }
store.set("https://znbt-icon.invalid/icon", new Response(new Uint8Array([1, 2, 3]), { headers: { "x-kept-at": String(Math.floor(Date.now() / 1000) - 3600) } }));
reset(); script.oracle = () => { throw new TypeError("down"); }; script.vercel = () => new Response("nope", { status: 502 });
r = await get(ICON); assert.equal(r.headers.get("x-gate-origin"), "kept-old"); assert.equal((await r.arrayBuffer()).byteLength, 3);
// nothing kept and both down -> the picture inside the Worker (a real webp)
store.clear(); r = await get(ICON); assert.equal(r.headers.get("x-gate-origin"), "builtin");
const bytes = new Uint8Array(await r.arrayBuffer()); assert.equal(String.fromCharCode(...bytes.slice(0, 4)), "RIFF"); assert.equal(String.fromCharCode(...bytes.slice(8, 12)), "WEBP");
// a server answering with something that is not an image is not trusted as the icon
store.clear(); reset(); script.oracle = () => new Response("<html>", { headers: { "content-type": "text/html" } }); script.vercel = () => WEBP();
r = await get(ICON); assert.equal(r.headers.get("x-gate-origin"), "vercel");

// The standby (Vercel) is paused and answers 402: the gate must never show that to visitors, must remember it, and must wait for Oracle instead.
reset();
script.oracle = () => new Response("down", { status: 502 });
script.vercel = () => new Response("paused", { status: 402 });
r = await get("/during-paused-standby-and-oracle-blip");
assert.equal(r.status, 503, "a 402 from the paused standby is replaced by the update page");
assert.equal(r.headers.get("retry-after"), "5");
assert.ok(_state.standbyPausedUntil > Date.now(), "the paused standby is remembered");
reset();
_state.standbyPausedUntil = Date.now() + 60_000;
r = await get("/with-paused-standby");
assert.equal(await r.text(), "oracle ok");
assert.ok(calls.every((c) => c.url.startsWith(P)), "a known-paused standby is never contacted");
reset();
_state.downUntil = Date.now() + 30_000; // oracle was marked down, so vercel is asked first...
script.vercel = () => new Response("paused", { status: 402 });
r = await get("/down-then-paused");
assert.equal(await r.text(), "oracle ok", "...its 402 sends the request back to Oracle");
_state.standbyPausedUntil = 0;

// owner 2026-11-29: with STANDBY=off Vercel (banned, HTTP 402) is never contacted: not on a failure, not when Oracle is marked down, not in a pinned "vercel" mode.
const offEnv = { ...env, STANDBY: "off" };
reset();
script.oracle = () => new Response("down", { status: 502 });
r = await get("/oracle-fails", undefined, offEnv);
assert.ok(calls.length >= 1 && calls.every((c) => c.url.startsWith(P)), "standby off: only Oracle is ever asked, even when it fails");
reset(); _state.downUntil = Date.now() + 30_000;
r = await get("/oracle-marked-down", undefined, offEnv);
assert.equal(await r.text(), "oracle ok"); assert.ok(calls.every((c) => c.url.startsWith(P)));
reset("vercel");
r = await get("/pinned-vercel", undefined, offEnv);
assert.equal(await r.text(), "oracle ok", "a pinned vercel mode is ignored when the standby is off"); assert.ok(calls.every((c) => c.url.startsWith(P)));


// 2026-12-12: scheduled jobs (/api/cron/*, /api/media-cleanup) are never replayed on the standby, even when Oracle fails
reset();
script.oracle = () => new Response("down", { status: 502 });
script.vercel = () => new Response("vercel ran the job", { status: 200 });
r = await get("/api/cron/telegram-post");
assert.ok(calls.every((c) => c.url.startsWith(P)), "a cron job is only ever sent to Oracle");
assert.notEqual(await r.text(), "vercel ran the job");
reset();
r = await get("/api/media-cleanup");
assert.equal(await r.text(), "oracle ok", "a healthy Oracle still serves the job");

// 2026-12-13: Oracle deleted. A page must not wait 20 s for it: Oracle gets 8 s when a standby exists, the failure is remembered for 2 min and shared through KV
reset();
let sawTimeout = 0;
script.oracle = (u, init) => { sawTimeout = (init.signal ? 1 : 0); const e = new Error("t"); e.name = "AbortError"; throw e; };
r = await get("/");
assert.equal(await r.text(), "vercel ok", "a page whose Oracle times out is served by the standby");
assert.ok(kvData.get("down_until") && Number(kvData.get("down_until")) > Date.now() + 100_000, "the outage is shared with every instance through KV");
calls = []; script.oracle = () => new Response("should not be asked", { status: 200 });
r = await get("/");
assert.equal(await r.text(), "vercel ok", "while Oracle is marked down the next page goes straight to the standby");
assert.ok(calls.every((c) => !c.url.startsWith(P)), "Oracle is not asked again inside the window");

// 2026-12-15 (owner): servers of our own in front of Oracle (InstaBox now, Modal later), Vercel the last standby
const xEnv = { ...env, EXTRA_ORIGINS: "instabox=" + X + ", modal=" + M + ", bad name=https://e.x, oracle=https://evil.x, junk=http://plain.x" };
assert.deepEqual(extraOrigins(xEnv), [["instabox", X], ["modal", M]], "only well-formed https extras, never a second oracle/vercel");
reset(); r = await get("/p1", undefined, xEnv);
assert.equal(await r.text(), "instabox ok"); assert.equal(r.headers.get("x-gate-origin"), "instabox"); assert.equal(calls.length, 1);
assert.equal(hdr(0).get("x-gate-failover"), null, "the first server serving is not a failover");
// InstaBox asleep in its forced cooldown (409): Modal answers at once, InstaBox is remembered as down (and shared through KV)
reset(); script.instabox = () => new Response("machine_cooldown", { status: 409 });
r = await get("/p2", undefined, xEnv); assert.equal(await r.text(), "modal ok");
assert.equal(hdr(1).get("x-gate-failover"), "1"); assert.ok(_state.down.instabox > Date.now() + 100_000); assert.ok(Number(kvData.get("down_until_instabox")) > Date.now());
calls = []; r = await get("/p3", undefined, xEnv); assert.equal(await r.text(), "modal ok"); assert.ok(calls.every((c) => !c.url.startsWith(X)), "a sleeping InstaBox is skipped");
// every server of ours down -> the standby, then ours again as a last try
reset(); for (const k of ["instabox", "modal", "oracle"]) script[k] = () => { throw new TypeError("refused"); };
r = await get("/p4", undefined, xEnv); assert.equal(await r.text(), "vercel ok");
assert.deepEqual(planChain("auto", ["instabox", "modal", "oracle"], new Set(["instabox", "oracle"])), ["modal", "vercel", "instabox", "oracle"]);
assert.deepEqual(planChain("auto", ["oracle"], new Set()), ["oracle", "vercel"], "one server: the old order");
assert.deepEqual(planChain("auto", ["oracle"], new Set(["oracle"])), ["vercel", "oracle"]);
// an application error (500) on InstaBox is not retried elsewhere; a write that timed out is never replayed
reset(); script.instabox = () => new Response("boom", { status: 500 }); r = await get("/p5", undefined, xEnv); assert.equal(r.status, 500); assert.equal(calls.length, 1);
reset(); script.instabox = () => { const e = new Error("t"); e.name = "AbortError"; throw e; };
r = await get("/hook", { method: "POST", body: "{}" }, xEnv); assert.equal(r.status, 504); assert.equal(calls.length, 1);
// a job goes to ONE server of ours (the first not marked down), never to the standby
reset(); r = await get("/api/cron/x", undefined, xEnv); assert.equal(await r.text(), "instabox ok");
reset(); _state.down.instabox = Date.now() + 60_000; script.modal = () => new Response("down", { status: 503 });
r = await get("/api/cron/x", undefined, xEnv); assert.ok(calls.length === 1 && calls[0].url.startsWith(M), "a job that may have run (503) is never replayed");
// 2026-12-27 (owner): a job passes to the next server of ours ONLY when the first one never received it
const ALTARE_STOPPED = '<!doctype html><title>This app isn’t responding</title><p>The server behind this domain is stopped or isn’t listening on its port.</p>';
reset(); script.instabox = () => new Response(ALTARE_STOPPED, { status: 502, headers: { "content-type": "text/html" } });
r = await get("/api/cron/telegram-post", undefined, xEnv); assert.equal(await r.text(), "modal ok", "a stopped app (platform page) passes the job to the next server");
assert.ok(calls.filter((c) => c.url.startsWith(X)).length <= 2, "the stopped server gets at most one quick second try"); assert.ok(!calls.some((c) => c.url.startsWith(S)), "never the standby");
assert.ok(Number(kvData.get("down_until_instabox")) > Date.now(), "the stopped server is skipped by every instance for a while");
calls = []; r = await get("/api/cron/telegram-post", undefined, xEnv); assert.equal(await r.text(), "modal ok"); assert.ok(!calls.some((c) => c.url.startsWith(X)), "next job goes straight to the next server");
reset(); script.instabox = () => new Response("", { status: 502 }); r = await get("/api/cron/x", undefined, xEnv); assert.equal(await r.text(), "modal ok", "an empty 502 from the proxy: not received");
reset(); script.instabox = () => new Response("err", { status: 522 }); r = await get("/api/cron/x", undefined, xEnv); assert.equal(await r.text(), "modal ok", "Cloudflare could not connect: not received");
reset(); script.instabox = () => { throw new TypeError("refused"); }; r = await get("/api/cron/x", undefined, xEnv); assert.equal(await r.text(), "modal ok", "a refused connection: not received");
reset(); script.instabox = () => new Response("asleep", { status: 409 }); r = await get("/api/cron/x", undefined, xEnv); assert.equal(await r.text(), "modal ok", "a sleeping InstaBox: not received");
reset(); script.instabox = () => new Response("Bad gateway from the app", { status: 502 }); r = await get("/api/cron/x", undefined, xEnv);
assert.equal(r.status, 502); assert.equal(calls.length, 1, "a 502 with an app's own body may have run: never replayed");
for (const st of [503, 504, 520, 524]) { reset(); script.instabox = () => new Response("x", { status: st }); r = await get("/api/cron/x", undefined, xEnv); assert.equal(r.status, st); assert.equal(calls.length, 1, st + ": the job may have run, never replayed"); }
reset(); script.instabox = () => { const e = new Error("t"); e.name = "AbortError"; throw e; }; r = await get("/api/cron/x", undefined, xEnv);
assert.equal(r.status, 504); assert.equal(calls.length, 1, "a job that timed out is never replayed anywhere");
reset(); _state.standbyPausedUntil = Date.now() + 60_000; script.instabox = () => { const e = new Error("t"); e.name = "AbortError"; throw e; }; script.modal = () => { throw new TypeError("refused"); }; script.oracle = () => { throw new TypeError("refused"); };
r = await get("/api/cron/x", undefined, xEnv); assert.equal(calls.filter((c) => c.url.startsWith(X)).length, 1, "a timed-out job is not re-sent while waiting for a restart");
reset(); _state.standbyPausedUntil = Date.now() + 60_000; for (const k of ["instabox", "modal", "oracle"]) script[k] = () => new Response("x", { status: 503 });
r = await get("/api/cron/x", undefined, xEnv); assert.equal(calls.length, 1, "a job answered 503 is not re-sent while waiting for a restart");
// a pinned server keeps every job, even when it is stopped
reset("instabox"); script.instabox = () => new Response(ALTARE_STOPPED, { status: 502 }); r = await get("/api/cron/x", undefined, xEnv); assert.equal(r.status, 502); assert.equal(calls.length, 1);
// pin a server of ours through a nonce; an unknown name is refused
reset("instabox"); r = await get("/pinned", undefined, xEnv); assert.equal(await r.text(), "instabox ok");
reset(); script.instabox = (u) => u.includes("gate-verify") ? Response.json({ ok: true, action: "mode:modal" }) : new Response("x");
r = await get("/__gate/apply", { method: "POST", body: JSON.stringify({ nonce: NONCE }) }, xEnv); assert.equal(r.status, 200); assert.equal(kvData.get("mode"), "modal");
reset(); script.instabox = () => Response.json({ ok: true, action: "mode:nosuch" });
r = await get("/__gate/apply", { method: "POST", body: JSON.stringify({ nonce: NONCE }) }, xEnv); assert.equal(r.status, 403);
// the public state lists the servers
reset(); j = await (await get("/__gate/state", undefined, xEnv)).json(); assert.deepEqual(j.servers, ["instabox", "modal", "oracle"]); assert.deepEqual(j.effective, ["instabox", "modal", "oracle", "vercel"]);
// without EXTRA_ORIGINS nothing changed: Oracle first
reset(); r = await get("/p6"); assert.equal(await r.text(), "oracle ok");
// 2026-12-15: the idempotent payment sweep may fail over; every other job still may not
reset();
script.oracle = () => new Response("down", { status: 502 });
script.vercel = () => new Response("vercel swept", { status: 200 });
r = await get("/api/cron/auto-money");
assert.equal(await r.text(), "vercel swept", "auto-money runs on the standby when Oracle is down");
// 2026-12-15 (owner): VERCEL_FIRST = Vercel is the primary, then InstaBox, then Oracle; each one that falls passes to the next
const vEnv = { ...env, EXTRA_ORIGINS: "instabox=" + X, VERCEL_FIRST: "on" };
reset(); r = await get("/v1", undefined, vEnv); assert.equal(await r.text(), "vercel ok"); assert.equal(calls.length, 1);
assert.equal(hdr(0).get("x-gate-failover"), null);
reset(); script.vercel = () => new Response("down", { status: 503 }); r = await get("/v2", undefined, vEnv);
assert.equal(await r.text(), "instabox ok"); assert.ok(_state.down.vercel > Date.now(), "a failed Vercel is remembered");
r = await get("/v2b", undefined, vEnv); assert.equal(await r.text(), "instabox ok"); assert.ok(!calls.slice(2).some((c) => c.url.startsWith(S)), "Vercel is skipped while marked down");
reset(); script.vercel = () => new Response("paused", { status: 402 }); r = await get("/v3", undefined, vEnv); assert.equal(await r.text(), "instabox ok");
reset(); script.vercel = () => { throw new TypeError("refused"); }; script.instabox = () => new Response("asleep", { status: 409 });
r = await get("/v4", undefined, vEnv); assert.equal(await r.text(), "oracle ok"); assert.equal(hdr(2).get("x-gate-failover"), "1");
reset(); r = await get("/api/cron/x", undefined, vEnv); assert.equal(await r.text(), "instabox ok", "jobs stay on our own servers");
reset(); r = await get("/api/media-stream/1", undefined, vEnv); assert.ok(r.headers.get("location").startsWith(X), "streams stay on our own servers");
reset(); script.vercel = () => { const e = new Error("t"); e.name = "AbortError"; throw e; };
r = await get("/hook", { method: "POST", body: "{}" }, vEnv); assert.equal(r.status, 504); assert.equal(calls.length, 1, "a write that timed out on Vercel is never replayed");
reset(); j = await (await get("/__gate/state", undefined, vEnv)).json(); assert.deepEqual(j.effective, ["vercel", "instabox", "oracle"]); assert.equal(j.vercelFirst, true);
assert.deepEqual(planChain("auto", ["instabox", "oracle"], new Set(["vercel"]), false, false, true), ["instabox", "oracle", "vercel"]);
assert.deepEqual(planChain("auto", ["instabox", "oracle"], new Set(), true, false, true), ["instabox", "oracle"], "a paused Vercel is not asked");
// 2026-12-16 (owner): Lightning is the last backup; its tunnel address comes from the model registry, only while ready and fresh
const rEnv = { ...env, EXTRA_ORIGINS: "instabox=" + X, VERCEL_FIRST: "on", REGISTRY_ORIGINS: "lightning=lightning-site" };
assert.deepEqual(registryOrigins(rEnv), [["lightning", "lightning-site"]]);
assert.deepEqual(registryOrigins({ REGISTRY_ORIGINS: "oracle=x,bad name=y,ok=../etc" }), []);
const regRec = (o) => () => Response.json({ url: L, phase: "ready", t: Math.floor(Date.now() / 1000), ...o });
reset(); _reg.at = 0; _reg.live = {}; script.registry = regRec({});
script.vercel = () => new Response("down", { status: 503 }); script.instabox = () => new Response("asleep", { status: 409 }); script.oracle = () => { throw new TypeError("refused"); };
r = await get("/r1", undefined, rEnv); assert.equal(await r.text(), "lightning ok", "all others down: Lightning serves");
j = await (await get("/__gate/state", undefined, rEnv)).json(); assert.ok(j.servers.includes("lightning"));
reset(); _reg.at = 0; _reg.live = {}; script.registry = regRec({}); r = await get("/r2", undefined, rEnv); assert.equal(await r.text(), "vercel ok", "Vercel first while it is up");
reset(); _reg.at = 0; _reg.live = {}; script.registry = regRec({ t: 1 }); j = await (await get("/__gate/state", undefined, rEnv)).json(); assert.ok(!j.servers.includes("lightning"), "a stale record is not used");
reset(); _reg.at = 0; _reg.live = {}; script.registry = regRec({ phase: "booting" }); j = await (await get("/__gate/state", undefined, rEnv)).json(); assert.ok(!j.servers.includes("lightning"), "a booting host is not used");
reset(); _reg.at = 0; _reg.live = {}; r = await get("/r3"); assert.equal(await r.text(), "oracle ok"); assert.ok(!calls.some((c) => c.url.startsWith("https://raw.githubusercontent.com/")), "no REGISTRY_ORIGINS: the registry is never read");
// 2026-12-17: a slow API answer on Vercel is waited for (not cut at 10 s, not replayed on the other servers, Vercel not marked down)
const slow = () => { const e = new Error("t"); e.name = "AbortError"; throw e; };
reset(); let seen = 0; script.vercel = (u, init) => { seen = init.signal ? 1 : 0; return new Response("vercel slow ok"); };
r = await get("/api/ops/miniapp-probe", undefined, vEnv); assert.equal(await r.text(), "vercel slow ok");
reset(); script.vercel = slow; r = await get("/api/ops/miniapp-probe", undefined, vEnv);
assert.equal(r.status, 504); assert.equal(calls.length, 1, "an API read that timed out on Vercel is not replayed"); assert.ok(!(_state.down.vercel > Date.now()), "a slow API answer does not mark Vercel down");
reset(); script.vercel = () => { throw new TypeError("refused"); }; r = await get("/api/x", undefined, vEnv); assert.equal(await r.text(), "instabox ok", "a refused connection still fails over");
reset(); script.vercel = slow; r = await get("/page", undefined, vEnv); assert.equal(await r.text(), "instabox ok", "a page still fails over after the cold-start cap");
assert.ok(_state.down.vercel > Date.now() && _state.down.vercel < Date.now() + 31_000, "a page timeout skips Vercel for 30 s only"); assert.equal(kvData.get("down_until_vercel"), undefined, "...on this instance only");
reset(); script.vercel = slow; r = await get("/api/telegram/abc", { method: "POST", body: "{}" }, vEnv); assert.equal(r.status, 504); assert.equal(calls.length, 1);
// PRIMARY_ORIGIN = "off": Oracle is never asked
const oEnv = { ...vEnv, PRIMARY_ORIGIN: "off" };
assert.equal(oracleOff(oEnv), true); assert.equal(oracleOff(vEnv), false);
reset(); j = await (await get("/__gate/state", undefined, oEnv)).json(); assert.deepEqual(j.effective, ["vercel", "instabox"]); assert.deepEqual(j.servers, ["instabox"]);
reset(); script.vercel = () => new Response("down", { status: 503 }); script.instabox = () => new Response("asleep", { status: 409 });
r = await get("/o1", undefined, oEnv); assert.equal(r.status, 409); assert.ok(!calls.some((c) => c.url.startsWith(P)), "Oracle off: never asked");
reset(); r = await get("/api/cron/x", undefined, oEnv); assert.equal(await r.text(), "instabox ok");
reset(); r = await get("/api/cron/x", undefined, { ...env, VERCEL_FIRST: "on", PRIMARY_ORIGIN: "off" }); assert.equal(await r.text(), "vercel ok", "no server of our own left: the job runs on Vercel");
// a page missing on a stale backup while Vercel (first choice) is marked down: Vercel is asked after it; when Vercel is really gone the backup's 404 stands
{
  const vEnv = { ...env, VERCEL_FIRST: "on", EXTRA_ORIGINS: "instabox=" + X };
  reset(); _reg.at = 0; _reg.live = {}; _state.down.vercel = Date.now() + 60_000; _state.downUntil = Date.now() + 60_000; script.instabox = () => new Response("missing", { status: 404 });
  r = await get("/en/new-page", undefined, vEnv); assert.equal(await r.text(), "vercel ok", "a page the stale backup lacks is served by the next server");
  reset(); _reg.at = 0; _reg.live = {}; _state.down.vercel = Date.now() + 60_000; _state.downUntil = Date.now() + 60_000; script.instabox = () => new Response("missing", { status: 404 }); script.vercel = () => { throw new TypeError("refused"); }; script.oracle = () => { throw new TypeError("refused"); };
  r = await get("/en/new-page", undefined, vEnv); assert.equal(r.status, 404, "nothing else answers: the backup's 404 is returned");
  reset(); _reg.at = 0; _reg.live = {}; script.vercel = () => new Response("missing", { status: 404 });
  r = await get("/nope", undefined, vEnv); assert.equal(r.status, 404); assert.equal(calls.length, 1, "a 404 from the first-choice server is final");
  _state.down = {};
}
console.log("site-gate selftest: all checks passed");
