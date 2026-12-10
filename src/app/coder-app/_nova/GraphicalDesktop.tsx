"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./parts";
import { rawInitData } from "../_tma/sdk";
import { desktopPoint, screenSizeOf } from "@/lib/desktopCoordinates";
import { desktopStreamMode, type DesktopStreamMode } from "@/lib/desktopStream";


// The page draws only the screen. The apps are a real taskbar INSIDE the Linux desktop (tint2 on the hub), so tapping them is
// tapping the screen; nothing here sits beside it (owner's order 2026-11-09).

function computerPlace(model: string, ar: boolean): string {
  if (model === "sham_v2") return ar ? "حاسوب شام برو (الحاسوب المركزي القوي، جلسة خاصة به)" : "Sham Pro's computer (the strong hub, a private session)";
  if (model === "sham") return ar ? "استوديو شام" : "Sham's own Studio";
  if (model === "nova2") return ar ? "حاسوب نوفا 2 الخاص" : "Nova 2's own computer";
  return ar ? "الحاسوب المركزي المشترك" : "the shared computer hub";
}

const SITES = [
  { url: "https://www.youtube.com/", ar: "يوتيوب", en: "YouTube" },
  { url: "https://www.google.com/", ar: "بحث", en: "Search" },
  { url: "https://www.wikipedia.org/", ar: "ويكيبيديا", en: "Wikipedia" },
  { url: "https://maps.google.com/", ar: "خرائط", en: "Maps" },
  { url: "https://translate.google.com/", ar: "ترجمة", en: "Translate" },
];

export default function GraphicalDesktop({ model, ar }: { model: string; ar: boolean }) {
  const [status, setStatus] = useState<any>(null);
  const [frame, setFrame] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const frameBusy = useRef(false);
  const imageRef = useRef<HTMLImageElement>(null);
  const frameBox = useRef<HTMLDivElement>(null);
  // when the last tap landed: the browser fires a synthetic click right after touchstart, and without this the desktop
  // would receive two clicks per tap (a double-click opens folders and selects text on a real desktop).
  const touchAt = useRef(0);
  // when a live-stream event last arrived: keeps the "live" wording across the 20 s stream's reconnect
  const lastStreamAt = useRef(0);
  // The picture may be smaller than the real screen (the live stream asks for scale 0.75), so a click must be mapped
  // with the screen size the Studio reports, never with the <img> natural size, or the far edge of the desktop is unreachable.
  const screenRef = useRef<{ w: number; h: number } | null>(null);
  const running = status?.phase === "running";
  const preparing = status?.phase === "installing" || status?.phase === "starting";
  const availableMb = model === "sham_v2" && typeof status?.free_mb === "number" ? status.free_mb : status?.available_mb;
  const available = typeof availableMb === "number" ? availableMb + " MB" : (ar ? "غير معروف" : "unknown");
  // The live stream reconnects every ~20 s; a plain `streaming` flag made this line blink. The mode keeps it steady.
  // It is computed in an effect (a ref and the clock are read there, not during render).
  const [mode, setMode] = useState<DesktopStreamMode>("stopped");
  useEffect(() => {
    const refresh = () => setMode(desktopStreamMode({ running: Boolean(running), streaming, lastStreamAt: lastStreamAt.current, now: Date.now() }));
    refresh();
    if (!running) return;
    const timer = setInterval(refresh, 1_000);
    return () => clearInterval(timer);
  }, [running, streaming]);

  // The desktop is created in the shape of the page's own screen area (a phone is tall), so the picture fills it
  // instead of leaving a black band below a short landscape screen.
  const desktopSize = () => {
    const width = 720;       // still under 800, so the desktop keeps large icons a fingertip can hit
    const frameWidth = frameBox.current?.getBoundingClientRect().width || 340;
    const room = Math.max(420, (typeof window !== "undefined" ? window.innerHeight : 800) - 230);
    return { width, height: Math.max(700, Math.min(1200, Math.round((width * room) / frameWidth))) };
  };

  const call = useCallback(async (args: Record<string, unknown>) => {
    const result = await api<any>("desktop", { model, args });
    setStatus(result);
    const size = screenSizeOf(result);
    if (size) screenRef.current = size;
    if (typeof result?.screenshot_b64 === "string") setFrame("data:image/jpeg;base64," + result.screenshot_b64);
    if (result?.ok === false) setError(String(result.error || "Desktop request failed"));
    else setError("");
    return result;
  }, [model]);

  // Opening the computer starts its desktop by itself (once per model): the owner used to see an empty box until he found
  // the "Start" button, which looked like a dead picture. A failed start is not retried in a loop.
  const autoStarted = useRef("");
  useEffect(() => {
    let cancelled = false;
    setFrame("");
    setError("");
    setStatus(null);
    void (async () => {
      try {
        const first = await call({ action: "status" });
        const availableMb = model === "sham_v2" && typeof first?.free_mb === "number" ? first.free_mb : first?.available_mb;
        const roomy = typeof availableMb !== "number" || availableMb >= 3072;
        if (!cancelled && first?.ok !== false && first?.phase === "stopped" && roomy && autoStarted.current !== model) {
          autoStarted.current = model;
          await call({ action: "start", ...desktopSize() });
        }
      } catch (e: any) { if (!cancelled) setError(String(e?.message || e)); }
    })();
    return () => { cancelled = true; };
  }, [call, model]);

  useEffect(() => {
    const phase = String(status?.phase || "");
    if (phase === "running" && streaming) return;
    if (!["installing", "starting", "running"].includes(phase)) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      if (stopped) return;
      if (document.visibilityState === "visible" && !frameBusy.current) {
        frameBusy.current = true;
        try {
          const action = phase === "running" ? "frame" : "status";
          const result = await api<any>("desktop", { model, args: { action } });
          if (!stopped) {
            if (result?.phase) setStatus(result);
            const size = screenSizeOf(result);
            if (size) screenRef.current = size;
            if (typeof result?.screenshot_b64 === "string") setFrame("data:image/jpeg;base64," + result.screenshot_b64);
            if (result?.ok === false) setError(String(result.error || "Desktop request failed"));
            else if (result?.error) setError(String(result.error));
            else setError("");
          }
        } catch (e: any) {
          if (!stopped) setError(String(e?.message || e));
        } finally {
          frameBusy.current = false;
        }
      }
      if (!stopped) timer = setTimeout(tick, phase === "running" ? 2200 : 1800);
    };
    void tick();
    return () => { stopped = true; clearTimeout(timer); };
  }, [status?.phase, model, streaming]);

  // Keep screenshot polling active whenever the live stream is connecting or recovering.
  // A transient 502 must not stop reconnect attempts or restart the desktop session.
  useEffect(() => {
    if (!running) { setStreaming(false); return; }
    let stopped = false;
    let controller: AbortController | null = null;
    let reconnect: ReturnType<typeof setTimeout> | undefined;
    let retryAttempt = 0;
    const pause = (ms: number) => new Promise<void>((resolve) => { reconnect = setTimeout(resolve, ms); });
    const connect = async () => {
      setStreaming(false);
      while (!stopped) {
        controller = new AbortController();
        const attempt = controller;
        // A hung upstream may send headers but neither frames nor EOF. Bound the whole 20 s stream attempt.
        const timeout = setTimeout(() => attempt.abort(new DOMException("Live desktop timed out", "TimeoutError")), 30_000);
        try {
          const response = await fetch("/api/coder/app", {
            method: "POST",
            headers: { "Content-Type": "application/json", "x-telegram-init-data": rawInitData() },
            body: JSON.stringify({ op: "desktop_live", model, seconds: 20 }),
            cache: "no-store",
            signal: controller.signal,
          });
          if (!response.ok) {
            const body = await response.json().catch(() => null);
            throw new Error(`Live desktop HTTP ${response.status}${body?.error ? `: ${body.error}` : ""}`);
          }
          if (!response.body) throw new Error("Live desktop stream is empty");
          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";
          let receivedFrame = false;
          const consume = (block: string) => {
            if (!block.trim()) return;
            if (/^event:\s*error/m.test(block)) throw new Error("Computer Studio ended the live stream with an error");
            const data = block.split(/\r?\n/).filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim()).join("\n");
            if (!data || data === "[DONE]") return;
            let parsed: any;
            try { parsed = JSON.parse(data); } catch { return; }
            const value = Array.isArray(parsed) ? parsed[0] : parsed;
            let event: any = value;
            if (typeof value === "string") { try { event = JSON.parse(value); } catch { return; } }
            if (stopped || !event || typeof event !== "object") return;
            const size = screenSizeOf(event);
            if (size) screenRef.current = size;
            if (typeof event.screenshot_b64 === "string" && event.screenshot_b64) {
              receivedFrame = true;
              retryAttempt = 0;
              lastStreamAt.current = Date.now();
              setFrame("data:image/jpeg;base64," + event.screenshot_b64);
              setStreaming(true);
            }
            if (event.phase) setStatus((prior: any) => ({ ...(prior || {}), phase: event.phase }));
            if (event.frame_error) setError(String(event.frame_error));
            else if (event.ok !== false) setError("");
          };
          while (!stopped) {
            const chunk = await reader.read();
            if (chunk.done) break;
            buffer += decoder.decode(chunk.value, { stream: true });
            const blocks = buffer.split(/\r?\n\r?\n/);
            buffer = blocks.pop() || "";
            for (const block of blocks) consume(block);
          }
          if (buffer) consume(buffer);
          if (!stopped && !receivedFrame) throw new Error("Computer Studio ended the live stream with an error: no frame received");
          if (!stopped) setStreaming(false);
        } catch (e: any) {
          if (!stopped) {
            setStreaming(false);
            const message = String(e?.message || e);
            setError(message);
            const transient = /\b(?:402|408|409|425|429|500|502|503|504)\b|failed to fetch|fetch failed|network|timed out|timeout|ECONNRESET|connection reset|ended the live stream with an error/i.test(message);
            const transient412 = model === "sham_v2"
              && /\b412\b/.test(message)
              && /deploy(?:ing|ment)|starting|warming(?: up)?|temporarily unavailable|runtime not ready|studio not ready|retry-after/i.test(message);
            if (!transient && !transient412) break;
            const delay = Math.min(8000, 1000 * (2 ** Math.min(retryAttempt, 3)));
            retryAttempt = Math.min(retryAttempt + 1, 4);
            attempt.abort(); // release the response body before waiting to reconnect
            clearTimeout(timeout);
            await pause(delay);
            continue;
          }
        } finally {
          clearTimeout(timeout);
          attempt.abort();
        }
        if (!stopped) await pause(250);
      }
    };
    void connect();
    return () => {
      stopped = true;
      controller?.abort();
      if (reconnect) clearTimeout(reconnect);
    };
  }, [model, running]);

  const perform = async (args: Record<string, unknown>) => {
    if (busy) return;
    setBusy(true);
    try { await call(args); }
    catch (e: any) { setError(String(e?.message || e)); }
    finally { setBusy(false); }
  };

  // Typing into the screen: a VISIBLE bar under the screen (opened by the keyboard button, never by a tap on the screen), so the phone's keyboard cannot pop up by itself and the
  // layout can follow the keyboard. What is typed there goes to the desktop window in order; the bar sends only the change (letters added, Backspace) as you type.
  const queue = useRef<Array<{ type?: string; key?: string; act?: Record<string, unknown> }>>([]);
  const draining = useRef(false);
  const drain = async () => {
    if (draining.current) return;
    draining.current = true;
    try {
      while (queue.current.length) {
        const next = queue.current.shift()!;
        await call(next.act ? next.act : next.key ? { action: "key", key: next.key, nopic: true } : { action: "type", text: next.type, nopic: true });
      }
    } catch (e: any) { setError(String(e?.message || e)); queue.current = []; }
    finally { draining.current = false; }
  };
  const drainTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const enqueue = (item: { type?: string; key?: string; act?: Record<string, unknown> }) => {
    const last = queue.current[queue.current.length - 1];
    if (item.type && last?.type !== undefined && (last.type + item.type).length <= 400) last.type += item.type;
    else queue.current.push(item);
    // typed text waits a moment (fast typing becomes ONE call instead of one call per letter: each call is a network round trip); every other input goes at once
    if (item.type !== undefined) {
      if (!drainTimer.current) drainTimer.current = setTimeout(() => { drainTimer.current = null; void drain(); }, 140);
    } else { if (drainTimer.current) { clearTimeout(drainTimer.current); drainTimer.current = null; } void drain(); }
  };
  const [kbOn, setKbOn] = useState(false);
  const typeRef = useRef<HTMLInputElement>(null);
  const typed = useRef("");
  const onTypeInput = (value: string) => {
    const prev = typed.current;
    if (value.startsWith(prev)) { const add = value.slice(prev.length); if (add) enqueue({ type: add }); }
    else if (prev.startsWith(value)) { for (let n = prev.length - value.length; n > 0; n--) enqueue({ key: "BackSpace" }); }
    else { for (let n = prev.length; n > 0; n--) enqueue({ key: "BackSpace" }); if (value) enqueue({ type: value }); }
    typed.current = value;
    if (value.length > 160 && typeRef.current) { typeRef.current.value = ""; typed.current = ""; }      // a long line is already sent: start the buffer again
  };
  const typeKey = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") { event.preventDefault(); enqueue({ key: "Return" }); if (typeRef.current) typeRef.current.value = ""; typed.current = ""; }
    else if (event.key === "Backspace" && !event.currentTarget.value) { event.preventDefault(); enqueue({ key: "BackSpace" }); }
    else if (event.key === "Tab") { event.preventDefault(); enqueue({ key: "Tab" }); }
    else if (event.key === "Escape") { event.preventDefault(); enqueue({ key: "Escape" }); }
  };
  useEffect(() => { if (kbOn) { typed.current = ""; try { typeRef.current?.focus({ preventScroll: true }); } catch { /* ignore */ } } }, [kbOn]);

  // A tap (touch) or a click (mouse) on the picture is a real click on the desktop at the mapped point. Input is queued in order, never dropped.
  const pointAt = (clientX: number, clientY: number) => {
    const image = imageRef.current;
    if (!image) return null;
    const rect = image.getBoundingClientRect();     // includes the pinch-zoom transform, so the mapping stays exact when zoomed
    return desktopPoint(rect, { clientX, clientY }, { width: image.naturalWidth, height: image.naturalHeight }, screenRef.current);
  };
  const tapAt = (clientX: number, clientY: number, button: "left" | "right" = "left", mode: Tool = "tap") => {
    const point = pointAt(clientX, clientY);
    if (!point) return;
    const kind = mode === "double" ? "dblclick" : "click";
    enqueue({ act: { action: kind, x: point.x, y: point.y, button: mode === "right" ? "right" : button } });
  };
  const dragAt = (from: { x: number; y: number }, to: { x: number; y: number }) => {
    const a = pointAt(from.x, from.y);
    const b = pointAt(to.x, to.y);
    if (a && b) enqueue({ act: { action: "drag", x: a.x, y: a.y, x2: b.x, y2: b.y } });
  };
  const dragRef = useRef(dragAt);
  dragRef.current = dragAt;
  const tapRef = useRef<(x: number, y: number, b?: "left" | "right", m?: Tool) => void>(tapAt);
  tapRef.current = tapAt;
  const clickScreen = (event: React.MouseEvent<HTMLImageElement>, button: "left" | "right" = "left") => {
    // a touch ends with a synthetic click: the touch handler already sent it
    if (Date.now() - touchAt.current < 700) return;
    tapAt(event.clientX, event.clientY, button, button === "right" ? "tap" : toolRef.current);
  };
  const scrollRef = useRef((_dir: "up" | "down", _amount: number) => {});
  scrollRef.current = (dir, amount) => enqueue({ act: { action: "scroll", direction: dir, amount } });

  // Pinch with two fingers zooms and pans the screen (the desktop itself is not touched); a tap clicks; a one-finger drag scrolls
  // (or pans when zoomed). The phone's keyboard opens only from the keyboard button, never from a plain tap.
  // How a tap acts: a normal click, a right click, a double click, or a drag (finger down -> finger up moves things). A long press is always a right click.
  type Tool = "tap" | "right" | "double" | "drag";
  const [tool, setTool] = useState<Tool>("tap");
  const toolRef = useRef<Tool>("tap");
  toolRef.current = tool;
  const [fullscreen, setFullscreen] = useState(false);
  // The screen is always shown at its own aspect ratio, as large as the room allows. The room is measured (not guessed from CSS): the visible height follows the phone's keyboard
  // (visualViewport), so the screen no longer shrinks to a stamp when the keyboard opens, and full screen uses every pixel left.
  const fitRef = useRef<HTMLDivElement>(null);
  const [vvh, setVvh] = useState(0);
  const [fit, setFit] = useState<{ w: number; h: number } | null>(null);
  useEffect(() => {
    const vv = typeof window !== "undefined" ? window.visualViewport : null;
    // The visible height is read after the phone's keyboard animation has settled (trailing 180 ms) and ignores changes under 24 px: the keyboard fires a burst of resize events
    // (and the page itself scrolls while it opens), and following every one of them made the screen shrink, grow and shrink again (owner report 2026-11-13).
    let t: ReturnType<typeof setTimeout> | null = null;
    const apply = () => { const h = Math.round(vv?.height || window.innerHeight); setVvh((prev) => (prev && Math.abs(prev - h) < 24 ? prev : h)); };
    const read = () => { if (t) clearTimeout(t); t = setTimeout(apply, 180); };
    apply();
    vv?.addEventListener("resize", read);
    window.addEventListener("resize", read);
    return () => { if (t) clearTimeout(t); vv?.removeEventListener("resize", read); window.removeEventListener("resize", read); };
  }, []);
  const [view, setView] = useState({ s: 1, x: 0, y: 0 });
  const viewRef = useRef(view);
  useEffect(() => {
    const el = frameBox.current;
    if (!el || !running) return;
    let mode: "none" | "tap" | "pinch" = "none";
    let start = { x: 0, y: 0, t: 0, vx: 0, vy: 0 };
    let moved = false;
    let pinch = { d: 1, cx: 0, cy: 0, s: 1, x: 0, y: 0 };
    const dist = (a: Touch, b: Touch) => Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
    const apply = (next: { s: number; x: number; y: number }) => {
      const r = el.getBoundingClientRect();
      const s = Math.max(1, Math.min(4, next.s));
      const x = Math.max(r.width * (1 - s), Math.min(0, next.x));
      const y = Math.max(r.height * (1 - s), Math.min(0, next.y));
      viewRef.current = { s, x, y };
      setView({ s, x, y });
    };
    const onButton = (_e: TouchEvent) => false;
    const onStart = (e: TouchEvent) => {
      if (onButton(e)) return;
      if (e.touches.length === 2) {
        mode = "pinch";
        const r = el.getBoundingClientRect();
        const [a, b] = [e.touches[0], e.touches[1]];
        pinch = { d: dist(a, b) || 1, cx: (a.clientX + b.clientX) / 2 - r.left, cy: (a.clientY + b.clientY) / 2 - r.top, ...viewRef.current };
        e.preventDefault();
      } else if (e.touches.length === 1 && mode !== "pinch") {
        mode = "tap";
        moved = false;
        start = { x: e.touches[0].clientX, y: e.touches[0].clientY, t: Date.now(), vx: viewRef.current.x, vy: viewRef.current.y };
      }
    };
    const onMove = (e: TouchEvent) => {
      if (onButton(e)) return;
      if (mode === "pinch" && e.touches.length === 2) {
        e.preventDefault();
        const r = el.getBoundingClientRect();
        const [a, b] = [e.touches[0], e.touches[1]];
        const s = pinch.s * (dist(a, b) / pinch.d);
        const cx = (a.clientX + b.clientX) / 2 - r.left;
        const cy = (a.clientY + b.clientY) / 2 - r.top;
        const px = (pinch.cx - pinch.x) / pinch.s;
        const py = (pinch.cy - pinch.y) / pinch.s;
        apply({ s, x: cx - px * Math.max(1, Math.min(4, s)), y: cy - py * Math.max(1, Math.min(4, s)) });
      } else if (mode === "tap" && e.touches.length === 1) {
        const dx = e.touches[0].clientX - start.x;
        const dy = e.touches[0].clientY - start.y;
        if (Math.hypot(dx, dy) > 12) moved = true;
        if (moved && toolRef.current === "drag") e.preventDefault();
        else if (moved && viewRef.current.s > 1) { e.preventDefault(); apply({ s: viewRef.current.s, x: start.vx + dx, y: start.vy + dy }); }
      }
    };
    const onEnd = (e: TouchEvent) => {
      if (onButton(e)) return;
      if (mode === "tap" && e.touches.length === 0) {
        const touch = e.changedTouches[0];
        const held = Date.now() - start.t;
        if (!moved && held < 1500) {
          e.preventDefault();
          touchAt.current = Date.now();
          // a long press (half a second or more) is a right click, whatever the tool
          if (held >= 500) tapRef.current(start.x, start.y, "right", "tap");
          else tapRef.current(start.x, start.y, "left", toolRef.current);
        } else if (moved && toolRef.current === "drag" && touch) {
          touchAt.current = Date.now();
          dragRef.current({ x: start.x, y: start.y }, { x: touch.clientX, y: touch.clientY });
        } else if (moved && viewRef.current.s === 1 && touch) {
          const dy = touch.clientY - start.y;
          if (Math.abs(dy) > 24) { touchAt.current = Date.now(); scrollRef.current(dy < 0 ? "down" : "up", Math.max(1, Math.min(8, Math.ceil(Math.abs(dy) / 70)))); }
        }
      }
      if (e.touches.length === 0) mode = "none";
    };
    el.addEventListener("touchstart", onStart, { passive: false });
    el.addEventListener("touchmove", onMove, { passive: false });
    el.addEventListener("touchend", onEnd, { passive: false });
    el.addEventListener("touchcancel", onEnd, { passive: false });
    return () => {
      el.removeEventListener("touchstart", onStart);
      el.removeEventListener("touchmove", onMove);
      el.removeEventListener("touchend", onEnd);
      el.removeEventListener("touchcancel", onEnd);
    };
  }, [running]);
  // The model's own activity, BELOW the screen (owner's order: nothing is drawn over the screen): one readable line per
  // event, newest last, with the redundant raw fields the activity feed carries dropped.

  const screenSz = screenSizeOf(status);
  const sw = screenSz?.w || 0, sh = screenSz?.h || 0;
  useEffect(() => {
    const el = fitRef.current;
    if (!el || !running || !sw || !sh) { setFit(null); return; }
    // loop guard: the observed box sizes itself from the picture, so a measure that changes the picture can re-trigger itself. Small changes (< 6 px) are ignored, and more than 8
    // changes within 3 s freeze the size (the picture stays where it is instead of shrinking and growing forever).
    const stamps: number[] = [];
    const measure = () => {
      const availW = el.clientWidth || 320;
      const availH = fullscreen ? Math.max(160, el.clientHeight) : Math.max(260, (vvh || window.innerHeight) - (kbOn ? 278 : 368));
      const w = Math.floor(Math.min(availW, availH * (sw / sh)));
      setFit((prev) => {
        if (prev && Math.abs(prev.w - w) < 6) return prev;
        const now = Date.now();
        while (stamps.length && now - stamps[0] > 3000) stamps.shift();
        if (prev && stamps.length >= 8) return prev;
        stamps.push(now);
        return { w, h: Math.floor(w * (sh / sw)) };
      });
    };
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, [running, sw, sh, fullscreen, vvh, kbOn]);
  const live = mode === "live" || mode === "reconnecting";
  const key = (name: string) => enqueue({ key: name });
  const pasteFromPhone = async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (!text) { setError(ar ? "لا يوجد نص منسوخ في الهاتف" : "Nothing copied on the phone"); return; }
      enqueue({ act: { action: "clipboard_set", text } });
      enqueue({ key: "ctrl+v" });
    } catch { setError(ar ? "اسمح للتطبيق بقراءة الحافظة أو اكتب بلوحة المفاتيح" : "Allow clipboard access or use the keyboard button"); }
  };
  const scrollBy = (dir: "up" | "down") => enqueue({ act: { action: "scroll", direction: dir, amount: 5 } });
  const resetZoom = () => { viewRef.current = { s: 1, x: 0, y: 0 }; setView({ s: 1, x: 0, y: 0 }); };
  const tools: Array<[Tool, string, string]> = [["tap", "👆", ar ? "نقر" : "Tap"], ["double", "👆👆", ar ? "نقرتان" : "Double"], ["right", "☰", ar ? "يمين" : "Right"], ["drag", "✋", ar ? "سحب" : "Drag"]];
  const bar: React.CSSProperties = { display: "flex", gap: 6, overflowX: "auto", paddingBlock: 6, WebkitOverflowScrolling: "touch" };
  const btn = (on = false): React.CSSProperties => ({ flex: "0 0 auto", minWidth: 44, height: 40, padding: "0 10px", borderRadius: 10, border: "1px solid " + (on ? "#5eead4" : "#8885"), background: on ? "#0d9488" : "transparent", color: on ? "#fff" : "inherit", font: "600 13px system-ui", cursor: "pointer" });
  return (
    <div className="n-card" style={fullscreen ? { position: "fixed", top: 0, left: 0, right: 0, height: vvh ? vvh + "px" : "100dvh", zIndex: 50, padding: 8, borderRadius: 0, display: "flex", flexDirection: "column", background: "var(--n-bg, #0b1220)", overflow: "hidden" } : { padding: 10 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 6 }}>
        <span aria-hidden style={{ width: 10, height: 10, borderRadius: 5, background: running ? (live ? "#22c55e" : "#f59e0b") : preparing ? "#f59e0b" : "#8888" }} />
        <span className="n-meta" style={{ flex: 1 }}>
          {running ? (live ? (ar ? "متصل · بث حي" : "Connected · live") : (ar ? "متصل · لقطات" : "Connected · snapshots")) : preparing ? (ar ? "يثبّت مكوّنات سطح المكتب…" : "Installing the desktop…") : status?.phase === "busy" ? (ar ? "الاستوديو مشغول" : "Studio is busy") : (ar ? "متوقف" : "Stopped")}
        </span>
        {!running ? (
          <button type="button" className="n-btn" disabled={busy || preparing || status?.phase === "busy"} onClick={() => void perform({ action: "start", ...desktopSize() })}>
            {busy || preparing ? (ar ? "جارٍ التجهيز…" : "Preparing…") : (ar ? "تشغيل" : "Start")}
          </button>
        ) : (
          <>
            <button type="button" style={btn(fullscreen)} aria-label={ar ? "ملء الشاشة" : "Full screen"} onClick={() => setFullscreen((v) => !v)}>⛶</button>
            <button type="button" className="n-btn n-ghost" disabled={busy} onClick={() => void perform({ action: "stop" })}>{ar ? "إيقاف" : "Stop"}</button>
          </>
        )}
      </div>
      {!running ? (
        <div className="n-meta" style={{ marginBottom: 8 }}>
          {ar ? "الذاكرة المتاحة في " + computerPlace(model, ar) + ": " + available + ". يتطلب البدء 3072 MB على الأقل." : "Memory available in " + computerPlace(model, ar) + ": " + available + ". Start requires at least 3072 MB."}
          {status?.packages?.ready === false ? (ar ? " ستُثبّت مكونات X11 عند التشغيل الأول." : " X11 components will be installed on first start.") : null}
        </div>
      ) : null}
      {error ? <div className="n-note" role="alert" style={{ marginBottom: 8 }}>{error}</div> : null}
      <div ref={fitRef} style={{ ...(fullscreen ? { flex: 1, minHeight: 0 } : {}), display: "flex", justifyContent: "center", alignItems: fullscreen ? "center" : "flex-start", width: "100%" }}>
      <div ref={frameBox} style={{ position: "relative", ...(fit && frame && running ? { width: fit.w, height: fit.h } : { width: "100%", minHeight: 320 }), background: "#0b1220", border: "1px solid #8885", borderRadius: 10, overflow: "hidden", touchAction: "none" }} onMouseDown={(e) => e.preventDefault()}>
      {frame && running ? (
        <div style={{ position: "absolute", inset: 0, transformOrigin: "0 0", transform: `translate(${view.x}px, ${view.y}px) scale(${view.s})` }}>
        <img
          ref={imageRef}
          src={frame}
          alt={ar ? "شاشة سطح مكتب Linux" : "Linux desktop screen"}
          onClick={(event) => clickScreen(event)}
          onContextMenu={(event) => { event.preventDefault(); clickScreen(event, "right"); }}
          onWheel={(event) => scrollRef.current(event.deltaY < 0 ? "up" : "down", Math.max(1, Math.min(8, Math.ceil(Math.abs(event.deltaY) / 100))))}
          style={{ position: "absolute", inset: 0, display: "block", width: "100%", height: "100%", objectFit: "fill", background: "#111827", cursor: "crosshair", touchAction: "none" }}
        />
        </div>
      ) : (
        <div style={{ minHeight: 220, display: "grid", placeItems: "center", border: "1px dashed #8887", borderRadius: 8, textAlign: "center", padding: 20 }}>
          <div className="n-meta">
            {preparing
              ? (ar ? "يتم تجهيز خادم الشاشة ومدير النوافذ والطرفية. ستظهر الشاشة عند اكتمال التشغيل." : "Preparing the display server, window manager and terminal. The screen appears when startup completes.")
              : (ar ? "هذا سطح مكتب Linux رسومي على " + computerPlace(model, ar) + ". الجلسة والملفات تخص هذا النموذج فقط، ولا تُفتح على حاسوب نموذج آخر. شغّله لعرض الشاشة والتحكم بها." : "This graphical Linux desktop runs on " + computerPlace(model, ar) + ". The session and files belong to this model only and are not opened on another model's computer. Start it to view and control the screen.")}
          </div>
        </div>
      )}
      </div>
      </div>
      {running && kbOn ? (
        <div style={{ display: "flex", gap: 6, alignItems: "center", paddingBlock: 6 }}>
          <input ref={typeRef} aria-label={ar ? "اكتب هنا ليصل النص إلى الشاشة" : "Type here to send text to the screen"} placeholder={ar ? "اكتب هنا — يصل إلى الشاشة فورًا" : "Type here — goes to the screen at once"}
            dir="auto" autoCapitalize="off" autoCorrect="off" autoComplete="off" spellCheck={false} enterKeyHint="send"
            onChange={(e) => onTypeInput(e.currentTarget.value)} onKeyDown={typeKey}
            style={{ flex: 1, minWidth: 0, height: 42, padding: "0 12px", borderRadius: 10, border: "1px solid #5eead4", background: "#0b1220", color: "#fff", font: "16px system-ui" }} />
          <button type="button" style={btn()} onClick={() => { enqueue({ key: "Return" }); if (typeRef.current) typeRef.current.value = ""; typed.current = ""; }}>↵</button>
          <button type="button" style={btn()} onClick={() => setKbOn(false)} aria-label={ar ? "إغلاق" : "Close"}>✕</button>
        </div>
      ) : null}
      {running ? (
        <>
          <div style={bar} role="toolbar" aria-label={ar ? "أدوات التحكم بالشاشة" : "Screen controls"}>
            <button type="button" style={btn(kbOn)} aria-label={ar ? "لوحة المفاتيح" : "Keyboard"} onClick={() => setKbOn((v) => !v)}>⌨ {ar ? "كتابة" : "Type"}</button>
            <button type="button" style={btn()} aria-label={ar ? "رجوع" : "Back"} onClick={() => key("alt+Left")}>{ar ? "↩ رجوع" : "↩ Back"}</button>
            <button type="button" style={btn()} aria-label={ar ? "تقدّم" : "Forward"} onClick={() => key("alt+Right")}>↪</button>
            <button type="button" style={btn()} aria-label={ar ? "تحديث" : "Reload"} onClick={() => key("F5")}>🔄</button>
            <button type="button" style={btn()} onClick={() => scrollBy("up")}>▲</button>
            <button type="button" style={btn()} onClick={() => scrollBy("down")}>▼</button>
            <button type="button" style={btn()} onClick={() => key("Escape")}>Esc</button>
            <button type="button" style={btn()} onClick={() => key("Return")}>↵</button>
            <button type="button" style={btn()} onClick={() => key("Tab")}>⇥</button>
            <button type="button" style={btn()} onClick={() => key("ctrl+c")}>Ctrl+C</button>
            <button type="button" style={btn()} onClick={() => void pasteFromPhone()}>{ar ? "📋 لصق" : "📋 Paste"}</button>
            <button type="button" style={btn(view.s > 1)} onClick={resetZoom}>{ar ? "⤢ ضبط" : "⤢ Fit"}</button>
          </div>
          <div style={bar} role="toolbar" aria-label={ar ? "طريقة اللمس والتطبيقات" : "Touch mode and apps"}>
            {tools.map(([id, icon, label]) => <button key={id} type="button" style={btn(tool === id)} onClick={() => setTool(id)}>{icon} {label}</button>)}
            <span style={{ flex: "0 0 1px", background: "#8885" }} />
            <button type="button" style={btn()} aria-label={ar ? "الشاشة الرئيسية" : "Show desktop"} onClick={() => key("super+d")}>🏠 {ar ? "الرئيسية" : "Desktop"}</button>
            <button type="button" style={btn()} onClick={() => void perform({ action: "launch", app: "terminal" })}>🖥 {ar ? "طرفية" : "Terminal"}</button>
            <button type="button" style={btn()} onClick={() => void perform({ action: "launch", app: "browser" })}>🌐 {ar ? "متصفح" : "Browser"}</button>
            <button type="button" style={btn()} onClick={() => void perform({ action: "launch", app: "files" })}>📁 {ar ? "ملفات" : "Files"}</button>
          </div>
          <div style={bar} role="toolbar" aria-label={ar ? "تطبيقات الشاشة" : "Desktop apps"}>
            {SITES.map((site) => (
              <button key={site.url} type="button" style={btn()} onClick={() => void perform({ action: "launch", app: "browser", url: site.url })}>{ar ? site.ar : site.en}</button>
            ))}
          </div>
          <div className="n-meta" style={{ fontSize: 11 }}>
            {ar ? "نقرة قصيرة = نقر، لمسة طويلة = زر يمين، سحب بإصبعين = تكبير وتحريك، سحب بإصبع = تمرير (أو سحب العناصر في وضع السحب)." : "Short tap = click, long press = right click, two fingers = zoom and pan, one finger = scroll (or drag items in Drag mode)."}
          </div>
        </>
      ) : null}
    </div>
  );
}
