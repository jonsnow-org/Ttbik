import { finishNudge } from "@/lib/shamFinishGate";

describe("running a program is acting (live 2026-12-27)", () => {
  const goal = "اكتب برنامج بايثون يطبع مجموع مربعات الأعداد من 1 إلى 1234 ونفّذه على حاسوبك وأخبرني بالناتج.";
  const ran = (out: string) => [
    { role: "assistant", tool_calls: [{ id: "1", function: { name: "computer_run", arguments: "{}" } }] },
    { role: "tool", tool_call_id: "1", name: "computer_run", content: out },
  ];
  it("lets the answer through once the program really ran", () => {
    expect(finishNudge(goal, ["computer_run"], "الناتج هو 627121885 من تنفيذ البرنامج.", 0, ran("exit code 0\n627121885"))).toBe("");
  });
  it("«تم تنفيذ البرنامج» after a real run is not a claimed code change (live 2026-12-28)", () => {
    expect(finishNudge(goal, ["computer_run"], "تم تنفيذ البرنامج، والناتج هو 627121885.", 0, ran("exit code 0\n627121885"))).toBe("");
  });
  it("still sends back an answer to a fix request that only ran something", () => {
    expect(finishNudge("أصلح الخطأ في البرنامج ونفّذه على حاسوبك", ["computer_run"], "نفذت البرنامج وهذا هو الناتج الذي ظهر.", 0, ran("exit code 0\nok"))).not.toBe("");
  });
});
