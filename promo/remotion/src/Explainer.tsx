import React from "react";
import { loadFont } from "@remotion/fonts";
import { AbsoluteFill, Audio, Img, OffthreadVideo, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig, Sequence } from "remotion";

/**
 * «شام AI» explainer Short (general-content channel), 1080x1920 at 30 fps.
 * One idea per scene: a sharp illustration in a 4:5 card with a slow camera move, the scene's headline over it,
 * karaoke captions under it, a blurred copy of the picture filling the frame, a progress bar, and a follow card at the end.
 * Frame 0 is already complete (title + first picture), because it is the preview people see.
 */
export const FPS = 30;
export const END_SEC = 3.2;
const FONT = "Cairo";
loadFont({ family: FONT, url: staticFile("Cairo.ttf"), weight: "200 1000" });

const GOLD = "#FFC83D";
const XF = 12; // cross-fade frames between scenes
const CARD = { left: 60, top: 250, width: 960, height: 1200 };

type Word = { text: string; startMs: number; endMs: number };
export type ExplainerScene = { start: number; end: number; headline: string; image?: string | null; video?: string | null; hue?: number };
export type ExplainerProps = {
  title: string; thumb: string; category: string; scenes: ExplainerScene[]; words: Word[]; voiceSec: number;
  brand?: string; music?: boolean; credit?: string; coverImage?: string | null;
  /** One line about our own tool or bot that the video's topic is about (its link is in the description and the post). */
  offer?: string;
};

const pages = (words: Word[]) => {
  const out: Word[][] = [];
  let cur: Word[] = [];
  words.forEach((w, i) => {
    cur.push(w);
    if (cur.length >= 4 || /[،,.؟?!…:؛]$/.test(w.text) || i === words.length - 1) { out.push(cur); cur = []; }
  });
  return out;
};

const sceneAt = (scenes: ExplainerScene[], t: number) => Math.max(0, scenes.findIndex((s, i) => t < s.end || i === scenes.length - 1));

const Motion: React.FC<{ hue: number; frame: number }> = ({ hue, frame }) => (
  <AbsoluteFill style={{ background: `linear-gradient(160deg, hsl(${hue},70%,32%) 0%, hsl(${(hue + 40) % 360},65%,18%) 100%)`, overflow: "hidden" }}>
    {[0, 1, 2].map((k) => (
      <div key={k} style={{ position: "absolute", width: 700, height: 700, borderRadius: "50%", filter: "blur(90px)",
        background: `hsla(${(hue + k * 70) % 360},90%,60%,0.35)`,
        left: 100 + Math.sin(frame / (40 + k * 9) + k) * 260, top: 150 + Math.cos(frame / (50 + k * 7) + k) * 320 }} />
    ))}
    <AbsoluteFill style={{ opacity: 0.08, backgroundImage: "radial-gradient(#fff 1.6px, transparent 1.6px)", backgroundSize: "40px 40px" }} />
  </AbsoluteFill>
);

const Picture: React.FC<{ scene: ExplainerScene; idx: number; local: number; blur?: boolean }> = ({ scene, idx, local, blur }) => {
  const dur = Math.max(1, (scene.end - scene.start) * FPS);
  const p = Math.min(1.2, local / dur);
  const zoomIn = idx % 2 === 0;
  const scale = blur ? 1.35 : zoomIn ? 1.04 + p * 0.12 : 1.16 - p * 0.1;
  const dx = (idx % 3 === 0 ? -1 : idx % 3 === 1 ? 1 : 0) * p * 40;
  const style: React.CSSProperties = { width: "100%", height: "100%", objectFit: "cover", transform: `scale(${scale}) translateX(${blur ? 0 : dx}px)`,
    filter: blur ? "blur(46px) brightness(0.55) saturate(1.2)" : "none" };
  if (scene.video) return <OffthreadVideo src={staticFile(scene.video)} muted style={{ width: "100%", height: "100%", objectFit: "cover" }} />;
  if (!scene.image) return <Motion hue={scene.hue ?? 210} frame={local + idx * 40} />;
  return <Img src={staticFile(scene.image)} style={style} />;
};

const Layer: React.FC<{ scenes: ExplainerScene[]; blur?: boolean }> = ({ scenes, blur }) => {
  const frame = useCurrentFrame();
  return (
    <>
      {scenes.map((s, i) => {
        const from = Math.round(s.start * FPS);
        const to = Math.round((i === scenes.length - 1 ? s.end + END_SEC : s.end) * FPS) + XF;
        const op = i === 0 ? 1 : interpolate(frame, [from - XF / 2, from + XF / 2], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
        if (frame < from - XF || frame > to) return null;
        // a clip plays from its own start when its scene begins (a Sequence gives the video its local time)
        return (
          <Sequence key={i} from={from - XF} durationInFrames={to - from + XF + 1} layout="none">
            <AbsoluteFill style={{ opacity: op }}>
              <Picture scene={s} idx={i} local={frame - from} blur={blur} />
            </AbsoluteFill>
          </Sequence>
        );
      })}
    </>
  );
};

const BrandMark: React.FC<{ brand: string; size?: number }> = ({ brand, size = 40 }) => (
  <div style={{ display: "flex", alignItems: "center", gap: 12, direction: "rtl" }}>
    <div style={{ width: size * 1.2, height: size * 1.2, borderRadius: size * 0.34, background: "linear-gradient(135deg,#0ea5e9,#0284c7)",
      display: "flex", alignItems: "center", justifyContent: "center", boxShadow: "0 8px 24px rgba(2,132,199,0.45)" }}>
      <svg viewBox="0 0 24 24" width={size * 0.78} height={size * 0.78} fill="none">
        <path d="M8 15.5 14.8 8.7a1.6 1.6 0 0 1 2.3 2.3L10.3 17.8a1.9 1.9 0 0 1-1.3.55H7v-2a1.9 1.9 0 0 1 .55-1.33Z" stroke="white" strokeWidth="1.6" strokeLinejoin="round" />
        <path d="M13 10.5l2.3 2.3" stroke="white" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
    </div>
    <div style={{ fontFamily: FONT, fontWeight: 900, fontSize: size, color: "#fff" }}>{brand}</div>
  </div>
);

const Headline: React.FC<{ scenes: ExplainerScene[] }> = ({ scenes }) => {
  const frame = useCurrentFrame();
  const i = sceneAt(scenes, frame / FPS);
  const s = scenes[i];
  const local = frame - Math.round(s.start * FPS);
  const k = i === 0 ? 1 : spring({ frame: local, fps: FPS, config: { damping: 14 } });
  const len = s.headline.length;
  return (
    <div dir="rtl" style={{ position: "absolute", left: 40, right: 40, bottom: 44, textAlign: "center", fontFamily: FONT, fontWeight: 900,
      fontSize: len > 22 ? 72 : len > 14 ? 88 : 104, lineHeight: 1.15, color: GOLD, textShadow: "0 6px 28px rgba(0,0,0,0.85), 0 2px 4px rgba(0,0,0,0.9)",
      opacity: k, transform: `translateY(${(1 - k) * 50}px) scale(${0.92 + 0.08 * k})` }}>{s.headline}</div>
  );
};

const Captions: React.FC<{ words: Word[]; top?: number }> = ({ words, top = CARD.top + CARD.height + 34 }) => {
  const frame = useCurrentFrame();
  const ms = (frame / FPS) * 1000;
  const pg = pages(words);
  const cur = pg.find((p) => ms >= p[0].startMs - 120 && ms <= p[p.length - 1].endMs + 260);
  if (!cur) return null;
  return (
    <div dir="rtl" style={{ position: "absolute", top, left: 70, right: 70, display: "flex", flexWrap: "wrap",
      justifyContent: "center", gap: "6px 18px", fontFamily: FONT, fontWeight: 800, fontSize: 64, lineHeight: 1.3 }}>
      {cur.map((w, i) => {
        const on = ms >= w.startMs && ms <= w.endMs + 80;
        const past = ms > w.endMs + 80;
        return (
          <span key={i} style={{ color: on ? GOLD : "#fff", opacity: on || past ? 1 : 0.62, transform: on ? "scale(1.08)" : "none",
            textShadow: "0 4px 18px rgba(0,0,0,0.8)", display: "inline-block" }}>{w.text}</span>
        );
      })}
    </div>
  );
};

const EndCard: React.FC<{ brand: string; offer?: string }> = ({ brand, offer }) => {
  const frame = useCurrentFrame();
  const k = spring({ frame, fps: FPS, config: { damping: 13 } });
  const pulse = 1 + Math.sin(frame / 4) * 0.035;
  return (
    <AbsoluteFill style={{ background: "rgba(4,10,22,0.78)", alignItems: "center", justifyContent: "center", gap: 46, opacity: Math.min(1, frame / 8) }}>
      <div style={{ transform: `scale(${0.8 + 0.2 * k})` }}><BrandMark brand={brand} size={76} /></div>
      <div dir="rtl" style={{ fontFamily: FONT, fontWeight: 900, fontSize: 70, color: "#fff", textAlign: "center", lineHeight: 1.3 }}>
        معلومة مفيدة كل يوم
      </div>
      <div style={{ transform: `scale(${pulse * k})`, background: "#e11d2a", color: "#fff", fontFamily: FONT, fontWeight: 900, fontSize: 62,
        padding: "22px 64px", borderRadius: 999, boxShadow: "0 14px 40px rgba(225,29,42,0.55)", display: "flex", alignItems: "center", gap: 20 }}>
        <span>اشترك</span>
        <svg viewBox="0 0 24 24" width={54} height={54} fill="#fff"><path d="M12 22a2.5 2.5 0 0 0 2.45-2h-4.9A2.5 2.5 0 0 0 12 22Zm7-6V11a7 7 0 0 0-5.5-6.84V3.5a1.5 1.5 0 0 0-3 0v.66A7 7 0 0 0 5 11v5l-2 2v1h18v-1Z" /></svg>
      </div>
      {offer ? (
        <div dir="rtl" style={{ fontFamily: FONT, fontWeight: 800, fontSize: 40, color: "#fde68a", textAlign: "center", lineHeight: 1.4,
          maxWidth: "86%", background: "rgba(255,255,255,0.08)", border: "2px solid rgba(253,230,138,0.45)", borderRadius: 28, padding: "18px 34px",
          opacity: interpolate(frame, [10, 22], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) }}>
          {offer}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

export const Explainer: React.FC<ExplainerProps> = ({ title, category, scenes, words, voiceSec, brand = "شام AI", music = true, offer = "" }) => {
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const wide = width > height; // a long 16:9 video for the main YouTube feed
  const total = (voiceSec + END_SEC) * FPS;
  const endFrom = Math.round(voiceSec * FPS);
  const intro = interpolate(frame, [0, 60, 75], [1, 1, 0], { extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ background: "#061224" }}>
      {/* real footage fills the whole frame; a photo-only video keeps the framed card on a blurred copy */}
      {scenes.some((x) => x.video) ? (
        <>
          <Layer scenes={scenes} />
          <AbsoluteFill style={{ background: "linear-gradient(180deg, rgba(0,0,0,0.62) 0%, rgba(0,0,0,0.1) 24%, rgba(0,0,0,0) 45%, rgba(0,0,0,0.25) 62%, rgba(0,0,0,0.78) 100%)" }} />
          <div style={{ position: "absolute", top: wide ? 110 : 230, left: 0, right: 0, height: wide ? 300 : 330 }}><Headline scenes={scenes} /></div>
        </>
      ) : (
        <>
          <Layer scenes={scenes} blur />
          <div style={{ position: "absolute", ...CARD, borderRadius: 48, overflow: "hidden", boxShadow: "0 30px 80px rgba(0,0,0,0.6)", border: "3px solid rgba(255,255,255,0.14)" }}>
            <Layer scenes={scenes} />
            <AbsoluteFill style={{ background: "linear-gradient(180deg, rgba(0,0,0,0) 55%, rgba(0,0,0,0.72) 100%)" }} />
            <Headline scenes={scenes} />
          </div>
        </>
      )}
      <div style={{ position: "absolute", top: 0, left: 0, height: 10, width: `${(frame / total) * 100}%`, background: GOLD, zIndex: 5 }} />
      <div style={{ position: "absolute", top: 58, left: 60, right: 60, height: 150, display: "flex", flexDirection: "column", alignItems: "center", gap: 12 }}>
        <BrandMark brand={brand} size={40} />
        <div dir="rtl" style={{ position: "relative", height: 80, width: "100%" }}>
          <div style={{ position: "absolute", inset: 0, display: "flex", justifyContent: "center", alignItems: "center", opacity: intro,
            fontFamily: FONT, fontWeight: 900, fontSize: title.length > 30 ? 40 : 48, color: "#fff", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis",
            textShadow: "0 4px 18px rgba(0,0,0,0.8)" }}>{title}</div>
          <div style={{ position: "absolute", inset: 0, display: "flex", justifyContent: "center", alignItems: "center", opacity: 1 - intro }}>
            <span style={{ fontFamily: FONT, fontWeight: 800, fontSize: 34, color: "#0b1830", background: GOLD, borderRadius: 999, padding: "6px 30px" }}>{category}</span>
          </div>
        </div>
      </div>
      <Captions words={words} top={wide ? 840 : scenes.some((x) => x.video) ? 1290 : undefined} />
      <Sequence from={endFrom}><EndCard brand={brand} offer={offer} /></Sequence>
      <Audio src={staticFile("voice.wav")} />
      {music ? (
        <Audio src={staticFile("music.mp3")} volume={(f) => interpolate(f, [0, 20, endFrom, endFrom + 15, total - 20, total], [0.0, 0.07, 0.07, 0.22, 0.22, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })} />
      ) : null}
    </AbsoluteFill>
  );
};

/** The video's cover (thumbnail): the first picture full-bleed and the thumb words huge. */
export const ExplainerCover: React.FC<ExplainerProps> = ({ thumb, scenes, brand = "شام AI", category, coverImage }) => {
  const s = coverImage ? { ...scenes[0], image: coverImage, video: null } : scenes[0];
  return (
    <AbsoluteFill style={{ background: "#061224" }}>
      <AbsoluteFill><Picture scene={s} idx={1} local={0} /></AbsoluteFill>
      <AbsoluteFill style={{ background: "linear-gradient(180deg, rgba(0,0,0,0.55) 0%, rgba(0,0,0,0.05) 30%, rgba(0,0,0,0.15) 55%, rgba(0,0,0,0.88) 100%)" }} />
      <div style={{ position: "absolute", top: 80, left: 0, right: 0, display: "flex", justifyContent: "center" }}><BrandMark brand={brand} size={58} /></div>
      <div dir="rtl" style={{ position: "absolute", left: 50, right: 50, bottom: 330, textAlign: "center", fontFamily: FONT, fontWeight: 1000,
        fontSize: thumb.length > 16 ? 120 : 150, lineHeight: 1.12, color: "#fff", textShadow: "0 10px 40px rgba(0,0,0,0.9)" }}>
        {thumb.split(" ").map((w, i) => <span key={i} style={{ color: i === 0 ? GOLD : "#fff" }}>{w} </span>)}
      </div>
      <div style={{ position: "absolute", bottom: 220, left: 0, right: 0, display: "flex", justifyContent: "center" }}>
        <span style={{ fontFamily: FONT, fontWeight: 800, fontSize: 44, color: "#0b1830", background: GOLD, borderRadius: 999, padding: "8px 40px" }}>{category}</span>
      </div>
    </AbsoluteFill>
  );
};
