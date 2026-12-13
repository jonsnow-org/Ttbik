// LIVE probe (run only by .github/workflows/sham-pro-path-probe.yml with suite=desktop): Sham Pro's graphical desktop on the strong hub. Owner screenshot 2026-12-12 22:23: «متوقف», then after
// «تشغيل» «يثبّت مكوّنات سطح المكتب…» and a failure. The status text was cut at 160 characters in the path probe, so the real error was never read. This prints the FULL status, starts the
// desktop and follows its phase for up to 12 minutes. It never touches the Oracle host (the model); the hub is a separate machine.
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";
import { desktopDo } from "@/lib/desktopComputer";
import { boxRaw } from "@/lib/computerBox";

jest.setTimeout(1_500_000);
(process.env as any).NODE_ENV = "production";

const show = (label: string, r: unknown) => console.log(`DESK | ${label} | ${JSON.stringify(r).slice(0, 1800)}`);

it("the hub's graphical desktop: full status, start, follow", async () => {
  console.log("DESK | endpoints synced:", (await syncEndpointEnv()).join(","));
  const session = "probe:sham_v2";
  // what this hub really runs: the studio process and its file, the programs the desktop needs, and the package manager's state (diagnostic, 2026-12-13)
  const diag = "ps -eo pid,args | grep -E 'computer_studio_app|host.py' | grep -v grep | head -3; "
    + "for p in $(ps -eo args | grep -oE '[^ ]*computer_studio_app.py' | head -1); do d=$(dirname $p); echo FILE $d; grep -c CODE_MARK $d/desktop_computer.py; done; "
    + "for n in Xvfb xauth openbox xterm xdotool pcmanfm xclip tint2; do printf '%s=%s ' $n \"$(command -v $n || echo none)\"; done; echo; "
    + "(dpkg --audit 2>&1 | head -3) || true; ls /var/lib/dpkg/updates 2>/dev/null | head -3; id -u; echo PATH=$PATH";
  console.log("DESK | diag |", JSON.stringify(await boxRaw("sham_v2", session, { action: "run", command: diag, timeout: 40 } as never)).slice(0, 2500));
  show("status before", await desktopDo("sham_v2", session, { action: "status" }));
  show("start", await desktopDo("sham_v2", session, { action: "start" }));
  let last = "";
  for (let i = 0; i < 48; i++) {
    await new Promise((r) => setTimeout(r, 15000));
    const st = (await desktopDo("sham_v2", session, { action: "status" })) as { phase?: string; error?: string; message?: string };
    const key = `${st?.phase}|${String(st?.error || st?.message || "").slice(0, 120)}`;
    if (key !== last) { last = key; show(`status @${(i + 1) * 15}s`, st); }
    if (st?.phase === "ready" || st?.phase === "failed") break;
  }
  show("status final", await desktopDo("sham_v2", session, { action: "status" }));
  expect(true).toBe(true);
});
