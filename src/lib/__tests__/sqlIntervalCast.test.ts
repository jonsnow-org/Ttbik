import { readdirSync, readFileSync } from "fs";
import { join } from "path";

// Prisma sends a JS number as bigint, and Postgres has no make_interval(days => bigint): the query fails every time (remit sweep, paid activations).
const files = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? (e.name === "__tests__" ? [] : files(join(dir, e.name))) : /\.tsx?$/.test(e.name) ? [join(dir, e.name)] : []));

it("every parameter given to make_interval(years..hours/mins) is cast to int", () => {
  const bad = files(join(__dirname, "..", "..")).flatMap((f) =>
    (readFileSync(f, "utf8").match(/make_interval\((?:years|months|weeks|days|hours|mins) => (?:\$\{[^}]*\}|\$\d+)(?!::)/g) || []).map((m) => `${f}: ${m}`));
  expect(bad).toEqual([]);
});
