jest.mock("@/lib/modelEndpoints", () => ({ endpointPhase: jest.fn() }));
import { endpointPhase } from "@/lib/modelEndpoints";
import { shamUnavailableText } from "@/lib/shamUnavailable";

const phase = endpointPhase as jest.Mock;

describe("what a Sham user is told when the model has no address", () => {
  it("names Sham Pro and says it is starting while its host boots", async () => {
    phase.mockResolvedValue("booting");
    const t = await shamUnavailableText("v2");
    expect(t).toMatch(/شام برو يُقلع الآن/);
    expect(t).not.toMatch(/نوفا/);
  });
  it("names Sham for v1, and says not available when the registry has nothing", async () => {
    phase.mockResolvedValue(null);
    const t = await shamUnavailableText("v1");
    expect(t).toMatch(/^شام غير متاح الآن/);
    expect(t).not.toMatch(/نوفا/);
  });
  it("asks the registry about the right model", async () => {
    phase.mockResolvedValue("ready");
    await shamUnavailableText("v2");
    expect(phase).toHaveBeenLastCalledWith("shampro");
    await shamUnavailableText("v1");
    expect(phase).toHaveBeenLastCalledWith("sham1");
  });
});
