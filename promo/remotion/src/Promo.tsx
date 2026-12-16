import React from "react";
import { loadFont } from "@remotion/fonts";
import {
  AbsoluteFill, Audio, OffthreadVideo, interpolate, spring, staticFile,
  useCurrentFrame, useVideoConfig, Sequence,
} from "remotion";

/**
 * «شام AI» promo video, 1080x1920 (2026-12-16 redesign after the owner called the videos poor):
 * - the real page plays inside a phone on a branded background (no more full-bleed page with text pasted over it);
 * - a strong hook over the first two seconds, already complete on frame 0 (the frame people see as the preview);
 * - karaoke captions in their own band under the phone, never over the tool;
 * - a clean end card that points to the link under the video (no long web address on screen);
 * - a thin progress bar and an original music bed kept well under the narration.
 */
export const FPS = 30;
export const CTA_SEC = 3.4;
const HOOK_F = 62;
const FONT = "Cairo";
loadFont({ family: FONT, url: staticFile("Cairo.ttf"), weight: "200 1000" });

type Word = { text: string; startMs: number; endMs: number };
export type PromoProps = {
  title: string; hook: string; words: Word[]; voiceSec: number; lang?: string; brand?: string;
  ctaTitle?: string; ctaLine?: string; coverAt?: number;
};
export const DEFAULT_BRAND = "شام AI";

const GOLD = "#FFC83D";
const INK = "#071426";
const BG = "radial-gradient(120% 80% at 50% 0%, #17406f 0%, #0b2140 45%, #061224 100%)";

// Phone geometry (the page keeps its 9:16 shape inside the frame).
const PHONE_W = 800;
const PHONE_H = Math.round((PHONE_W * 1920) / 1080); // 1422
const PHONE_TOP = 214;
const BEZEL = 16;
const CAPTION_TOP = PHONE_TOP + PHONE_H + 26; // the caption band under the phone

const dirOf = (lang?: string): "rtl" | "ltr" => (lang === "en" ? "ltr" : "rtl");

// Group words into caption pages: at most 4 words, a new page after punctuation.
const pages = (words: Word[]) => {
  const out: Word[][] = [];
  let cur: Word[] = [];
  words.forEach((w, i) => {
    cur.push(w);
    const punct = /[،,.؟?!…:؛]$/.test(w.text);
    if (cur.length >= 4 || punct || i === words.length - 1) { out.push(cur); cur = []; }
  });
  return out;
};

const Background: React.FC = () => {
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill style={{ background: BG, overflow: "hidden" }}>
      <div style={{ position: "absolute", width: 900, height: 900, borderRadius: "50%", background: "rgba(255,200,61,0.16)", filter: "blur(140px)",
        left: -380 + Math.sin(frame / 50) * 160, top: 120 + Math.cos(frame / 60) * 220 }} />
      <div style={{ position: "absolute", width: 900, height: 900, borderRadius: "50%", background: "rgba(16,185,150,0.16)", filter: "blur(140px)",
        right: -380 + Math.cos(frame / 45) * 160, bottom: -120 + Math.sin(frame / 55) * 220 }} />
      <AbsoluteFill style={{ opacity: 0.07, backgroundImage: "radial-gradient(#ffffff 1.6px, transparent 1.6px)", backgroundSize: "44px 44px" }} />
    </AbsoluteFill>
  );
};

const BrandMark: React.FC<{ brand: string; size?: number }> = ({ brand, size = 46 }) => (
  <div style={{ display: "flex", alignItems: "center", gap: 14, direction: "rtl" }}>
    <div style={{ width: size * 1.25, height: size * 1.25, borderRadius: size * 0.36, background: "linear-gradient(135deg,#0ea5e9,#0284c7)",
      display: "flex", alignItems: "center", justifyContent: "center", boxShadow: "0 8px 24px rgba(2,132,199,0.45)" }}>
      <svg viewBox="0 0 24 24" width={size * 0.8} height={size * 0.8} fill="none">
        <path d="M8 15.5 14.8 8.7a1.6 1.6 0 0 1 2.3 2.3L10.3 17.8a1.9 1.9 0 0 1-1.3.55H7v-2a1.9 1.9 0 0 1 .55-1.33Z" stroke="white" strokeWidth="1.6" strokeLinejoin="round" />
        <path d="M13 10.5l2.3 2.3" stroke="white" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
    </div>
    <div style={{ fontFamily: FONT, fontWeight: 900, fontSize: size, color: "#fff", letterSpacing: 0.5 }}>{brand}</div>
  </div>
);

const Header: React.FC<{ title: string; brand: string; dir: "rtl" | "ltr" }> = ({ title, brand, dir }) => {
  const frame = useCurrentFrame();
  const s = spring({ frame: frame - HOOK_F + 8, fps: FPS, config: { damping: 16 } });
  return (
    <div style={{ position: "absolute", top: 40, left: 50, right: 50, height: 160, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 6,
      opacity: s, transform: `translateY(${(1 - s) * -40}px)` }}>
      <BrandMark brand={brand} size={38} />
      <div dir={dir} style={{ fontFamily: FONT, fontWeight: 900, fontSize: title.length > 26 ? 44 : 54, color: GOLD, textAlign: "center", lineHeight: 1.25,
        whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", maxWidth: 980 }}>{title}</div>
    </div>
  );
};

const Phone: React.FC<{ startFrom?: number }> = ({ startFrom = 0 }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const zoom = interpolate(frame, [0, Math.max(1, durationInFrames)], [1, 1.025]);
  const floatY = Math.sin(frame / 38) * 4;
  return (
    <div style={{ position: "absolute", left: (1080 - PHONE_W) / 2, top: PHONE_TOP, width: PHONE_W, height: PHONE_H,
      transform: `translateY(${floatY}px) scale(${zoom})`, transformOrigin: "50% 30%" }}>
      <div style={{ position: "absolute", inset: -BEZEL, borderRadius: 70, background: "linear-gradient(160deg,#2b3446,#0b0f18 60%,#1d2433)",
        boxShadow: "0 50px 120px rgba(0,0,0,0.55), 0 0 0 2px rgba(255,255,255,0.10) inset" }} />
      <div style={{ position: "absolute", inset: 0, borderRadius: 56, overflow: "hidden", background: "#fff" }}>
        <OffthreadVideo src={staticFile("screen.mp4")} startFrom={Math.round(startFrom * FPS)} muted style={{ width: "100%", height: "100%", objectFit: "cover" }} />
      </div>
      <div style={{ position: "absolute", top: 14, left: "50%", marginLeft: -60, width: 120, height: 26, borderRadius: 20, background: "#0b0f18" }} />
    </div>
  );
};

const Hook: React.FC<{ hook: string; title: string; dir: "rtl" | "ltr" }> = ({ hook, title, dir }) => {
  const frame = useCurrentFrame();
  // complete on frame 0 (the preview frame), then a gentle breathing and a quick exit
  const breathe = 1 + Math.sin(frame / 7) * 0.012;
  const out = interpolate(frame, [HOOK_F - 14, HOOK_F], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ opacity: out }}>
      <AbsoluteFill style={{ background: "linear-gradient(180deg, rgba(6,18,36,0.94) 0%, rgba(6,18,36,0.80) 45%, rgba(6,18,36,0.40) 100%)" }} />
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "flex-start", paddingTop: 300 }}>
        <div dir={dir} style={{ fontFamily: FONT, fontWeight: 1000, fontSize: hook.length > 30 ? 100 : 122, color: "#fff", textAlign: "center", padding: "0 70px",
          lineHeight: 1.22, transform: `scale(${breathe})`, textShadow: "0 10px 40px rgba(0,0,0,0.55)" }}>
          {hook}
        </div>
        <div dir={dir} style={{ marginTop: 44, fontFamily: FONT, fontWeight: 900, fontSize: title.length > 26 ? 42 : 52, color: INK, background: GOLD,
          padding: "8px 42px 16px", borderRadius: 999, boxShadow: "0 12px 30px rgba(255,200,61,0.35)", maxWidth: 960, textAlign: "center" }}>
          {title}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

const Captions: React.FC<{ words: Word[]; dir: "rtl" | "ltr" }> = ({ words, dir }) => {
  const frame = useCurrentFrame();
  const ms = (frame / FPS) * 1000;
  const ps = pages(words);
  const idx = ps.findIndex((p, i) => ms >= p[0].startMs - 100 && (i === ps.length - 1 || ms < ps[i + 1][0].startMs - 100));
  if (idx < 0) return null;
  const p = ps[idx];
  if (ms > p[p.length - 1].endMs + 600) return null;
  const startF = ((p[0].startMs - 100) / 1000) * FPS;
  const pop = spring({ frame: frame - startF, fps: FPS, config: { damping: 14, stiffness: 220 } });
  return (
    <div style={{ position: "absolute", top: CAPTION_TOP, left: 40, right: 40, height: 1920 - CAPTION_TOP - 30, display: "flex", alignItems: "center", justifyContent: "center" }}>
      <div dir={dir} style={{ direction: dir, display: "flex", flexWrap: "wrap", justifyContent: "center", gap: "0 22px", fontFamily: FONT, fontWeight: 900,
        fontSize: 64, lineHeight: 1.3, transform: `scale(${0.92 + 0.08 * pop})`, opacity: Math.min(1, pop * 1.4) }}>
        {p.map((w, i) => {
          const now = ms >= w.startMs - 60 && ms < w.endMs + 80;
          return (
            <span key={i} style={{ color: now ? GOLD : "#ffffff", display: "inline-block", whiteSpace: "nowrap", textShadow: "0 4px 16px rgba(0,0,0,0.6)" }}>{w.text}</span>
          );
        })}
      </div>
    </div>
  );
};

const Progress: React.FC = () => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  return (
    <div style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 10, background: "rgba(255,255,255,0.12)" }}>
      <div style={{ height: "100%", width: `${(frame / durationInFrames) * 100}%`, background: GOLD }} />
    </div>
  );
};

const DownArrow: React.FC<{ size: number; color: string }> = ({ size, color }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none"><path d="M12 4v14m0 0-6-6m6 6 6-6" stroke={color} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" /></svg>
);

const CTA: React.FC<{ ctaTitle: string; ctaLine: string; brand: string; dir: "rtl" | "ltr" }> = ({ ctaTitle, ctaLine, brand, dir }) => {
  const frame = useCurrentFrame();
  const s = spring({ frame, fps: FPS, config: { damping: 12, stiffness: 160 } });
  const bg = interpolate(frame, [0, 10], [0, 1], { extrapolateRight: "clamp" });
  const bob = Math.sin(frame / 5) * 10;
  return (
    <AbsoluteFill style={{ background: `rgba(6,18,36,${0.92 * bg})`, alignItems: "center", justifyContent: "center", gap: 46 }}>
      <div style={{ opacity: bg }}><BrandMark brand={brand} size={64} /></div>
      <div dir={dir} style={{ fontFamily: FONT, fontWeight: 1000, fontSize: ctaTitle.length > 14 ? 110 : 136, color: "#fff", textAlign: "center", padding: "0 60px",
        lineHeight: 1.2, transform: `scale(${s})`, textShadow: "0 10px 40px rgba(0,0,0,0.5)" }}>{ctaTitle}</div>
      <div dir={dir} style={{ display: "flex", alignItems: "center", gap: 18, fontFamily: FONT, fontWeight: 900, fontSize: 58, color: INK, background: GOLD,
        padding: "12px 46px 20px", borderRadius: 30, transform: `translateY(${(1 - spring({ frame: frame - 8, fps: FPS })) * 260}px)` }}>
        <span>{ctaLine}</span>
        <span style={{ transform: `translateY(${bob}px)`, display: "inline-flex" }}><DownArrow size={56} color={INK} /></span>
      </div>
      <div dir={dir} style={{ fontFamily: FONT, fontWeight: 700, fontSize: 40, color: "rgba(255,255,255,0.75)",
        opacity: interpolate(frame, [14, 26], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) }}>{dir === "rtl" ? "مجاناً · بلا تسجيل · اشترك ليصلك جديدنا" : "Free · no sign-up · Follow for more"}</div>
    </AbsoluteFill>
  );
};

const defaultCta = (lang?: string) => (lang === "en" ? "Link below the video" : "الرابط تحت الفيديو");
/** A long web address on screen is unreadable and shows the hosting name: the end card points to the link under the video instead. */
export const ctaText = (line: string | undefined, lang?: string) => (!line || /\.(dev|app|com|io|net|org|studio)\b|https?:/i.test(line) ? defaultCta(lang) : line);

export const Promo: React.FC<PromoProps> = ({ lang, title, hook, words, brand = DEFAULT_BRAND, ctaTitle, ctaLine }) => {
  const { durationInFrames } = useVideoConfig();
  const dir = dirOf(lang);
  const ctaStart = durationInFrames - Math.round(CTA_SEC * FPS);
  const voiceEndF = words.length ? Math.round((words[words.length - 1].endMs / 1000) * FPS) : ctaStart;
  return (
    <AbsoluteFill style={{ backgroundColor: INK }}>
      <Background />
      <Phone />
      <Header title={title} brand={brand} dir={dir} />
      <Sequence durationInFrames={HOOK_F} layout="none"><Hook hook={hook} title={title} dir={dir} /></Sequence>
      <Sequence from={HOOK_F - 10} durationInFrames={Math.max(1, ctaStart - HOOK_F + 10)} layout="none"><Captions words={words} dir={dir} /></Sequence>
      <Sequence from={ctaStart} layout="none"><CTA ctaTitle={ctaTitle || (lang === "en" ? "Try it free" : "جرّبها مجاناً")} ctaLine={ctaText(ctaLine, lang)} brand={brand} dir={dir} /></Sequence>
      <Progress />
      <Audio src={staticFile("voice.mp3")} />
      <Audio src={staticFile("music.mp3")} volume={(f) => {
        // music up in the hook and the end card, well under the voice in between
        const base = interpolate(f, [0, 10, voiceEndF, voiceEndF + 12], [0.22, 0.07, 0.07, 0.26], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
        return base * interpolate(f, [durationInFrames - 20, durationInFrames], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
      }} />
    </AbsoluteFill>
  );
};

/** The cover image (Telegram video cover / release thumbnail): the hook on top, the tool working inside the phone under it. */
export const Cover: React.FC<PromoProps> = ({ lang, title, hook, brand = DEFAULT_BRAND, coverAt = 7 }) => {
  const dir = dirOf(lang);
  return (
    <AbsoluteFill style={{ backgroundColor: INK }}>
      <Background />
      <div style={{ position: "absolute", left: 0, right: 0, top: 0, bottom: 0, transform: "translateY(470px) scale(0.92)", transformOrigin: "50% 0%" }}>
        <Phone startFrom={coverAt} />
      </div>
      <AbsoluteFill style={{ background: "linear-gradient(180deg, rgba(6,18,36,0.96) 0%, rgba(6,18,36,0.7) 28%, rgba(6,18,36,0) 40%)" }} />
      <div style={{ position: "absolute", top: 70, left: 0, right: 0, display: "flex", flexDirection: "column", alignItems: "center", gap: 24 }}>
        <BrandMark brand={brand} size={46} />
        <div dir={dir} style={{ fontFamily: FONT, fontWeight: 1000, fontSize: hook.length > 30 ? 90 : 106, color: "#fff", textAlign: "center", padding: "0 70px",
          lineHeight: 1.18, textShadow: "0 10px 40px rgba(0,0,0,0.55)" }}>{hook}</div>
        <div dir={dir} style={{ fontFamily: FONT, fontWeight: 900, fontSize: title.length > 26 ? 40 : 48, color: INK, background: GOLD, padding: "6px 40px 14px", borderRadius: 999,
          maxWidth: 960, textAlign: "center" }}>{title}</div>
      </div>
    </AbsoluteFill>
  );
};
