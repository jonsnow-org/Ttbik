import fs from "node:fs";
import path from "node:path";

// zustand 5 loops forever on a selector that builds a new array on every read: the Fadaa room never rendered (2026-12-27).
describe("Fadaa screens", () => {
  const dir = path.join(__dirname, "..", "..", "components", "fadaa", "screens");

  it("wraps array-building store selectors in useShallow", () => {
    for (const f of fs.readdirSync(dir)) {
      expect({ f, bad: /useFadaa\(\(\w+\) => \w+\.\w+\.(filter|map|slice|sort)\(/.test(fs.readFileSync(path.join(dir, f), "utf8")) }).toEqual({ f, bad: false });
    }
  });
});
