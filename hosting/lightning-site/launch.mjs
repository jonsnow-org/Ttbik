// Starts a command with the site's settings from the Studio's private settings file (site.json, chmod 600), without ever writing them to a shell or a log.
//   node launch.mjs build <settings.json> -- npm run build   only the NEXT_PUBLIC_* values (the browser bundle); server secrets never reach the build, as in deploy/oracle/Dockerfile.site
//   node launch.mjs run   <settings.json> -- node server.js  every value, plus the backup's own overrides
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";

const [mode, file, sep, cmd, ...args] = process.argv.slice(2);
if (!["build", "run"].includes(mode) || sep !== "--" || !cmd) { console.error("usage: launch.mjs build|run <settings.json> -- cmd ..."); process.exit(2); }
const all = JSON.parse(readFileSync(file, "utf8"));
const pick = mode === "build" ? Object.fromEntries(Object.entries(all).filter(([k]) => k.startsWith("NEXT_PUBLIC_"))) : all;
const fixed = mode === "build"
  ? { NEXT_OUTPUT: "standalone", NEXT_TELEMETRY_DISABLED: "1", SUPABASE_SERVICE_ROLE_KEY: "placeholder", NODE_OPTIONS: "--max-old-space-size=3072" }
  // CODER_BOOT_WARM=0: the backup never sends the owner's warm-up chat to the models on this same Studio (src/instrumentation-node.ts)
  : { NODE_ENV: "production", PORT: "3000", HOSTNAME: "127.0.0.1", NEXT_TELEMETRY_DISABLED: "1", CODER_BOOT_WARM: "0", NODE_OPTIONS: "--max-old-space-size=1536" };
const child = spawn(cmd, args, { stdio: "inherit", env: { ...process.env, ...pick, ...fixed } });
child.on("exit", (code, sig) => process.exit(code ?? (sig ? 1 : 0)));
for (const s of ["SIGTERM", "SIGINT"]) process.on(s, () => child.kill(s));
