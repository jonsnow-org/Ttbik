import { execFileSync } from "child_process";
import { readFileSync } from "fs";
import { join } from "path";
import { mediaEditCommand, qalamToSite } from "@/lib/mediaEdit";
import { pendingLine, prefLine } from "@/lib/taskLessons";

describe("Qalam's words for a tool become the site's", () => {
  test("argument names it trained on are translated, never dropped", () => {
    expect(qalamToSite("computer_read", { path: "a", start: 5, lines: 10 }).args).toEqual({ path: "a", start_line: 5, max_lines: 10 });
    expect(qalamToSite("browser", { action: "read" }).args.action).toBe("look");
    expect(qalamToSite("browser", { action: "screenshot" }).args).toEqual({ action: "look", screenshot: true });
    expect(qalamToSite("memory_save", { text: "x", tags: ["preference"] }).args).toEqual({ text: "x", kind: "preference" });
  });
  test("the media editor is one command; a path outside the workspace is refused", () => {
    const c = qalamToSite("av_edit", { path: "a.mp4", ops: [{ op: "trim", start: 0, seconds: 3 }], out: "b.mp4" });
    expect(c.name).toBe("computer_run");
    expect(String(c.args.command)).toContain("'-i' 'a.mp4' '-t' '3' 'b.mp4'");
    expect(() => mediaEditCommand("image_edit", { path: "../x.png", ops: [{ op: "flip" }] })).toThrow();
    expect(() => mediaEditCommand("av_edit", { path: "a.mp4", ops: [{ op: "mute" }] })).toThrow();
  });
  test("the command runs as written (a quoted file name survives the shell)", () => {
    const cmd = mediaEditCommand("image_edit", { path: "it's.png", ops: [{ op: "flip" }] });
    const echo = cmd.replace(/^python3 - /, "printf %s ").split(" <<")[0];
    expect(execFileSync("bash", ["-c", echo]).toString()).toContain("it's.png");
  });
  test("the memory lines are the words training shows", () => {
    const py = readFileSync(join(__dirname, "../../../ai-system/colab/sham_small/sham_tools_data.py"), "utf8");
    for (const words of ["تفضيلاتي المحفوظة: ", "مهمة سابقة لم تكتمل: «"]) expect(py).toContain(words);
    expect(prefLine(["a", "b"])).toBe("تفضيلاتي المحفوظة: a؛ b.");
    expect(pendingLine("x")).toBe("مهمة سابقة لم تكتمل: «x».");
  });
});
