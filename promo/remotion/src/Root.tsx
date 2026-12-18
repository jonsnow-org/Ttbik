import React from "react";
import { Composition } from "remotion";
import { Promo, Cover, PromoProps, FPS, CTA_SEC } from "./Promo";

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
    <Composition id="Cover" component={Cover} width={1080} height={1920} fps={FPS} durationInFrames={1} defaultProps={defaults} />
  </>
);
