import React from "react";
import { Composition } from "remotion";
import { Promo, Cover, PromoProps, FPS, CTA_SEC } from "./Promo";
import { Explainer, ExplainerCover, ExplainerProps, END_SEC } from "./Explainer";

const explainerDefaults: ExplainerProps = { title: "لماذا السماء زرقاء؟", thumb: "سر لون السماء", category: "علوم", scenes: [{ start: 0, end: 5, headline: "لماذا زرقاء؟" }], words: [], voiceSec: 5 };

const defaults: PromoProps = { title: "مولّد رمز QR", hook: "رمز QR بثانية… ببلاش!", words: [], voiceSec: 17 };

export const Root = () => (
  <>
    <Composition
      id="Promo"
      component={Promo}
      width={1080}
      height={1920}
      fps={FPS}
      durationInFrames={600}
      defaultProps={defaults}
      calculateMetadata={({ props }) => ({
        // Shorts stay under a minute
        durationInFrames: Math.round(Math.min(58, Math.max(20, props.voiceSec + 0.5 + CTA_SEC)) * FPS),
      })}
    />
    <Composition
      id="Explainer"
      component={Explainer}
      width={1080}
      height={1920}
      fps={FPS}
      durationInFrames={300}
      defaultProps={explainerDefaults}
      calculateMetadata={({ props }) => ({ durationInFrames: Math.round(Math.min(90, props.voiceSec + END_SEC) * FPS) })}
    />
    <Composition
      id="ExplainerWide"
      component={Explainer}
      width={1920}
      height={1080}
      fps={FPS}
      durationInFrames={300}
      defaultProps={explainerDefaults}
      calculateMetadata={({ props }) => ({ durationInFrames: Math.round(Math.min(600, props.voiceSec + END_SEC) * FPS) })}
    />
    <Composition id="ExplainerWideCover" component={ExplainerCover} width={1920} height={1080} fps={FPS} durationInFrames={1} defaultProps={explainerDefaults} />
    <Composition id="ExplainerCover" component={ExplainerCover} width={1080} height={1920} fps={FPS} durationInFrames={1} defaultProps={explainerDefaults} />
    <Composition id="Cover" component={Cover} width={1080} height={1920} fps={FPS} durationInFrames={1} defaultProps={defaults} />
  </>
);
