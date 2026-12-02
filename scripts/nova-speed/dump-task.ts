// Prints the exact system text + tool list Nova sends for ONE task message (default: the live task), as JSON, for local model tests.
import { coderSystemPrompt, coderToolsFor } from "@/lib/coderAgent";
import { withModelIdentity } from "@/lib/coderSections";
import { withEngineModel } from "@/lib/openCoderStudio";
const text = process.argv.find((a) => a.startsWith("--text="))?.slice(7) || "اقرأ المستودع jonsnow-org/Ttbik على GitHub واشرح بنيته في فقرة قصيرة";
const model = process.argv.find((a) => a.startsWith("--model="))?.slice(8) || "coder";
const sys = withModelIdentity(coderSystemPrompt({ github: !process.argv.includes("--nogithub"), owner: true, connectors: [], notes: "", date: false }), model);
const msgs = [{ role: "system" as const, content: sys }, { role: "user" as const, content: text }];
const tools = withEngineModel(model, () => coderToolsFor(!process.argv.includes("--nogithub"), false, msgs as never, []));
process.stdout.write(JSON.stringify({ system: sys, tools, text }));
