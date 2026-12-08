import { boxStudioFor } from "@/lib/computerBox";
import { novaEnginePaused } from "@/lib/novaEnginePause";

describe("Nova paused (owner 2026-12-07), the hub is Sham Pro's extra terminal", () => {
  const env = { ...process.env };
  afterEach(() => { process.env = { ...env }; });

  it("Sham Pro gets the shared hub only when one is configured; Sham (old) never", () => {
    delete process.env.COMPUTER_STUDIO_URL; delete process.env.NOVA_COMPUTER_STUDIO_URL;
    expect(boxStudioFor("sham_v2")).toBeNull();
    expect(boxStudioFor("sham")).toBeNull();
  });

  it("the pause is off under test and on in production unless NOVA_ENGINE_ON=1", () => {
    expect(novaEnginePaused()).toBe(false);
    const prev = process.env.NODE_ENV;
    (process.env as Record<string, string>).NODE_ENV = "production";
    delete process.env.NOVA_ENGINE_ON;
    expect(novaEnginePaused()).toBe(true);
    process.env.NOVA_ENGINE_ON = "1";
    expect(novaEnginePaused()).toBe(false);
    (process.env as Record<string, string>).NODE_ENV = prev as string;
  });
});
