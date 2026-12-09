import { probeStudio } from "@/lib/mediaEngines";

const sse = (value: object) => "event: complete\ndata: [" + JSON.stringify(JSON.stringify(value)) + "]\n\n";

describe("media Studio modality readiness", () => {
  const fakeFetch = (status: object) => jest.fn(async (input: any, init?: any) => {
    const url = String(input);
    if (/\/gradio_api\/call\/(v2\/)?status$/.test(url) && init?.method === "POST") {
      return new Response(JSON.stringify({ event_id: "status-1" }), { status: 200 });
    }
    if (url.endsWith("/gradio_api/call/status/status-1")) {
      return new Response(sse(status), { status: 200 });
    }
    return new Response("unexpected request", { status: 500 });
  }) as any;

  it("does not mark video ready while its local weights are absent", async () => {
    const result = await probeStudio("https://media.test", "token", fakeFetch({ phase: "ready", video: { ready: false } }), 7000, true);
    expect(result).toMatchObject({ ok: false, phase: "video_weights_missing", media: { image: true, audio: true, video: false } });
  });

  it("marks video ready only when the Studio reports its video weights loaded", async () => {
    const result = await probeStudio("https://media.test", "token", fakeFetch({ phase: "ready", video: { ready: true } }), 7000, true);
    expect(result).toMatchObject({ ok: true, phase: "ready", media: { image: true, audio: true, video: true } });
  });

  it("keeps image and speech readiness distinct from video readiness when video is not required", async () => {
    const result = await probeStudio("https://media.test", "token", fakeFetch({ phase: "ready", video: { ready: false } }));
    expect(result).toMatchObject({ ok: true, phase: "ready", media: { image: true, audio: true, video: false } });
  });
});