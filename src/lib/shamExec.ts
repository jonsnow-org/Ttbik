// Sham's OWN tools: the definitions Sham is shown and the code that runs them. Nothing here goes through Nova's engine (coderAgent.ts):
// it calls the plain libraries directly (the guarded web fetch, the sandbox VM driver, memory, schedules) and talks to the GitHub API itself.
// Sham and Nova share only the dedicated 16 GB computer host. Their session keys, UIDs, private homes and run IDs remain separate.
// Writing to the user's repositories (push, open / merge a pull request) is never run on the model's word alone: the loop stops and the user is asked
// first (shamAgent.ts "confirm"; the pending call is kept in sham_pending and runs only when the user taps «نفّذ»).
import { HANDOFF_KINDS, HANDOFF_TOOL_DESCRIPTION, HANDOFF_TOOL_NAME } from "@/lib/computerHandoff";
import { SHAM_SKILL_NAMES, shamSkillText } from "@/lib/skillsSham";
import { SHAMPRO_SKILL_NAMES, shamproSkillText } from "@/lib/skillsShamPro";
import { removeShamSkill, restoreSkillVersion, saveShamSkill, savedSkillText, skillHistory, listShamSkills, shamSelfReview } from "@/lib/shamSkills";
import { prismaDb, type Db } from "@/lib/shamDb";
import { knowledgeSave, knowledgeSearch } from "@/lib/shamKnowledge";
import type { ShamTool as CoderTool, ShamToolCall as CoderToolCall } from "@/lib/shamTypes";
import { shamUnderstandImage, shamUnderstandMedia, shamVariant } from "@/lib/shamStudio";
import { PROMO_TOOL_DESC } from "@/lib/shamPromoTool";
import type { DesktopArgs } from "@/lib/desktopComputer";

/** What Sham needs from the platform it runs on (web access, the VM driver, limits, memory, schedules, the user's connections). Sham never imports Nova's modules:
 *  everything comes through this interface, implemented in ONE place (shamHost.ts), which is the only file where the two meet. */
export interface ShamHost {
  web: {
    search(q: string, o: { fetchImpl?: typeof fetch; limit: number }): Promise<string>;
    page(url: string, o: { fetchImpl?: typeof fetch; maxChars: number }): Promise<{ ok: boolean; text: string; error?: string; url: string }>;
    research(q: string, o: { fetchImpl?: typeof fetch; maxSources: number; maxChars?: number; deadlineMs?: number }): Promise<string>;
    request(method: string, url: string, o: { fetchImpl?: typeof fetch; headers?: Record<string, string>; body?: string }): Promise<string>;
  };
  /** What this run already read (a file, a scan, CI logs, a page): kept per run so a later step can look it up again. Sham's own rows (`sham-<chat>` / `sham:<chat>`). */
  bank: { add(runId: string, chatKey: string, step: number, tool: string, label: string, body: string, db: Db): Promise<void>; recall(runId: string, chatKey: string, query: string, n: number, db: Db): Promise<string> };
  sandbox: { readFile(c: { chatKey: string; runId: string; githubToken: string | null }, path: string, cwd?: string): Promise<{ path: string; bytes: Buffer } | null>; has(name: string): boolean; run(name: string, args: Record<string, unknown>, c: { chatKey: string; runId: string; githubToken: string | null; owner: boolean; db: Db }): Promise<string | null> };
  computer: { run(c: { chatId: number; modelId: string; db: Db }, tool: string, args: Record<string, unknown>): Promise<string> };
  browser: { run(c: { chatId: number; modelId: string; db: Db }, args: Record<string, unknown>): Promise<string> };
  /** The graphical Linux desktop of this model's own computer session (isolated per user+model), the same one Nova drives. */
  desktop: { run(c: { chatId: number; modelId: string; db: Db }, args: Record<string, unknown>): Promise<{ ok?: boolean; error?: string; [k: string]: unknown }> };
  account(chatId: number, db: Db): Promise<{ githubToken: string | null; owner: boolean; chatKey: string; connectors: string[] }>;
  /** The services the user linked in the app (Drive, Gmail, Notion, Vercel, Supabase, Slack, Discord, MCP servers): the same ones whichever model is in use. */
  /** Outreach by email (src/lib/outreachTool.ts): Sham Pro searches for its own audience and drafts a plan; send waits for the owner's tap. */
  outreach: { run(chatId: number, a: Record<string, unknown>, o: { ask: (system: string, user: string) => Promise<string | null>; db: Db; fetchImpl?: typeof fetch }): Promise<string>; summary(a: Record<string, unknown>, db: Db): Promise<string> };
  connectors: { api(chatId: number, a: { service?: string; method?: string; path?: string; body?: unknown }, db: Db, fetchImpl?: typeof fetch): Promise<string>; mcp(chatId: number, server: string, method: "tools/list" | "tools/call", params: Record<string, unknown>, db: Db, fetchImpl?: typeof fetch): Promise<string> };
  limits: { ok(chatId: number, metric: "research" | "sandbox_minutes", amount: number, db: Db): Promise<boolean>; add(chatId: number, metric: "research" | "sandbox_minutes", amount: number, db: Db): Promise<void> };
  /** This chat's own task rows for one model, counted AFTER the platform's lease rule closes a row a dead leg left «running»,
   *  so a self-review never reports a ghost task as live and no orphan stays behind. null = could not be read (never zeros). */
  tasks: { review(chatId: number, model: string, db: Db): Promise<{ total: number; done: number; failed: number; running: number } | null> };
  memory(memoryKey: string, tool: string, args: Record<string, unknown>, runId: string, db: Db): Promise<string>;
  /** What this user said they like (the preference layer of memory). */
  preferences?(memoryKey: string, db: Db): Promise<string[]>;
  /** What this user said to Sham in EARLIER chats (ranked by words and meaning). `threadOwner` is the chat id the app files Sham's threads under. */
  conversations(threadOwner: string, query: string, count: number, db: Db): Promise<string>;
  /** The bytes of a public picture (safe fetch: no private addresses, size-capped). */
  pictureBytes(url: string): Promise<Buffer>;
  schedules: { list(chatId: number, db: Db): Promise<string>; remove(chatId: number, id: string, db: Db): Promise<boolean>; create(chatId: number, botId: string, args: Record<string, unknown>, db: Db): Promise<string> };
}
let hostImpl: ShamHost | null = null;
export const setShamHost = (h: ShamHost | null) => { hostImpl = h; };
export const shamPreferences = async (ctx: ShamCtx): Promise<string[]> => (await (await host()).preferences?.(ctx.chatKey, ctx.db).catch(() => [])) || [];
const host = async (): Promise<ShamHost> => hostImpl || (hostImpl = (await import("@/lib/shamHost")).shamHost);

export type ShamCtx = { sendFile?: (name: string, bytes: Buffer, caption?: string) => Promise<void>; chatId: number; botId?: string; db: Db; githubToken: string | null; connectors?: string[]; chatKey: string; runId: string; modelId: string; owner: boolean; prefsKey?: string; fetchImpl?: typeof fetch };

// What a tool result may cost the model: Sham reads on a CPU (a 2048-4096 token window, tens of tokens a second), so every extra character is seconds of waiting before the answer starts.
// 2026-11-09: 7000 -> 4500 (the research result is also built to fit, instead of being built at 24000 and cut).
// Sham Pro (Qwen3 body, 16k+ window) reads six times more of a result than Sham 1's small 2048-token window (owner 2026-11-30: no small caps on Pro).
const resultMax = (): number => (shamVariant.getStore() === "v2" ? 24000 : 4500);
const clip = (x: unknown, max = resultMax()) => { const t = typeof x === "string" ? x : JSON.stringify(x, null, 1); return t.length > max ? `${t.slice(0, max)}\n…[truncated ${t.length - max} chars]` : t; };
const obj = (properties: Record<string, unknown>, required: string[] = []) => ({ type: "object", properties, required });
const s = (description: string) => ({ type: "string", description });
const n = (description: string) => ({ type: "number", description });
const tool = (name: string, description: string, parameters: object): CoderTool => ({ type: "function", function: { name, description, parameters } } as CoderTool);
const REPO = { type: "string", description: "owner/name, e.g. octocat/Hello-World", pattern: "^[\\w.-]+/[\\w.-]+$" };

/** Every tool Sham has, by name. Writes to the user's repositories are the ones in SHAM_NEEDS_OK. */
export const SHAM_TOOLS: CoderTool[] = [
  tool("web_search", "Search the web. Returns titles, URLs and snippets.", obj({ query: s("search words"), limit: n("results, default 6") }, ["query"])),
  tool("fetch_page", "Read one web page as clean text, or a raw text / JSON file.", obj({ url: s("http(s) URL"), max_chars: n("default 20000") }, ["url"])),
  tool("deep_research", "Research a question: several searches, many sources read, the best passages returned with numbered sources [n].", obj({ question: s("the question"), max_sources: n("default 6, at most 8") }, ["question"])),
  tool("github_list_files", "List a repository's files (or one folder when `path` is given).", obj({ repo: REPO, path: s("folder, empty = all files"), ref: s("branch, empty = default") }, ["repo"])),
  tool("github_read_file", "Read a file from a repository (line window for big files).", obj({ repo: REPO, path: s("file path"), ref: s("branch"), start_line: n("1-based"), end_line: n("last line") }, ["repo", "path"])),
  tool("github_read_files", "Read up to four files from a repository in parallel in one tool call; useful for code review and multi-file debugging.", obj({ repo: REPO, paths: { type: "array", items: s("repository-relative file path"), description: "1 to 4 file paths" }, ref: s("branch or commit, optional"), max_chars_per_file: n("each file excerpt, default 450, max 600") }, ["repo", "paths"])),
  tool("github_search_code", "Search code inside one repository.", obj({ repo: REPO, query: s("words to find") }, ["repo", "query"])),
  tool("github_repo_scan", "Overview of a repository: info, folders, README and manifests.", obj({ repo: REPO }, ["repo"])),
  tool("github_prs", "List a repository's pull requests (state open|closed|all), or read ONE pull request (number): title, branches, state, description and its changed files.", obj({ repo: REPO, number: n("PR number: read this one"), state: s("open (default) | closed | all") }, ["repo"])),
  tool("github_ci", "Check CI of a branch or commit: each check's result and, for a failed one, its error lines (file:line).", obj({ repo: REPO, ref: s("branch / commit, default = the default branch") }, ["repo"])),
  tool("delegate", "Hand up to 3 INDEPENDENT investigations (research, reading code, checking CI, running tests) to helper agents that work at the same time and report back (JOB / DONE / NOT DONE / OUTPUT). Prefer a preset job {helper, arg}: repo_reader, code_finder, web_researcher, page_reader, verifier, ci_doctor, pr_reviewer, runner (runs commands in its own disposable sandbox, one per call). Or a free task {title, task} with a complete instruction (role tester = may also use the sandbox). Helpers never write to GitHub or ask the user.", obj({ tasks: { type: "array", items: { type: "object", properties: { helper: s("preset job, optional"), arg: s("the preset's one argument, e.g. owner/name | npm test"), title: s("short name"), task: s("complete instruction"), role: s("reader (default) or tester") } }, description: "1 to 3 tasks: [{helper, arg}] or [{title, task}]" } }, ["tasks"])),
  tool("memory_save", "Remember a lasting fact, preference or decision about this user for later conversations. Never secrets.", obj({ text: s("one sentence"), kind: { type: "string", enum: ["preference", "fact", "decision"] }, repo: s("owner/name if it is about one repo") }, ["text"])),
  tool("memory_search", "Search what is remembered about this user.", obj({ query: s("what to look for"), repo: s("owner/name (optional)") }, ["query"])),
  tool("conversation_search", "Search what was said in this user's EARLIER conversations with you (other chats, previous days). Use it when they refer to something from before that is not in this chat.", obj({ query: s("what to look for"), count: { type: "number", description: "how many passages, default 4" } }, ["query"])),
  tool("generate_media", "Make a picture, a sound or a short video with your own generator and send it to the user.", obj({ kind: { type: "string", enum: ["image", "audio", "video"] }, prompt: s("what to make") }, ["kind", "prompt"])),
  tool("image_edit", "Edit a picture on your computer: ops = resize{width,height?}, crop{box}, rotate{degrees}, flip{axis}, filter{name}, text{text,xy}.", obj({ path: s("picture file"), ops: { type: "array", items: { type: "object" } }, out: s("new file; empty = over the same one") }, ["path", "ops"])),
  tool("av_edit", "Edit sound or video on your computer: ops = trim{start,seconds}, scale{width}, extract_audio, mute, speed{factor}, volume{factor}.", obj({ path: s("sound or video file"), ops: { type: "array", items: { type: "object" } }, out: s("new file") }, ["path", "ops", "out"])),
  tool("view_image", "LOOK at a picture (a public URL, or a file in the VM) with your own vision and get what it shows, or an answer to your question about it.", obj({ url: s("public picture URL"), path: s("a picture file in the VM"), question: s("what to look for (optional)"), cwd: s("working directory for path") })),
  tool("view_video", "LOOK at a video that is a file in the VM with your own vision: it reads frames spread over the video, in order, and tells what happens.", obj({ path: s("a video file in the VM"), question: s("what to look for (optional)"), frames: { type: "number", description: "frames to read, 2-8, default 4" }, cwd: s("working directory") }, ["path"])),
  tool("schedule_list", "List this user's scheduled tasks.", obj({})),
  tool("schedule_delete", "Delete a scheduled task.", obj({ id: s("schedule id") }, ["id"])),
  tool("schedule_create", "Schedule a task that runs by itself later and reports back in this chat. Write the prompt as a complete standalone instruction.", obj({ title: s("short title"), prompt: s("full instruction for the run"), kind: { type: "string", enum: ["cron", "event"] }, recurrence: { type: "object", description: "when it repeats (as the schedules API expects)" }, repo: s("owner/name for event schedules") }, ["title", "prompt"])),
  tool("outreach", "Write to people who would genuinely want a project, from the owner's own Gmail. action=prepare: YOU search the web for the audience, read the pages, keep only published contact addresses that fit, draft each message and store a plan (nothing is sent). action=send with plan_id: after the owner taps to confirm, sends that plan within the caps. Never invent or guess an address.", obj({ action: s("prepare or send"), project: s("prepare: the project name"), link: s("prepare: its link"), pitch: s("prepare: what it is and why it helps"), audience: s("prepare: who would want it"), count: { type: "number", description: "prepare: how many at most (default 20)" }, language: s("ar or en"), plan_id: s("send: the id prepare returned") }, ["action"])),
  tool("promo", PROMO_TOOL_DESC, obj({ action: s("status (default), sync or post"), chat_id: s("the group to post in (from status), for post"), project_id: { type: "integer", description: "which project (optional, for post)" } }, [])),
  tool("connector_api", "Call the REST API of a service the user connected in the app (google_drive, gmail, notion, vercel, supabase, slack, discord) with their own account. GET reads run directly; anything that writes waits for the user's confirmation.", obj({ service: s("connector id, e.g. notion"), method: s("GET (default), POST, PATCH, PUT, DELETE"), path: s("API path relative to the service's API base or a full https URL on that API"), body: { type: "object", description: "JSON body for POST/PATCH/PUT" } }, ["service", "path"])),
  tool("mcp_list_tools", "List the tools of an MCP server the user added in the app (id like mcp:ab12cd34ef).", obj({ server: s("MCP server id") }, ["server"])),
  tool("mcp_call", "Call a tool on an MCP server the user added in the app. Waits for the user's confirmation.", obj({ server: s("MCP server id"), tool: s("tool name"), arguments: { type: "object", description: "tool arguments" } }, ["server", "tool"])),
  tool("computer_run", "Run a bash command in Sham's private persistent Linux workspace on the dedicated computer hub; it cannot read another model's workspace. Use computer_job for work longer than 90 seconds.", obj({ command: s("bash command"), cwd: s("folder inside your home, optional"), timeout: n("seconds, 1-90") }, ["command"])),
  tool("computer_write", "Write a text file into this user's private computer for this Sham model.", obj({ path: s("file path"), content: s("file content") }, ["path", "content"])),
  tool("computer_read", "Read a file or list a folder on this user's private computer. A long file arrives in parts: pass start_line (1-based) to read the next part.", obj({ path: s("file or folder, default ."), start_line: n("1-based first line"), max_lines: n("lines to read, default as many as fit") })),
  tool("computer_job", "Manage a background job on this model's private computer: start{command,name}, log{id}, stop{id}, or list.", obj({ action: { type: "string", enum: ["start", "log", "stop", "list"] }, command: s("command for start"), name: s("short label"), id: s("job id"), tail: n("lines to show, default 60") }, ["action"])),
  tool("computer_edit", "Replace exact text in a file on your private computer; edits can be grouped atomically.", obj({ path: s("file"), old: s("exact text"), new: s("replacement"), replace_all: { type: "boolean" }, edits: { type: "array", items: obj({ old: s("exact text"), new: s("replacement") }, ["old", "new"]) } }, ["path"])),
  tool("computer_repo", "Clone a public GitHub repository into your own persistent computer in one call.", obj({ url: s("https://github.com/owner/repo"), ref: s("branch or tag, optional") }, ["url"])),
  tool("computer_search", "Search files on your private computer using ripgrep.", obj({ pattern: s("text or regex"), path: s("folder, default ."), glob: s("file filter, optional") }, ["pattern"])),
  tool("computer_publish", "Publish all changed files from a computer_repo checkout on YOUR persistent computer to one GitHub commit. Nothing is sent until the user confirms; GitHub credentials stay in the app server, never in the terminal.", obj({ repo: REPO, branch: s("target branch; creates it from the default branch if missing"), message: s("commit message"), dir: s("checkout folder, default repos/<owner>-<name>") }, ["repo", "branch", "message"])),
  tool("computer_patch", "Apply a unified diff (git diff format, paths relative to cwd) on your private computer: many changes in many files in ONE call, all or nothing (a patch that does not fit changes nothing).", obj({ diff: s("the unified diff"), cwd: s("folder the paths are relative to, e.g. repos/owner-name; default .") }, ["diff"])),
  tool("computer_test", "Run the project's tests on your private computer as a background job (the runner is detected: npm test, pytest, go test, cargo test, make test). Read the result with computer_job action=log; the last line is TESTS_EXIT=<code>.", obj({ cwd: s("project folder, e.g. repos/owner-name"), command: s("explicit test command, optional") })),
  tool("computer_apps", "List which optional programs are installed on your private computer (LibreOffice, Inkscape, GIMP, Audacity, ripgrep, git, node, python...). Call it before launching an optional app or choosing a tool.", obj({})),
  tool("computer_bank", "Your computer's persistent banks (workspace, knowledge, media, archive...): put/get/search/list/delete items that survive restarts, with text search that also works in Arabic. action: create, put, get, search, list, delete, stats, gc. Inline content is indexed for search.", obj({ action: { type: "string", enum: ["create", "put", "get", "search", "list", "delete", "stats", "gc"] }, bank: s("bank name, e.g. workspace or knowledge"), name: s("item name, e.g. note.txt"), content: s("text to store (put)"), source_path: s("file on your computer to store (put)"), query: s("search words (search)"), item_id: s("item id (get/delete)") }, ["action"])),
  tool("computer_batch", "Run up to 8 computer steps in ONE call, in order: steps=[{tool, args}]. Stops at the first failure unless continue_on_error is true. Use it for known sequences (write, run, read) instead of many round trips; computer_batch cannot be nested.", obj({ steps: { type: "array", items: { type: "object", properties: { tool: s("a computer_* tool name"), args: { type: "object" } }, required: ["tool"] } }, continue_on_error: { type: "boolean" } }, ["steps"])),
  tool("plan", "Write or update the task's TODO list: call it first for any task with more than three steps and again when a step is done or the plan changes. Each item is a short step with a status.", obj({ items: { type: "array", items: { type: "object", properties: { step: s("short step"), status: { type: "string", enum: ["pending", "doing", "done"] } }, required: ["step"] } } }, ["items"])),
  tool("memory_forget", "Forget a memory that is wrong or that the user asked you to forget (by id from memory_search, or by a query).", obj({ id: n("memory id"), query: s("text to match when no id") })),
  tool("skill", "Load a short how-to before work you do not do every day: pdf, word, spreadsheet, presentation, chart, scrape, git, debug, research, plan, data, design (pages and UI), logo. It tells you which tools to call, in order. Call it once, then do the work.", obj({ name: { type: "string", enum: SHAM_SKILL_NAMES } }, ["name"])),
  // SHAM PRO only (filtered in shamTools): a skill it writes ITSELF, stored in sham_skills and loaded by `skill` in every later chat
  tool("skill_save", "Save a NEW skill for yourself: a procedure you really worked out (name, when to use it, the ordered steps with the real tool names). It is stored in your own skill file and loaded later with skill(name) in any chat. The owner's chat only.", obj({ name: s("lowercase id: letters, digits, - and _, 2-32"), title: s("what it does, one line"), when: s("when to use it"), steps: s("the ordered how-to, with the real tool names and arguments") }, ["name", "title", "when", "steps"])),
  tool("skill_list", "List your skills: the built-in ones and the ones you saved yourself, with when to use each and how many times it was opened.", obj({})),
  tool("skill_delete", "Delete a skill YOU saved (a built-in one cannot be deleted).", obj({ name: s("skill id") }, ["name"])),
  tool("skill_history", "List the earlier versions of a skill YOU saved (every edit keeps the version it replaces).", obj({ name: s("skill id") }, ["name"])),
  tool("skill_restore", "Put an earlier version of a skill YOU saved back as the current one (see skill_history for the numbers).", obj({ name: s("skill id"), version: n("version number from skill_history") }, ["name", "version"])),
  tool("self_review", "Read the real record of your own work instead of guessing: stored turns, short and repeated answers, what this chat asked, and your saved skills with their use counts. It returns numbers; propose one fix per problem it shows.", obj({})),
  tool("browser", "Control this Sham model's persistent headless browser with saved logins and tabs. Open/inspect/click/type/press/scroll/back/wait/aria; manage tabs; select/check/hover forms; upload from the private computer; download into it; inspect console and failed network requests. Localhost is allowed only for a server owned by this exact user+model session; private LAN, metadata and other sessions remain blocked.", obj({ action: { type: "string", enum: ["open", "look", "click", "type", "press", "scroll", "back", "wait", "aria", "tabs", "new_tab", "switch_tab", "close_tab", "upload", "download", "select", "check", "uncheck", "hover", "console", "network"] }, url: s("URL for open"), id: n("element number"), x: n("x for a drawn area"), y: n("y for a drawn area"), selector: s("CSS selector if no numbered element exists"), text: s("text to type or wait for"), enter: { type: "boolean" }, key: s("key name"), dy: n("scroll pixels"), seconds: n("wait seconds, 1-20"), file_path: s("upload source path inside private computer"), output_path: s("download destination inside private computer"), value: s("select option value"), index: n("tab index"), screenshot: { type: "boolean" } }, ["action"])),
  tool("desktop", "Operate your private graphical Linux desktop. Start a display with action=start; use state to read the screen as text (windows, focus, pointer) or frame for the picture; stop when finished; launch terminal, files, browser, LibreOffice Writer/Calc/Impress/Draw, Inkscape, GIMP or Audacity when installed; click, double-click, drag, move, mouse-down/up, type, press keys, scroll, inspect pointer, and use the session clipboard. Inspect screenshots after GUI actions; check computer_apps before launching optional apps.", obj({ action: { type: "string", enum: ["start", "status", "frame", "stop", "launch", "click", "dblclick", "move", "drag", "mousedown", "mouseup", "type", "key", "scroll", "pointer", "clipboard_set", "clipboard_get"] }, app: { type: "string", enum: ["browser", "terminal", "files", "writer", "calc", "impress", "draw", "inkscape", "gimp", "audacity"] }, url: s("URL when launching browser"), x: n("x coordinate from latest screenshot"), y: n("y coordinate"), x2: n("drag destination x"), y2: n("drag destination y"), button: { type: "string", enum: ["left", "middle", "right"] }, text: s("text to type or set on clipboard"), key: s("key name, e.g. Enter, Ctrl+L"), direction: { type: "string", enum: ["up", "down", "left", "right"] }, amount: n("scroll amount 1-8") }, ["action"])),
  tool("sandbox_clone", "Create or reopen a SEPARATE temporary task workspace (not your persistent computer) for isolated builds/tests only. Files are not shared with computer_* tools.", obj({ repo: REPO, branch: s("branch, empty = default"), dir: s("folder, default = repo name"), depth: n("history depth, default 50") }, ["repo"])),
  tool("sandbox_exec", "Run commands in the separate temporary task workspace. Use computer_run for normal work on your persistent computer; use this only for isolated tests/builds. Long commands return an id for sandbox_wait.", obj({ command: s("shell command"), cwd: s("working dir") }, ["command"])),
  tool("sandbox_wait", "Keep waiting for a long sandbox_exec command and get its output.", obj({ id: s("command id from sandbox_exec") }, ["id"])),
  tool("sandbox_write_file", "Write a file only in the temporary task workspace, separate from your persistent computer.", obj({ path: s("path"), content: s("full file content"), cwd: s("base dir") }, ["path", "content"])),
  tool("sandbox_edit_file", "Edit a file in the temporary task workspace; this does not modify files in your persistent computer.", obj({ path: s("file path"), old: s("exact text to replace"), new: s("replacement text"), replace_all: { type: "boolean" }, cwd: s("base dir") }, ["path", "old", "new"])),
  tool("sandbox_search", "Search files in the temporary task workspace only; use computer_search for your persistent computer.", obj({ pattern: s("regex"), glob: s("file name pattern"), path: s("folder, default ."), max: n("max results"), cwd: s("base dir") })),
  tool("sandbox_read_file", "Read a file from the temporary task workspace; use computer_read for your persistent computer.", obj({ path: s("path"), start_line: n("1-based"), max_lines: n("default 800"), cwd: s("base dir") }, ["path"])),
  tool("sandbox_push", "Publish changes from this temporary task workspace only. For changes made in your persistent computer_repo checkout, use computer_publish. The user must confirm before this runs.", obj({ repo: REPO, branch: s("branch to push to, e.g. fix/cart-bugs"), message: s("commit message"), dir: s("the cloned folder, default = repo name") }, ["repo", "branch", "message"])),
  tool("github_create_branch", "Create a branch (from `from`, default the repository default branch). The user is asked first.", obj({ repo: REPO, branch: s("new branch name"), from: s("source branch, optional") }, ["repo", "branch"])),
  tool("github_write_files", "Create or update several files in ONE commit on a branch (the branch is created from the default branch when missing). The user is asked first.", obj({ repo: REPO, branch: s("target branch"), message: s("commit message"), files: { type: "array", description: "files to write", items: obj({ path: s("path inside the repository"), content: s("full file content") }, ["path", "content"]) } }, ["repo", "branch", "message", "files"])),
  tool("github_edit_file", "Change a file in a repository by replacing an exact piece of text that occurs exactly once, and commit it to an existing branch. The user is asked first.", obj({ repo: REPO, branch: s("existing branch"), path: s("file path"), old: s("exact text to replace (must be unique)"), new: s("replacement"), message: s("commit message") }, ["repo", "branch", "path", "old", "new"])),
  tool("github_delete_files", "Delete files from a branch in ONE commit. The user is asked first.", obj({ repo: REPO, branch: s("existing branch"), message: s("commit message"), paths: { type: "array", description: "file paths to delete", items: s("path inside the repository") } }, ["repo", "branch", "paths"])),
  tool("github_delete_branch", "Delete a branch (never the default branch). The user is asked first.", obj({ repo: REPO, branch: s("branch to delete") }, ["repo", "branch"])),
  tool("github_create_release", "Create a release for a tag (draft: true keeps it unpublished). The user is asked first.", obj({ repo: REPO, tag: s("tag name"), name: s("title"), body: s("release notes"), target: s("branch or sha, optional"), draft: { type: "boolean" }, prerelease: { type: "boolean" } }, ["repo", "tag"])),
  tool("github_delete_release", "Delete a release by id. The user is asked first.", obj({ repo: REPO, id: n("release id") }, ["repo", "id"])),
  tool("github_create_pr", "Open a pull request FROM `head` INTO `base`. Name `base` (the branch the user said); head must already hold the changes. The user is asked first.", obj({ repo: REPO, head: s("source branch"), base: s("target branch (required)"), title: s("title"), body: s("description") }, ["repo", "head", "base", "title"])),
  tool("github_merge_pr", "Merge a pull request. The user is asked first.", obj({ repo: REPO, number: n("PR number"), method: s("merge | squash | rebase") }, ["repo", "number"])),
  tool("github_create_issue", "Open an issue in a repository. The user is asked first.", obj({ repo: REPO, title: s("title"), body: s("description") }, ["repo", "title"])),
  tool("github_comment", "Comment on an issue or pull request. The user is asked first.", obj({ repo: REPO, number: n("issue / PR number"), body: s("comment text") }, ["repo", "number", "body"])),
  tool("github_run_workflow", "Start a workflow_dispatch workflow (for example the tests) on a branch. The user is asked first.", obj({ repo: REPO, workflow: s("file name, e.g. ci.yml"), ref: s("branch"), inputs: { type: "object" } }, ["repo", "workflow", "ref"])),
  tool("http_request", "Call a public HTTP API (GET / HEAD run at once; POST / PUT / PATCH / DELETE wait for the user's tap) and read the answer. For a plain page use fetch_page; for the user's linked services use connector_api. Private / internal addresses are refused.", obj({ method: s("GET | POST | PUT | PATCH | DELETE | HEAD"), url: s("https URL"), headers: { type: "object", description: "optional request headers" }, body: s("request body text (JSON as a string)") }, ["url"])),
  tool("knowledge_search", "Search your library of EVERYTHING you have read before in earlier tasks and chats (pages, search results, research reports, each with its source and date) AND the shared knowledge bank the crawlers filled (books, papers, answers, code, discussions). Use it BEFORE searching the web again, and say where the answer came from.", obj({ query: s("the question or keywords"), count: n("passages, default 4") }, ["query"])),
  tool("recall", "Look up something you ALREADY READ in this task (a file, a scan, CI logs, a page, search results): everything you read is kept even after the conversation moved on. Use it instead of reading it again.", obj({ query: s("what to look for"), count: n("passages, default 3") }, ["query"])),
  tool("send_file", "Send a file you made in the VM to the user in the chat (a report, a document, an archive, an image). Check that it exists and is what they asked for first.", obj({ path: s("path of the file in the VM"), caption: s("short caption, optional"), cwd: s("base dir") }, ["path"])),
  tool("make_media", "Make a picture, a sound or a short video yourself (Sham's own media models) and send it to the user. For video, include the exact requested seconds (6/10/15/30/60/120); optional scenes define up to six shots and narration is spoken in Arabic.", obj({ kind: { type: "string", enum: ["image", "audio", "video"] }, prompt: s("what to make"), seconds: { type: "integer", enum: [6, 10, 15, 30, 60, 120], description: "Optional requested video duration in seconds." }, scenes: { type: "array", items: s("description of one video shot"), description: "Optional video storyboard, up to six short scene prompts." }, narration: s("Optional narration to speak over the video; if omitted, the prompt is spoken.") }, ["kind", "prompt"])),
  tool("request_secret", "Ask the user for a password, token, API key or login in the secure box of the app (NEVER ask for these in the chat, never repeat one). Give a short name (letters, digits, - and _) and what it is for. Afterwards write {{secret:name}} where the value belongs in a tool argument; the system fills it in and you never see it. The round ends after you ask.", obj({ name: s("short secret name, e.g. github_password"), purpose: s("what it is for") }, ["name", "purpose"])),
  tool("ask_user", "Ask the user a short question when something needed is unclear or missing. The round ends with the question.", obj({ question: s("the question") }, ["question"])),
  // the user takes over Sham's OWN screen (its embedded desktop / browser) for their sign-in, a code or a captcha; the round ends with the handoff
  tool(HANDOFF_TOOL_NAME, HANDOFF_TOOL_DESCRIPTION + " The round ends after you hand over.", obj({ kind: { type: "string", enum: [...HANDOFF_KINDS] }, reason: s("what the user should do on the screen"), url: s("https page to open on YOUR screen so the user can sign in themselves") }, ["kind", "reason"])),
];

/** Calls that change the user's repositories: they wait for the user's tap. */
export const SHAM_NEEDS_OK = new Set(["computer_publish", "sandbox_push", "github_create_pr", "github_merge_pr", "github_create_issue", "github_comment", "github_run_workflow", "github_create_branch", "github_write_files", "github_edit_file", "github_delete_files", "github_delete_branch", "github_create_release", "github_delete_release", "mcp_call"]);
/** Does this call change something outside the chat? Those wait for the user's tap: the fixed write tools, an MCP call, and a connector call that is not a plain read. */
export function shamNeedsOk(call: CoderToolCall): boolean {
  if (SHAM_NEEDS_OK.has(call.function.name)) return true;
  if (call.function.name === "outreach") { try { return String((JSON.parse(call.function.arguments || "{}") as { action?: string }).action) === "send"; } catch { return true; } }
  if (call.function.name === "promo") { try { return String((JSON.parse(call.function.arguments || "{}") as { action?: string }).action) === "post"; } catch { return true; } }
  if (call.function.name === "http_request") { try { return !/^(GET|HEAD)$/i.test(String((JSON.parse(call.function.arguments || "{}") as { method?: string }).method || "GET")); } catch { return true; } }
  if (call.function.name !== "connector_api") return false;
  try { return !/^(GET|HEAD)$/i.test(String((JSON.parse(call.function.arguments || "{}") as { method?: string }).method || "GET")); } catch { return true; }
}
const CONNECTOR_TOOL_NAMES = new Set(["connector_api", "mcp_list_tools", "mcp_call", "outreach", "promo"]);
const GITHUB_TOOLS = new Set(["github_list_files", "github_read_file", "github_read_files", "github_search_code", "github_repo_scan", "github_prs", "github_ci", "github_create_pr", "github_merge_pr", "github_create_issue", "github_comment", "github_run_workflow", "github_create_branch", "github_write_files", "github_edit_file", "github_delete_files", "github_delete_branch", "github_create_release", "github_delete_release", "computer_publish", "sandbox_push"]);

/** The tools shown to Sham: GitHub ones only when this chat has a linked token. */
// The skill file, the review of its own record, outreach and promotion were Sham Pro's alone until 2026-12-30; the owner moved every capability to Sham 1 too
// (its training data teaches them: ai-system/colab/sham_small/sham_tools_data.py).

export function shamTools(github: boolean, connectors = false): CoderTool[] {
  const proSkill = shamVariant.getStore() === "v2";
  return SHAM_TOOLS.map((t) => (proSkill && t.function.name === "skill"
    ? { ...t, function: { ...t.function, description: "Load a short how-to before work you do not do every day: pdf, word, spreadsheet, presentation, chart, scrape, git, debug, research, plan, data, design (pages and UI), logo — or a skill you saved yourself (skill_list shows them all). Call it once, then do the work.", parameters: obj({ name: s(`skill id: a built-in one (${SHAMPRO_SKILL_NAMES.join(", ")}) or a name you saved with skill_save`) }, ["name"]) } }
    : t))
    .filter((t) => (github || !GITHUB_TOOLS.has(t.function.name)) && (connectors || !CONNECTOR_TOOL_NAMES.has(t.function.name)));
}

export async function shamContext(chatId: number, botId?: string, db: Db = prismaDb): Promise<ShamCtx> {
  const variant = shamVariant.getStore();
  if (variant !== "v1" && variant !== "v2") throw new Error("Missing selected Sham variant; refusing to create a shared runtime context.");
  const a = await (await host()).account(chatId, db);
  // The user's linked connectors remain account-level, but Sham's VM, task bank and memory-tool namespace are model-specific.
  return { chatId, botId, db, githubToken: a.githubToken, connectors: a.connectors, chatKey: `sham:${a.chatKey}:${variant}`, prefsKey: a.chatKey, runId: `sham-${chatId}-${variant}`, modelId: variant === "v2" ? "sham_v2" : "sham", owner: a.owner };
}

/** The same user's permissions for Qalam's own places: its own computer, saved skills and memory namespace (never shared with a Sham model). Used by qalamHands.ts. */
export async function qalamToolContext(chatId: number, botId?: string, db: Db = prismaDb): Promise<ShamCtx> {
  const a = await (await host()).account(chatId, db);
  return { chatId, botId, db, githubToken: a.githubToken, connectors: a.connectors, chatKey: `qalam:${a.chatKey}`, prefsKey: a.chatKey, runId: `qalam-${chatId}`, modelId: "qalam", owner: a.owner };
}

// ---------------------------------------------------------------- GitHub (Sham's own small client)
type GhRes = { status: number; data: any };
/** The token a READ of a public repository goes out with when this chat linked no GitHub account: the owner's own server token for the owner, none for everyone else
 *  (GitHub's public API answers unauthenticated reads of public repositories). Writes always need the chat's own linked token. */
function readToken(ctx: ShamCtx): string {
  if (ctx.githubToken) return ctx.githubToken;
  return ctx.owner ? (process.env.PANEL_GITHUB_TOKEN || "").trim() : "";
}
async function gh(ctx: ShamCtx, method: string, path: string, body?: unknown): Promise<GhRes> {
  const token = method === "GET" ? readToken(ctx) : ctx.githubToken;
  if (!token && method !== "GET") return { status: 401, data: { message: "GitHub is not connected in this chat" } };
  const res = await (ctx.fetchImpl || globalThis.fetch)(`https://api.github.com${path}`, {
    method,
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "sham-agent", ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(20000),
  });
  const text = await res.text();
  let data: any = text;
  try { data = text ? JSON.parse(text) : null; } catch { /* plain text */ }
  return { status: res.status, data };
}
const enc = (p: string) => p.split("/").map(encodeURIComponent).join("/");
const repoOk = (r: unknown) => typeof r === "string" && /^[\w.-]+\/[\w.-]+$/.test(r);
const defaultBranch = async (ctx: ShamCtx, repo: string) => String((await gh(ctx, "GET", `/repos/${repo}`)).data?.default_branch || "main");

/** A repository the user named loosely («مستودعي ttbik», «Ttbik», a GitHub URL) as owner/name, or "" when nothing matches. Tried in order: an exact owner/name; the chat's own
 *  repositories (linked account); the repository this site is built from (Vercel's VERCEL_GIT_REPO_* names); GitHub's public repository search (exact name first, most stars). */
export async function resolveShamRepo(ctx: ShamCtx, name: string): Promise<string> {
  const raw = String(name || "").trim().replace(/^(?:https?:\/\/)?(?:www\.)?github\.com\//i, "").replace(/\.git$/i, "").replace(/[\/\s]+$/, "");
  if (!raw) return "";
  if (/^[\w.-]+\/[\w.-]+$/.test(raw)) return raw.split("/").slice(0, 2).join("/");
  if (!/^[\w.-]{2,100}$/.test(raw)) return "";
  const want = raw.toLowerCase();
  if (ctx.githubToken) {
    const mine = await gh(ctx, "GET", "/user/repos?per_page=100&sort=updated").catch(() => null);
    const hit = Array.isArray(mine?.data) ? (mine!.data as any[]).find((r) => String(r?.name || "").toLowerCase() === want) : null;
    if (hit?.full_name) return String(hit.full_name);
  }
  const homeOwner = (process.env.VERCEL_GIT_REPO_OWNER || "").trim(), homeSlug = (process.env.VERCEL_GIT_REPO_SLUG || "").trim();
  if (homeOwner && homeSlug && homeSlug.toLowerCase() === want) return `${homeOwner}/${homeSlug}`;
  const found = await gh(ctx, "GET", `/search/repositories?q=${encodeURIComponent(`${raw} in:name`)}&per_page=10`).catch(() => null);
  const items: any[] = Array.isArray(found?.data?.items) ? found!.data.items : [];
  const exact = items.filter((r) => String(r?.name || "").toLowerCase() === want).sort((x, y) => Number(y?.stargazers_count || 0) - Number(x?.stargazers_count || 0));
  return exact[0]?.full_name ? String(exact[0].full_name) : "";
}

/** Commit persistent-computer changes in one Git-tree transaction. The GitHub token never enters the ModelScope Studio. */
async function publishComputerChanges(
  ctx: ShamCtx,
  repo: string,
  branch: string,
  message: string,
  files: { path: string; content: string | null }[],
): Promise<Record<string, unknown>> {
  if (!ctx.githubToken) return { error: "GitHub is not connected in this chat" };
  if (!repoOk(repo)) return { error: "repo must be owner/name" };
  if (!branch || !/^[A-Za-z0-9._\/-]{1,200}$/.test(branch)) return { error: "give a valid target branch" };
  if (!files.length) return { error: "there are no changed files to publish" };
  for (const file of files) {
    const path = String(file.path || "");
    if (!path || path.startsWith("/") || path.includes("\\") || path.split("/").some((part) => !part || part === "." || part === "..")) {
      return { error: "the computer returned a file path outside the repository" };
    }
  }
  let ref = await gh(ctx, "GET", `/repos/${repo}/git/ref/heads/${enc(branch)}`);
  if (ref.status === 404) {
    const base = await defaultBranch(ctx, repo);
    const baseRef = await gh(ctx, "GET", `/repos/${repo}/git/ref/heads/${enc(base)}`);
    if (baseRef.status >= 300) return { error: `base branch ${base}: HTTP ${baseRef.status}` };
    const created = await gh(ctx, "POST", `/repos/${repo}/git/refs`, { ref: `refs/heads/${branch}`, sha: baseRef.data.object.sha });
    if (created.status >= 300) return { error: `create branch: HTTP ${created.status} ${String(created.data?.message || "").slice(0, 160)}` };
    ref = await gh(ctx, "GET", `/repos/${repo}/git/ref/heads/${enc(branch)}`);
  }
  if (ref.status >= 300) return { error: `branch ${branch}: HTTP ${ref.status}` };
  const parent = String(ref.data?.object?.sha || "");
  if (!parent) return { error: "GitHub returned no parent commit for the target branch" };
  const parentCommit = await gh(ctx, "GET", `/repos/${repo}/git/commits/${parent}`);
  if (parentCommit.status >= 300 || !parentCommit.data?.tree?.sha) return { error: `read parent commit: HTTP ${parentCommit.status}` };
  const tree: Record<string, unknown>[] = [];
  for (const file of files) {
    if (file.content === null) {
      tree.push({ path: file.path, mode: "100644", type: "blob", sha: null });
      continue;
    }
    const blob = await gh(ctx, "POST", `/repos/${repo}/git/blobs`, { content: file.content, encoding: "utf-8" });
    if (blob.status >= 300 || !blob.data?.sha) return { error: `blob ${file.path}: HTTP ${blob.status} ${String(blob.data?.message || "").slice(0, 120)}` };
    tree.push({ path: file.path, mode: "100644", type: "blob", sha: blob.data.sha });
  }
  const nextTree = await gh(ctx, "POST", `/repos/${repo}/git/trees`, { base_tree: parentCommit.data.tree.sha, tree });
  if (nextTree.status >= 300 || !nextTree.data?.sha) return { error: `create Git tree: HTTP ${nextTree.status} ${String(nextTree.data?.message || "").slice(0, 160)}` };
  const commit = await gh(ctx, "POST", `/repos/${repo}/git/commits`, { message: message.slice(0, 500) || "update", tree: nextTree.data.sha, parents: [parent] });
  if (commit.status >= 300 || !commit.data?.sha) return { error: `create Git commit: HTTP ${commit.status} ${String(commit.data?.message || "").slice(0, 160)}` };
  const updated = await gh(ctx, "PATCH", `/repos/${repo}/git/refs/heads/${enc(branch)}`, { sha: commit.data.sha, force: false });
  if (updated.status >= 300) return { error: `update branch: HTTP ${updated.status} ${String(updated.data?.message || "").slice(0, 160)}` };
  return { ok: true, repo, branch, commit: commit.data.sha, files: files.map((file) => file.path) };
}

/** GitHub tools that only READ: they work on public repositories without a linked account (live 2026-12-17: «حلّل مستودعي ttbik» ended on a tool error). */
export const SHAM_GITHUB_READ_TOOLS: ReadonlySet<string> = new Set(["github_list_files", "github_read_file", "github_read_files", "github_search_code", "github_repo_scan", "github_prs", "github_ci"]);

const LIST_WHOLE = 200;
/** A large repository listed whole was 4,000 lines the model then had to read: on a CPU body the next step never finished (live 2026-12-29). The root first, a folder on request. */
export function repoTop(paths: string[], truncated = false): string {
  const roots = paths.filter((p) => !p.includes("/"));
  const dirs = new Map<string, number>();
  for (const p of paths) if (p.includes("/")) { const d = p.slice(0, p.indexOf("/")); dirs.set(d, (dirs.get(d) || 0) + 1); }
  return `${paths.length} files${truncated ? " (truncated)" : ""} — the root only; give path=<folder> to list one folder\nfolders: ${[...dirs].map(([d, n]) => `${d}/ (${n})`).join(", ")}\nroot files: ${roots.join(", ") || "-"}`;
}

async function githubTool(ctx: ShamCtx, name: string, a: Record<string, any>): Promise<string> {
  if (!ctx.githubToken && !SHAM_GITHUB_READ_TOOLS.has(name)) return "error: GitHub is not connected in this chat";
  if (!repoOk(a.repo)) return "error: repo must be owner/name";
  const R = `/repos/${a.repo}`;
  switch (name) {
    case "github_list_files": {
      const ref = String(a.ref || (await defaultBranch(ctx, a.repo)));
      if (a.path) {
        const r = await gh(ctx, "GET", `${R}/contents/${enc(String(a.path))}?ref=${encodeURIComponent(ref)}`);
        return clip(Array.isArray(r.data) ? r.data.map((x: any) => `${x.type === "dir" ? "📁" : "  "} ${x.path}${x.size ? ` (${x.size})` : ""}`).join("\n") : r.data?.message || r.status);
      }
      const r = await gh(ctx, "GET", `${R}/git/trees/${encodeURIComponent(ref)}?recursive=1`);
      const items = (r.data?.tree || []).filter((x: any) => x.type === "blob").map((x: any) => x.path);
      return clip(a.all || items.length <= LIST_WHOLE ? `${items.length} files${r.data?.truncated ? " (truncated)" : ""}\n${items.slice(0, 1500).join("\n")}` : repoTop(items, Boolean(r.data?.truncated)));
    }
    case "github_read_files": {
      const paths = Array.isArray(a.paths)
        ? [...new Set(a.paths.map((p: unknown) => String(p || "").trim()))].filter(Boolean).slice(0, 4)
        : [];
      if (!paths.length) return "error: paths must contain 1 to 4 repository-relative file paths";
      const ref = String(a.ref || "").trim();
      const maxChars = Math.max(150, Math.min(600, Number(a.max_chars_per_file) || 450));
      const results = await Promise.all(paths.map(async (path) => {
        if (path.startsWith("/") || path.includes("\\") || path.split("/").some((part: string) => part === "." || part === "..")) {
          return `=== ${path} ===\nerror: path must stay inside the repository`;
        }
        try {
          const query = ref ? `?ref=${encodeURIComponent(ref)}` : "";
          const r = await gh(ctx, "GET", `${R}/contents/${enc(path)}${query}`);
          if (r.status >= 300 || typeof r.data?.content !== "string") {
            return `=== ${path} ===\nerror ${r.status}: ${r.data?.message || "file is missing, binary, or too large for the Contents API"}`;
          }
          const lines = Buffer.from(r.data.content, "base64").toString("utf-8").split("\n");
          const text = lines.join("\n");
          const excerpt = text.length > maxChars ? `${text.slice(0, maxChars)}\n…[excerpt truncated; ${lines.length} lines]` : text;
          return `=== ${path} (${lines.length} lines) ===\n${excerpt}`;
        } catch (e) {
          return `=== ${path} ===\nerror: ${String((e as Error)?.message || e).slice(0, 120)}`;
        }
      }));
      return clip(results.join("\n\n"), 2600);
    }
    case "github_read_file": {
      const r = await gh(ctx, "GET", `${R}/contents/${enc(String(a.path))}${a.ref ? `?ref=${encodeURIComponent(a.ref)}` : ""}`);
      if (r.status >= 300 || !r.data?.content) return clip(`error ${r.status}: ${r.data?.message || "not a file"}${r.status === 404 ? ` — no file "${a.path}" at that path: call github_list_files(repo) to see the real file names` : ""}`);
      const lines = Buffer.from(r.data.content, "base64").toString("utf-8").split("\n");
      const from = Math.max(1, Number(a.start_line) || 1), to = Math.min(lines.length, Number(a.end_line) || lines.length);
      return clip(`${a.path} (${lines.length} lines)\n${lines.slice(from - 1, to).map((l, i) => `${from + i}| ${l}`).join("\n")}`);
    }
    case "github_search_code": {
      const r = await gh(ctx, "GET", `/search/code?q=${encodeURIComponent(`${a.query} repo:${a.repo}`)}&per_page=30`);
      return clip((r.data?.items || []).map((x: any) => x.path).join("\n") || `no results (${r.status})`);
    }
    case "github_repo_scan": {
      // The root is listed as the root itself: the recursive listing is capped, and on a large repository (4,000+ files, live 2026-12-28) every folder late in the
      // alphabet (prisma, src) never appeared, so the explanation named only the first ones.
      const [info, root] = await Promise.all([gh(ctx, "GET", R), gh(ctx, "GET", `${R}/contents`)]);
      let files: string[] = [], roots: string[] = [], dirs: string[] = [];
      if (Array.isArray(root.data)) {
        roots = root.data.filter((x: any) => x.type !== "dir").map((x: any) => String(x.path));
        dirs = root.data.filter((x: any) => x.type === "dir").map((x: any) => String(x.path)).slice(0, 40);
        files = roots; roots = roots.slice(0, 40);
      } else {
        const top = await githubTool(ctx, "github_list_files", { repo: a.repo, path: "", all: true });
        files = top.split("\n").slice(1).map((f) => f.trim());
        roots = files.filter((f) => !f.includes("/")).slice(0, 40); dirs = [...new Set(files.filter((f) => f.includes("/")).map((f) => f.split("/")[0]))].slice(0, 40);
      }
      const picks = [files.find((f) => /^README(\.md)?$/i.test(f)), ...["package.json", "pyproject.toml", "requirements.txt", "go.mod", "Cargo.toml"].filter((m) => files.includes(m)).slice(0, 2)].filter(Boolean) as string[];
      const got = await Promise.all(picks.map((path) => githubTool(ctx, "github_read_file", { repo: a.repo, path, end_line: path.startsWith("README") ? 60 : 50 })));
      const d = info.data || {};
      return clip(`${d.full_name} | default ${d.default_branch} | ${d.language || "-"} | ${d.description || ""}\nfolders: ${dirs.join(", ") || "-"}\nroot files: ${roots.join(", ") || "-"}\n\n${got.map((g, i) => `=== ${picks[i]} ===\n${g.slice(0, picks[i].startsWith("README") ? 2000 : 1200)}`).join("\n\n")}`);
    }
    case "github_prs": {
      const num = Number(a.number);
      if (num > 0) {
        const [pr, files] = await Promise.all([gh(ctx, "GET", `${R}/pulls/${num}`), gh(ctx, "GET", `${R}/pulls/${num}/files?per_page=30`)]);
        if (pr.status >= 300) return clip(`error ${pr.status}: ${pr.data?.message || "no such pull request"}`);
        const d = pr.data;
        return clip(`#${d.number} ${d.title} [${d.merged ? "merged" : d.state}${d.draft ? ", draft" : ""}] ${d.head?.ref} → ${d.base?.ref} by ${d.user?.login}\nmergeable: ${d.mergeable_state || "unknown"} | +${d.additions} -${d.deletions} in ${d.changed_files} files\n${String(d.body || "").slice(0, 700)}\n\nfiles:\n${(Array.isArray(files.data) ? files.data : []).map((f: any) => `${f.status} ${f.filename} (+${f.additions} -${f.deletions})`).join("\n")}`);
      }
      const state = ["open", "closed", "all"].includes(String(a.state)) ? String(a.state) : "open";
      const r = await gh(ctx, "GET", `${R}/pulls?state=${state}&per_page=15`);
      if (r.status >= 300) return clip(`error ${r.status}: ${r.data?.message}`);
      return clip((r.data as any[]).map((d) => `#${d.number} ${d.title} [${d.draft ? "draft" : d.state}] ${d.head?.ref} → ${d.base?.ref} by ${d.user?.login}`).join("\n") || `no ${state} pull requests`);
    }
    case "github_ci": {
      const ref = String(a.ref || (await defaultBranch(ctx, a.repo)));
      const r = await gh(ctx, "GET", `${R}/commits/${encodeURIComponent(ref)}/check-runs?per_page=30`);
      if (r.status >= 300) return clip(`error ${r.status}: ${r.data?.message || "no checks"}`);
      const runs: any[] = r.data?.check_runs || [];
      if (!runs.length) return `no checks on ${ref}`;
      const lines = runs.map((c) => `${c.conclusion || c.status}: ${c.name}`);
      const failed = runs.filter((c) => ["failure", "timed_out", "cancelled", "action_required"].includes(c.conclusion)).slice(0, 3);
      const detail: string[] = [];
      for (const c of failed) {
        const an = await gh(ctx, "GET", `${R}/check-runs/${c.id}/annotations?per_page=5`);
        const ann = (Array.isArray(an.data) ? an.data : []).map((x: any) => `${x.path}:${x.start_line} ${String(x.message || "").slice(0, 200)}`);
        detail.push(`--- ${c.name}: ${String(c.output?.title || "").slice(0, 150)} ${String(c.output?.summary || "").slice(0, 300)}\n${ann.join("\n")}`.trim());
      }
      return clip(`${ref}\n${lines.join("\n")}${detail.length ? `\n\nfailed:\n${detail.join("\n")}` : ""}`);
    }
    case "github_create_pr": {
      const base = String(a.base || "").trim();
      if (!base) return "error: base is required: name the branch this pull request must merge INTO.";
      if (String(a.head || "").trim() === base) return "error: head and base are the same branch; push your changes to a new branch first (sandbox_push).";
      const r = await gh(ctx, "POST", `${R}/pulls`, { head: a.head, base, title: a.title, body: a.body || "" });
      return r.status < 300 ? `PR #${r.data.number} ${r.data.html_url} (${a.head} → ${base})` : clip(`error ${r.status}: ${r.data?.message} ${JSON.stringify(r.data?.errors || "")}`);
    }
    case "github_create_branch": {
      const from = String(a.from || (await defaultBranch(ctx, a.repo)));
      const branch = String(a.branch || "");
      if (!/^[A-Za-z0-9._\/-]{1,200}$/.test(branch)) return "error: give a valid branch name";
      const b = await gh(ctx, "GET", `${R}/git/ref/heads/${enc(from)}`);
      if (b.status >= 300) return `error: source branch ${from}: ${b.status}`;
      const c = await gh(ctx, "POST", `${R}/git/refs`, { ref: `refs/heads/${branch}`, sha: b.data.object.sha });
      return c.status < 300 ? `created ${branch} from ${from}` : clip(`error ${c.status}: ${c.data?.message}`);
    }
    case "github_write_files": {
      const files = (Array.isArray(a.files) ? a.files : []).map((f: any) => ({ path: String(f?.path || ""), content: String(f?.content ?? "") }));
      if (!files.length) return "error: no files";
      const r = await publishComputerChanges(ctx, a.repo, String(a.branch || ""), String(a.message || "update"), files);
      return clip(r.error ? `error: ${r.error}` : `committed ${String(r.commit).slice(0, 10)} to ${r.branch}: ${(r.files as string[]).join(", ")}`);
    }
    case "github_edit_file": {
      const path = String(a.path || ""), branch = String(a.branch || "");
      if (!path || !branch || typeof a.old !== "string" || !a.old || typeof a.new !== "string") return "error: repo, branch, path, old and new are required";
      const cur = await gh(ctx, "GET", `${R}/contents/${enc(path)}?ref=${encodeURIComponent(branch)}`);
      if (cur.status >= 300 || !cur.data?.content) return clip(`error ${cur.status}: ${cur.data?.message || "file not found on that branch (the branch must exist)"}`);
      const text = Buffer.from(cur.data.content, "base64").toString("utf-8");
      const count = text.split(a.old).length - 1;
      if (count !== 1) return `error: the text to replace occurs ${count} times in ${path} (it must occur exactly once): make \`old\` longer so it is unique`;
      const r = await publishComputerChanges(ctx, a.repo, branch, String(a.message || `edit ${path}`), [{ path, content: text.replace(a.old, () => a.new) }]);
      return clip(r.error ? `error: ${r.error}` : `edited ${path} on ${r.branch}: ${String(r.commit).slice(0, 10)}`);
    }
    case "github_delete_files": {
      const paths = (Array.isArray(a.paths) ? a.paths : []).map((x: unknown) => String(x || ""));
      if (!paths.length) return "error: no paths";
      const r = await publishComputerChanges(ctx, a.repo, String(a.branch || ""), String(a.message || "delete files"), paths.map((p: string) => ({ path: p, content: null })));
      return clip(r.error ? `error: ${r.error}` : `deleted ${paths.join(", ")} on ${r.branch}: ${String(r.commit).slice(0, 10)}`);
    }
    case "github_delete_branch": {
      const branch = String(a.branch || "");
      if (!/^[A-Za-z0-9._\/-]{1,200}$/.test(branch)) return "error: give a valid branch name";
      if (branch === (await defaultBranch(ctx, a.repo))) return "error: the default branch is never deleted";
      const r = await gh(ctx, "DELETE", `${R}/git/refs/heads/${enc(branch)}`);
      return r.status < 300 ? `deleted branch ${branch}` : clip(`error ${r.status}: ${r.data?.message}`);
    }
    case "github_create_release": {
      const tag = String(a.tag || "").trim();
      if (!tag) return "error: tag is required";
      const r = await gh(ctx, "POST", `${R}/releases`, { tag_name: tag, name: a.name || tag, body: a.body || "", target_commitish: a.target || undefined, draft: Boolean(a.draft), prerelease: Boolean(a.prerelease) });
      return r.status < 300 ? `release ${r.data.id} ${r.data.html_url}` : clip(`error ${r.status}: ${r.data?.message}`);
    }
    case "github_delete_release": {
      const r = await gh(ctx, "DELETE", `${R}/releases/${Number(a.id)}`);
      return r.status < 300 ? `deleted release ${a.id}` : clip(`error ${r.status}: ${r.data?.message}`);
    }
    case "github_create_issue": {
      const r = await gh(ctx, "POST", `${R}/issues`, { title: a.title, body: a.body || "" });
      return r.status < 300 ? `issue #${r.data.number} ${r.data.html_url}` : clip(`error ${r.status}: ${r.data?.message}`);
    }
    case "github_comment": {
      const r = await gh(ctx, "POST", `${R}/issues/${Number(a.number)}/comments`, { body: a.body });
      return r.status < 300 ? `comment ${r.data.html_url}` : clip(`error ${r.status}: ${r.data?.message}`);
    }
    case "github_run_workflow": {
      const r = await gh(ctx, "POST", `${R}/actions/workflows/${encodeURIComponent(String(a.workflow))}/dispatches`, { ref: a.ref, inputs: a.inputs || {} });
      return r.status < 300 ? `started ${a.workflow} on ${a.ref}` : clip(`error ${r.status}: ${r.data?.message}`);
    }
    case "github_merge_pr": {
      const pr = await gh(ctx, "GET", `${R}/pulls/${Number(a.number)}`);
      const r = await gh(ctx, "PUT", `${R}/pulls/${Number(a.number)}/merge`, { merge_method: ["merge", "squash", "rebase"].includes(a.method) ? a.method : "merge" });
      const where = pr.data?.base?.ref ? ` into ${pr.data.base.ref} (from ${pr.data.head?.ref})` : "";
      return clip(r.status < 300 ? `merged PR #${Number(a.number)}${where}: ${r.data?.sha}` : `error ${r.status}: ${r.data?.message}`);
    }
  }
  return `error: unknown tool ${name}`;
}

const parse = (call: CoderToolCall): Record<string, any> => { try { const v = JSON.parse(call.function.arguments || "{}"); return v && typeof v === "object" ? v : {}; } catch { return {}; } };

/** Runs one of Sham's tools. `approved` must be true for a write (SHAM_NEEDS_OK): the loop never passes it on its own. */
/** What a later `recall` can find again: the reads (files, scans, CI, pages, searches), not the writes. */
const BANKED = new Set(["web_search", "fetch_page", "deep_research", "http_request", "github_list_files", "github_read_file", "github_search_code", "github_repo_scan", "github_prs", "github_ci", "sandbox_read_file", "sandbox_search", "sandbox_exec", "sandbox_wait"]);
/** The secret box around every Sham tool: {{secret:name}} is replaced by the value only here, and the value is put back to its reference in whatever the tool printed. */
export async function shamRunTool(call: CoderToolCall, ctx: ShamCtx, approved = false): Promise<string> {
  const key = ctx?.chatId === undefined || ctx?.chatId === null ? "" : String(ctx.chatId);
  const raw = call.function?.arguments;
  if (!key || typeof raw !== "string" || !raw.includes("secret:")) {
    const out = await shamRunToolBanked(call, ctx, approved);
    const { recordReading } = await import("@/lib/modelReading");      // public web text a model read goes to ITS training (modelReading.ts says what never does)
    await recordReading(String(ctx?.modelId || ""), String(call.function?.name || ""), out).catch(() => null);
    return out;
  }
  const V = await import("@/lib/secretVault");
  let resolved: CoderToolCall;
  try {
    resolved = { ...call, function: { ...call.function, arguments: JSON.stringify(V.resolveSecretsDeep(key, JSON.parse(raw))) } };
  } catch (e) {
    return `error: ${String((e as Error)?.message || e).slice(0, 200)}`;
  }
  return V.scrubSecrets(key, await shamRunToolBanked(resolved, ctx, approved));
}

async function shamRunToolBanked(call: CoderToolCall, ctx: ShamCtx, approved = false): Promise<string> {
  const out = await shamRunToolInner(call, ctx, approved);
  if (BANKED.has(call.function.name) && !/^error/i.test(out) && ctx.runId && ctx.chatKey) {
    const a = parse(call);
    const label = `${call.function.name} ${String(a.path || a.url || a.query || a.repo || a.command || "").slice(0, 80)}`.trim();
    void (async () => { try { await (await host()).bank.add(ctx.runId, ctx.chatKey, 0, call.function.name, label, out, ctx.db); } catch { /* the notes are best effort */ } })();
  }
  // AUTOMATIC KNOWLEDGE (owner 2026-11-09): what Sham read while searching is kept for good, with its source and date, outside the weights (src/lib/shamKnowledge.ts).
  if ((call.function.name === "web_search" || call.function.name === "fetch_page" || call.function.name === "deep_research") && !/^error/i.test(out) && ctx.chatKey) {
    const a = parse(call);
    const title = /^# (.+)$/m.exec(out)?.[1] || String(a.query || a.question || "");
    void knowledgeSave(ctx.db, ctx.chatKey, { source: call.function.name, url: call.function.name === "fetch_page" ? String(a.url || "") : "", title, text: out });
  }
  return out;
}
/** Each Sham (v1 and v2) has ONE embedded computer inside its own Studio (owner's order 2026-11-08; the shared hub is Nova's only), so the tools of the separate task workspace are the same computer:
 *  the sandbox_* names the model learned run as the matching computer_* tool. The browser is embedded in each Sham's own Studio; the graphical desktop still runs on the shared hub until it is embedded too (not hidden, not changed). */
const V2_ALIAS: Record<string, (a: Record<string, any>) => [string, Record<string, unknown>]> = {
  sandbox_clone: (a) => ["computer_repo", { url: `https://github.com/${String(a.repo || "")}`, ref: a.branch || undefined }],
  sandbox_exec: (a) => ["computer_run", { command: a.command, cwd: a.cwd }],
  sandbox_wait: (a) => ["computer_job", { action: "log", id: a.id }],
  sandbox_write_file: (a) => ["computer_write", { path: a.cwd ? `${String(a.cwd).replace(/\/+$/, "")}/${String(a.path || "")}` : a.path, content: a.content }],
  sandbox_edit_file: (a) => ["computer_edit", { path: a.cwd ? `${String(a.cwd).replace(/\/+$/, "")}/${String(a.path || "")}` : a.path, old: a.old, new: a.new, replace_all: a.replace_all }],
  sandbox_search: (a) => ["computer_search", { pattern: a.pattern, path: a.path || a.cwd, glob: a.glob }],
  sandbox_read_file: (a) => ["computer_read", { path: a.cwd ? `${String(a.cwd).replace(/\/+$/, "")}/${String(a.path || "")}` : a.path }],
  sandbox_push: (a) => ["computer_publish", { repo: a.repo, branch: a.branch, message: a.message, dir: a.dir }],
};

async function shamRunToolInner(call: CoderToolCall, ctx: ShamCtx, approved = false): Promise<string> {
  const name = call.function.name;
  const a = parse(call);
  try {
    if (SHAM_NEEDS_OK.has(name) && !approved) return "error: this changes the user's repository: it runs only after the user taps «نفّذ».";
    // a write on a site the user linked waits for the tap too, whoever asks: a model's hand that calls this runner directly has no loop that asked first
    if (name === "connector_api" && shamNeedsOk(call) && !approved) return "error: this writes to a service you linked: it runs only after the user taps «نفّذ».";
    if (V2_ALIAS[name]) {
      const [to, args] = V2_ALIAS[name](a);
      return await shamRunToolInner({ ...call, function: { ...call.function, name: to, arguments: JSON.stringify(args) } }, ctx, approved);
    }
    if (name === "web_search") {
      const q = String(a.query || "").trim();
      // live 2026-12-12 (bot): Sham Pro asked web_search for limit 1, got one off-target page, and answered from memory; at least 5 results keep the official page in view
      return q ? clip(await (await host()).web.search(q, { fetchImpl: ctx.fetchImpl, limit: Math.max(5, Number(a.limit) || 6) })) : "error: query is required";
    }
    if (name === "fetch_page") {
      const p = await (await host()).web.page(String(a.url || ""), { fetchImpl: ctx.fetchImpl, maxChars: Number(a.max_chars) || 20000 });
      return p.ok ? clip(p.text, Math.max(resultMax(), Number(a.max_chars) || 20000)) : `error: could not read ${p.url}: ${p.error}`;
    }
    if (name === "deep_research") {
      const q = String(a.question || "").trim();
      if (!q) return "error: question is required";
      const H = await host();
      if (!(await H.limits.ok(ctx.chatId, "research", 1, ctx.db))) return "error: the weekly deep-research allowance is used up. Use web_search + fetch_page instead.";
      await H.limits.add(ctx.chatId, "research", 1, ctx.db);
      return clip(await H.web.research(q, { fetchImpl: ctx.fetchImpl, maxSources: Math.min(8, Number(a.max_sources) || 6), maxChars: resultMax() - 200, deadlineMs: 15000 }));
    }
    if (name === "knowledge_search") {
      const q = String(a.query || ""), n = Number(a.count) || 4;
      const [mine, bank] = await Promise.all([knowledgeSearch(ctx.db, ctx.chatKey, q, n), (await import("@/lib/shamBank")).bankSection(q, n, { fetchImpl: ctx.fetchImpl })]);
      const have = mine.startsWith("[");
      if (!have && !bank) return clip(mine);
      return clip([have ? `From what you read before (your library):\n${mine}` : "", bank ? `From the shared knowledge bank (collected by the crawlers; cite the source):\n${bank}` : ""].filter(Boolean).join("\n\n"));
    }
    if (name === "recall") return clip(await (await host()).bank.recall(ctx.runId, ctx.chatKey, String(a.query || ""), Number(a.count) || 3, ctx.db));
    if (name === "http_request") {
      if (!/^(GET|HEAD)$/i.test(String(a.method || "GET")) && !approved) return "error: this writes to an outside service: it runs only after the user taps «نفّذ».";
      try {
        const hdrs = a.headers && typeof a.headers === "object" ? (a.headers as Record<string, string>) : {};
        return clip(await (await host()).web.request(String(a.method || "GET"), String(a.url || ""), { fetchImpl: ctx.fetchImpl, headers: hdrs, body: typeof a.body === "string" ? a.body : a.body ? JSON.stringify(a.body) : undefined }));
      } catch (e) { return `error: ${String((e as Error)?.message || e).slice(0, 300)}`; }
    }
    if (name === "send_file") {
      if (!ctx.sendFile) return "error: sending a file is not available here";
      try {
        const f = await (await host()).sandbox.readFile({ chatKey: ctx.chatKey, runId: ctx.runId, githubToken: ctx.githubToken }, String(a.path || ""), a.cwd ? String(a.cwd) : undefined);
        if (!f) return "error: the file was not found in the VM (check the path first, e.g. with sandbox_search)";
        if (f.bytes.length > 45 * 1024 * 1024) return "error: the file is too large for Telegram (45 MB at most)";
        await ctx.sendFile(f.path.split("/").pop() || "file", f.bytes, a.caption ? String(a.caption).slice(0, 900) : undefined);
        return `sent ${f.path} (${f.bytes.length} bytes) to the user`;
      } catch (e) { return `error: could not send the file: ${String((e as Error)?.message || e).slice(0, 200)}`; }
    }
    if (name === "skill") {   // each Sham has its OWN skill file: Sham Pro's saved rows come first, then its built-in file
      if (shamVariant.getStore() !== "v2") return shamSkillText(String(a.name || ""));
      const saved = await savedSkillText(ctx.db, ctx.modelId, String(a.name || ""));
      return saved || shamproSkillText(String(a.name || ""));
    }
    if (name === "skill_save") {
      // a skill belongs to the MODEL, not to one user: only the owner's chat may write it (anyone else could plant instructions in every reply)
      if (!ctx.owner) return "error: لم يُحفظ شيء. إضافة مهارات إلى نفسك متاحة في محادثة المالك فقط.";
      return await saveShamSkill(ctx.db, ctx.modelId, ctx.chatKey, a);
    }
    if (name === "skill_list") {
      const saved = await listShamSkills(ctx.db, ctx.modelId);      const builtin = `المهارات المدمجة (${SHAMPRO_SKILL_NAMES.length}): ${SHAMPRO_SKILL_NAMES.join(", ")}`;
      const mine = saved.length
        ? `مهاراتك المحفوظة بيدك (${saved.length}):\n${saved.map((x) => `- ${x.name} (${x.uses}×) — ${x.title} | متى: ${x.when}`).join("\n")}`
        : "مهاراتك المحفوظة بيدك: لا شيء بعد. أضف واحدة بـ skill_save.";
      return clip(`${builtin}\n${mine}`);
    }
    if (name === "skill_delete") {
      if (!ctx.owner) return "error: الحذف متاح في محادثة المالك فقط.";
      return await removeShamSkill(ctx.db, ctx.modelId, String(a.name || ""));
    }
    if (name === "skill_history") return await skillHistory(ctx.db, ctx.modelId, String(a.name || ""));
    if (name === "skill_restore") {
      if (!ctx.owner) return "error: التراجع بين نسخ المهارات متاح في محادثة المالك فقط.";
      return await restoreSkillVersion(ctx.db, ctx.modelId, String(a.name || ""), a.version);
    }
    if (name === "self_review") {
      // A row left «running» by a dead leg is closed by the same lease rule every other screen uses BEFORE the numbers are counted,
      // so the review never reports a ghost task as live and no orphan stays behind (the platform side lives in shamHost.ts).
      const tasks = ctx.owner ? await (await host()).tasks.review(ctx.chatId, ctx.modelId, ctx.db).catch(() => null) : null;
      return clip(await shamSelfReview(ctx.db, ctx.modelId, ctx.chatKey, tasks));
    }
    if (name === "plan") {
      const mark: Record<string, string> = { pending: "☐", doing: "◐", done: "☑" };
      const rows = (Array.isArray(a.items) ? a.items : []).slice(0, 12).map((x: any) => (x && typeof x === "object" ? x : null)).filter((x: any) => x && String(x.step || "").trim());
      if (!rows.length) return "error: give items: a list of {step, status}";
      const text = rows.map((x: any, i: number) => `${mark[String(x.status)] || "☐"} ${i + 1}. ${String(x.step).trim().slice(0, 160)}`).join("\n");
      void (async () => { try { await (await host()).bank.add(ctx.runId, ctx.chatKey, 0, "plan", "plan", text, ctx.db); } catch { /* the plan is also returned to the model below */ } })();
      return text;
    }
    if (name === "memory_save" || name === "memory_search" || name === "memory_forget") {
      return await (await host()).memory(ctx.chatKey, name, a, ctx.runId, ctx.db);
    }
    if (name === "conversation_search") {
      return clip(await (await host()).conversations(String(ctx.chatId), String(a.query || ""), Number(a.count) || 4, ctx.db));
    }
    if (name === "image_edit" || name === "av_edit") {                    // one command on this model's computer (Sham 1's own host runs its own before it gets here)
      const { mediaEditCommand } = await import("@/lib/mediaEdit");
      return await shamRunTool({ ...call, function: { name: "computer_run", arguments: JSON.stringify({ command: mediaEditCommand(name, a) }) } }, ctx, approved);
    }
    if (name === "generate_media") {
      const kind = String(a.kind || "") as "image" | "audio" | "video";
      const prompt = String(a.prompt || "").trim();
      if (!["image", "audio", "video"].includes(kind) || !prompt) return "error: give kind (image, audio or video) and a prompt";
      if (!ctx.sendFile) return "error: sending a file is not available here";
      const { shamGenerateMedia } = await import("@/lib/shamStudio");
      const made = await shamGenerateMedia(kind, prompt.slice(0, 500), 180000);
      if (!made?.b64 || made.type !== kind) return `error: ${String(made?.text || made?.reason || "nothing was made").slice(0, 200)}`;
      const ext = { image: "png", audio: "wav", video: "mp4" }[kind];
      await ctx.sendFile(`sham-${kind}.${ext}`, Buffer.from(made.b64, "base64"), prompt.slice(0, 200));
      return `sent the ${kind} to the user`;
    }
    if (name === "view_image") {
      const q = String(a.question || "") || "صف ما تراه في هذه الصورة بدقة، وانقل أي نص ظاهر فيها.";
      let bytes: Buffer | null = null;
      if (a.url) { try { bytes = await (await host()).pictureBytes(String(a.url)); } catch (e) { return `error: ${String((e as Error)?.message || e).slice(0, 200)}`; } }
      else if (a.path) bytes = (await (await host()).sandbox.readFile({ chatKey: ctx.chatKey, runId: ctx.runId, githubToken: ctx.githubToken }, String(a.path), a.cwd ? String(a.cwd) : undefined))?.bytes || null;
      else return "error: give a url or a path";
      if (!bytes?.length) return "error: that is not a picture I can read (or the file was not found)";
      return clip(await shamUnderstandMedia("image", bytes.toString("base64"), q, 90000, 1));
    }
    if (name === "view_video") {
      const f = await (await host()).sandbox.readFile({ chatKey: ctx.chatKey, runId: ctx.runId, githubToken: ctx.githubToken }, String(a.path || ""), a.cwd ? String(a.cwd) : undefined);
      if (!f?.bytes?.length) return "error: the video file was not found in the VM";
      if (f.bytes.length > 24 * 1024 * 1024) return "error: the video is larger than 24 MB; cut a shorter clip first (sandbox_exec with ffmpeg) and call view_video again";
      const frames = Math.max(2, Math.min(8, Number(a.frames) || 4));
      return clip(await shamUnderstandMedia("video", f.bytes.toString("base64"), String(a.question || "") || "اروِ ما يحدث في هذا الفيديو بالترتيب.", 150000, frames));
    }
    if (name === "schedule_create" || name === "schedule_list" || name === "schedule_delete") {
      if (!ctx.botId) return "error: scheduling is not available here";
      const S = (await host()).schedules;
      if (name === "schedule_list") return await S.list(ctx.chatId, ctx.db);
      if (name === "schedule_delete") return (await S.remove(ctx.chatId, String(a.id || ""), ctx.db)) ? `deleted schedule ${a.id}` : "error: no such schedule";
      return await S.create(ctx.chatId, ctx.botId, { title: a.title, prompt: String(a.prompt || ""), kind: a.kind === "event" ? "event" : "cron", recurrence: a.recurrence, repo: a.repo, events: a.events }, ctx.db);
    }
    const H0 = await host();
    if (name === "computer_publish") {
      if (!ctx.githubToken) return "error: GitHub is not connected in this chat";
      if (!repoOk(a.repo)) return "error: repo must be owner/name";
      const branch = String(a.branch || "").trim();
      if (!branch || !/^[A-Za-z0-9._\/-]{1,200}$/.test(branch)) return "error: give a valid target branch";
      const { boxCollect } = await import("@/lib/computerBox");
      const collected = await boxCollect(ctx.modelId, `${ctx.chatId}:${ctx.modelId}`, { repo: String(a.repo), dir: typeof a.dir === "string" ? a.dir : undefined }, ctx.fetchImpl);
      if (!collected.ok) return `error: ${collected.error}`;
      if (!collected.files.length && !collected.deleted.length) {
        return `nothing to publish: no changed files${collected.skipped.length ? ` (skipped: ${collected.skipped.map((x) => `${x.path} [${x.why}]`).join(", ")})` : ""}`;
      }
      const files = [
        ...collected.files.map((file) => ({ path: file.path, content: file.content as string | null })),
        ...collected.deleted.map((path) => ({ path, content: null as string | null })),
      ];
      const result = await publishComputerChanges(ctx, String(a.repo), branch, String(a.message || "update"), files);
      if (result.error) return `error: ${result.error}`;
      return clip({ published: `${collected.files.length} file(s) changed, ${collected.deleted.length} deleted in ONE commit on ${branch}`, ...result, ...(collected.skipped.length ? { skipped: collected.skipped } : {}) });
    }
    if (name.startsWith("computer_") && (ctx.modelId === "sham" || ctx.modelId === "sham_v2") && !(ctx.modelId === "sham_v2" && (await import("@/lib/computerBox")).boxStudioFor("sham_v2"))) {
      // The Shams' computer runs INSIDE the model's own loop (sham_embedded_tools.py); a call that still reaches the app is not run anywhere else.
      return "error: Sham's computer runs inside the model itself; this call was not executed here. Write the call again and the model will run it.";
    }
    const hubFor = async (m: string) => m === "sham_v2" && Boolean((await import("@/lib/computerBox")).boxStudioFor("sham_v2"));      // Sham Pro's browser and desktop run on the hub when it is configured
    if (name === "browser" && (ctx.modelId === "sham" || ctx.modelId === "sham_v2") && !(await hubFor(ctx.modelId))) {
      return "error: Sham's browser runs inside the model itself; this call was not executed here. Write the call again and the model will run it.";
    }
    if (name === "desktop" && (ctx.modelId === "sham" || ctx.modelId === "sham_v2") && !(await hubFor(ctx.modelId))) {
      return "error: Sham's desktop runs inside the model itself; this call was not executed here. Write the call again and the model will run it.";
    }
    if (name.startsWith("computer_")) {
      return clip(await H0.computer.run({ chatId: ctx.chatId, modelId: ctx.modelId, db: ctx.db }, name, a));
    }
    if (name === "browser") {
      return clip(await H0.browser.run({ chatId: ctx.chatId, modelId: ctx.modelId, db: ctx.db }, a));
    }
    if (name === "desktop") {
      const r = await H0.desktop.run({ chatId: ctx.chatId, modelId: ctx.modelId, db: ctx.db }, a);
      const shot = typeof (r as { screenshot_b64?: unknown })?.screenshot_b64 === "string" ? String((r as { screenshot_b64: string }).screenshot_b64) : "";
      const { screenshot_b64: _discard, ...metadata } = (r || {}) as Record<string, unknown>;
      // A screenshot is only useful to Sham if its own vision reads it; the selected Sham Studio does that, no other model.
      const seen = shot ? await shamUnderstandImage(shot) : "";
      return clip({ ...metadata, ...(seen ? { screen: seen } : {}) });
    }
    if (H0.sandbox.has(name)) {
      const c = ctx.owner || (await H0.limits.ok(ctx.chatId, "sandbox_minutes", 0, ctx.db));
      if (!c) return "error: the weekly sandbox time is used up. Continue without running code.";
      const t0 = Date.now();
      const out = await H0.sandbox.run(name, a, { chatKey: ctx.chatKey, runId: ctx.runId, githubToken: ctx.githubToken, owner: ctx.owner, db: ctx.db });
      if (!ctx.owner) await H0.limits.add(ctx.chatId, "sandbox_minutes", Math.ceil((Date.now() - t0) / 1000), ctx.db);
      return out === null ? `error: ${name} is not available` : out;
    }
    if (name === "outreach") {
      if (shamVariant.getStore() !== "v2") return "error: outreach is Sham Pro's tool";
      const { shamGenerateChat } = await import("@/lib/shamStudio");
      const ask = async (system: string, user: string): Promise<string | null> => (await shamGenerateChat([{ role: "user", content: system + "\n\n" + user }], 700, 80000).catch(() => null))?.text || null;
      return clip(await (await host()).outreach.run(ctx.chatId, a, { ask, db: ctx.db, fetchImpl: ctx.fetchImpl }), 6000);
    }
    if (name === "promo") {
      if (shamVariant.getStore() !== "v2") return "error: promo is Sham Pro's tool";
      const { shamPromo } = await import("@/lib/shamPromoTool");
      return clip(await shamPromo(ctx.owner, a), 6000);
    }
    if (name === "connector_api") return clip(await (await host()).connectors.api(ctx.chatId, a, ctx.db, ctx.fetchImpl), 20000);
    if (name === "mcp_list_tools" || name === "mcp_call") {
      const server = String(a.server || "");
      if (!server) return "error: server is required";
      return clip(await (await host()).connectors.mcp(ctx.chatId, server, name === "mcp_list_tools" ? "tools/list" : "tools/call", name === "mcp_call" ? { name: String(a.tool || ""), arguments: a.arguments && typeof a.arguments === "object" ? a.arguments : {} } : {}, ctx.db, ctx.fetchImpl), 20000);
    }
    if (name.startsWith("github_")) return await githubTool(ctx, name, a);
    return `error: unknown tool ${name}`;
  } catch (e) {
    return `error: ${(e as Error).message || "tool failed"}`;
  }
}

// ---------------------------------------------------------------- the user's tap before a write
export type ShamPending = { id: string; call: CoderToolCall };
let pendingReady = false;
async function table(db: Db): Promise<void> {
  if (db === prismaDb && pendingReady) return;
  await db.exec(`CREATE TABLE IF NOT EXISTS sham_pending (id TEXT PRIMARY KEY, chat_id BIGINT NOT NULL, call TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
  if (db === prismaDb) pendingReady = true;
}

export async function shamSavePending(chatId: number, call: CoderToolCall, db: Db = prismaDb): Promise<string> {
  await table(db);
  const id = Math.random().toString(36).slice(2, 10);
  await db.exec(`INSERT INTO sham_pending (id, chat_id, call) VALUES ($1, $2, $3)`, id, chatId, JSON.stringify(call));
  return id;
}

/** Takes the pending call out (once): only the chat that asked can approve it, and only within an hour. */
export async function shamTakePending(chatId: number, id: string, db: Db = prismaDb): Promise<CoderToolCall | null> {
  await table(db);
  const rows = await db.query<{ call: string }>(`DELETE FROM sham_pending WHERE id = $1 AND chat_id = $2 AND created_at > now() - interval '1 hour' RETURNING call`, id, chatId);
  try { return rows[0] ? (JSON.parse(rows[0].call) as CoderToolCall) : null; } catch { return null; }
}

/** One line telling the user what they are about to allow. */
export function shamConfirmText(call: CoderToolCall, who = "شام"): string {
  const a = parse(call);
  const what = call.function.name === "computer_publish" ? `نشر التعديلات من الحاسوب الدائم إلى الفرع ${a.branch} في ${a.repo}\nرسالة الحفظ: ${String(a.message || "").slice(0, 200)}`
    : call.function.name === "sandbox_push" ? `رفع التعديلات من مساحة العمل المؤقتة إلى الفرع ${a.branch} في ${a.repo}\nرسالة الحفظ: ${String(a.message || "").slice(0, 200)}`
    : call.function.name === "mcp_call" ? `استدعاء الأداة ${a.tool} على الخادم ${a.server}`
    : call.function.name === "outreach" ? `إرسال رسائل بريد من حسابك في Gmail (الخطة ${a.plan_id}) — راجع النص أعلاه ثم وافق أو ألغِ`
    : call.function.name === "connector_api" ? `طلب ${String(a.method || "").toUpperCase()} إلى ${a.service}: ${String(a.path || "").slice(0, 120)}`
    : call.function.name === "github_create_issue" ? `فتح مشكلة في ${a.repo}: ${String(a.title || "").slice(0, 200)}`
    : call.function.name === "github_comment" ? `تعليق على #${a.number} في ${a.repo}:\n${String(a.body || "").slice(0, 300)}`
    : call.function.name === "github_create_branch" ? `إنشاء الفرع ${a.branch} في ${a.repo}`
    : call.function.name === "github_write_files" ? `كتابة ${Array.isArray(a.files) ? a.files.length : 0} ملف في الفرع ${a.branch} في ${a.repo}\nرسالة الحفظ: ${String(a.message || "").slice(0, 200)}`
    : call.function.name === "github_edit_file" ? `تعديل الملف ${a.path} في الفرع ${a.branch} في ${a.repo}`
    : call.function.name === "github_delete_files" ? `حذف ${Array.isArray(a.paths) ? a.paths.length : 0} ملف من الفرع ${a.branch} في ${a.repo}: ${(Array.isArray(a.paths) ? a.paths : []).slice(0, 5).join("، ")}`
    : call.function.name === "github_delete_branch" ? `حذف الفرع ${a.branch} في ${a.repo}`
    : call.function.name === "github_create_release" ? `${a.draft ? "إنشاء مسودة إصدار" : "نشر إصدار"} ${a.tag} في ${a.repo}`
    : call.function.name === "github_delete_release" ? `حذف الإصدار رقم ${a.id} في ${a.repo}`
    : call.function.name === "github_run_workflow" ? `تشغيل سير العمل ${a.workflow} في ${a.repo} على ${a.ref}`
    : call.function.name === "github_create_pr" ? `فتح طلب دمج في ${a.repo}: ${a.head} ← ${a.base}\n${String(a.title || "").slice(0, 200)}`
    : call.function.name === "tldm_confirm" ? `أمر على حاسوب شام برو الداخلي يحتاج موافقتك:\n${String(a.command || a.question || "").slice(0, 400)}`
    : `دمج طلب الدمج رقم ${a.number} في ${a.repo}`;
  return `🔐 ${who} يريد أن ينفّذ:\n${what}\n\nهل أسمح له؟`;
}

// ---------------------------------------------------------------- a long task between legs (the shared background runner: coderRuntime later() + the signed continue route)
export type ShamRun = { chatId: number; botId: string; runId: string; request: string; messages: unknown[]; leg: number; variant: "v1" | "v2"; mode: Record<string, unknown>; card?: { msgId?: number; startedAt?: number; ack?: string; steps?: unknown[]; lines?: string[]; at?: number }; media?: ShamMediaJob; live?: import("@/lib/shamLiveReply").ShamLiveState };
/** A durable Sham media request (owner 2026-11-05: a clip never finished in the bot while the Studio passed the tests). Like a long answer, it is carried across
 *  the signed continuation legs: the webhook only detects the request, the first leg writes the English prompt, and each leg polls the Studio's own clip job and delivers the file. */
export type ShamMediaJob = {
  kind: "image" | "video"; request: string; subject: string; model: "v1" | "v2"; rawTest: boolean;
  prompt?: string; aspect?: "wide" | "tall" | "square"; seconds?: number; phase: "translate" | "generate" | "poll"; job?: string; started?: number; retried?: boolean;
};
let runsReady = false;
async function runsTable(db: Db): Promise<void> {
  if (db === prismaDb && runsReady) return;
  await db.exec(`CREATE TABLE IF NOT EXISTS sham_runs2 (run_id TEXT PRIMARY KEY, chat_id BIGINT NOT NULL, data TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
  if (db === prismaDb) runsReady = true;
}
export async function shamSaveRun(run: ShamRun, db: Db = prismaDb): Promise<void> {
  await runsTable(db);
  await db.exec(`INSERT INTO sham_runs2 (run_id, chat_id, data, updated_at) VALUES ($1, $2, $3, now()) ON CONFLICT (run_id) DO UPDATE SET data = EXCLUDED.data, updated_at = now()`, run.runId, run.chatId, JSON.stringify(run));
}
/** Takes one task's saved state out (once). Another task of the same chat is untouched. A state older than 2 hours is dropped. */
export async function shamTakeRun(chatId: number, runId: string, db: Db = prismaDb): Promise<ShamRun | null> {
  await runsTable(db);
  const rows = await db.query<{ data: string }>(`DELETE FROM sham_runs2 WHERE run_id = $1 AND chat_id = $2 AND updated_at > now() - interval '2 hours' RETURNING data`, runId, chatId);
  try { return rows[0] ? (JSON.parse(rows[0].data) as ShamRun) : null; } catch { return null; }
}

// ---------------------------------------------------------------- a leg that dies with its server (deploy, crash, time limit)
/* Taking a leg's state deletes it, so a server replaced mid-leg lost the whole task. A copy is kept while the leg runs and removed when it ends; a copy that is
 * still there while its task has stopped beating is a lost leg, and is run again from its beginning. */
let ckReady = false;
async function checkpointTable(db: Db): Promise<void> {
  if (db === prismaDb && ckReady) return;
  await db.exec(`CREATE TABLE IF NOT EXISTS sham_checkpoints (run_id TEXT PRIMARY KEY, chat_id BIGINT NOT NULL, leg INT NOT NULL, resumes INT NOT NULL DEFAULT 0, data TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
  if (db === prismaDb) ckReady = true;
}
export async function shamCheckpoint(run: ShamRun, db: Db = prismaDb): Promise<void> {
  await checkpointTable(db);
  await db.exec(`INSERT INTO sham_checkpoints (run_id, chat_id, leg, data, updated_at) VALUES ($1, $2, $3, $4, now()) ON CONFLICT (run_id) DO UPDATE SET leg = EXCLUDED.leg, data = EXCLUDED.data, updated_at = now()`, run.runId, run.chatId, run.leg, JSON.stringify(run));
}
/** Only the leg that wrote the copy removes it: the next leg may already have written its own. */
export async function shamClearCheckpoint(runId: string, leg: number, db: Db = prismaDb): Promise<void> {
  await db.exec(`DELETE FROM sham_checkpoints WHERE run_id = $1 AND leg = $2`, runId, leg);
}
/** Claims (atomically, once) the legs whose task is still «running» but silent for 90 s: a live leg beats every 15 s. `chatId` limits it to one chat. */
export async function shamClaimLostRuns(chatId?: number, db: Db = prismaDb): Promise<{ run: ShamRun; resumes: number }[]> {
  await checkpointTable(db);
  await db.exec(`DELETE FROM sham_checkpoints WHERE updated_at < now() - interval '6 hours'`);
  const rows = await db.query<{ data: string; resumes: number }>(
    `UPDATE sham_checkpoints c SET resumes = c.resumes + 1, updated_at = now() FROM coder_tasks t
     WHERE t.run_id = c.run_id AND t.status = 'running' AND t.updated_at < now() - interval '90 seconds' AND c.updated_at < now() - interval '90 seconds'
       AND ($1::bigint IS NULL OR c.chat_id = $1) RETURNING c.data, c.resumes`,
    chatId ?? null,
  );
  return rows.flatMap((r) => { try { return [{ run: JSON.parse(r.data) as ShamRun, resumes: Number(r.resumes) }]; } catch { return []; } });
}

// ---------------------------------------------------------------- Telegram resends a webhook that is slow to answer: the same update must not start a second task
let seenReady = false;
/** true = first time this update is seen (go on); false = a Telegram retry of an update already taken (skip it). */
export async function shamClaimUpdate(chatId: number, updateId: number | undefined, db: Db = prismaDb): Promise<boolean> {
  if (!updateId) return true;
  try {
    if (!(db === prismaDb && seenReady)) {
      await db.exec(`CREATE TABLE IF NOT EXISTS sham_seen (chat_id BIGINT NOT NULL, update_id BIGINT NOT NULL, at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (chat_id, update_id))`);
      if (db === prismaDb) seenReady = true;
    }
    await db.exec(`DELETE FROM sham_seen WHERE at < now() - interval '1 day'`);
    const rows = await db.query<{ update_id: string }>(`INSERT INTO sham_seen (chat_id, update_id) VALUES ($1, $2) ON CONFLICT DO NOTHING RETURNING update_id`, chatId, updateId);
    return rows.length > 0;
  } catch { return true; }
}

// ---------------------------------------------------------------- Explicit media route selector. Nova is not a Sham media route.
export type ShamMediaRoute = "sham_v1" | "sham_v2_internal";
export type ShamMediaOrder = "reserve_first" | "own_first";
let settingsReady = false;
async function settingsTable(db: Db): Promise<void> {
  if (db === prismaDb && settingsReady) return;
  await db.exec(`CREATE TABLE IF NOT EXISTS sham_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())`);
  if (db === prismaDb) settingsReady = true;
}
/** Media routes: Sham v1 and Sham v2 internal tokens only. Stored legacy values (ready donor weights, HF, Nova) map to the internal route. */
export async function shamMediaRoute(db: Db = prismaDb): Promise<ShamMediaRoute> {
  try {
    await settingsTable(db);
    const current = await db.query<{ value: string }>(`SELECT value FROM sham_settings WHERE key = 'media_route_v4'`);
    const route = current[0]?.value;
    if (route === "sham_v1" || route === "sham_v2_internal") return route;
    if (route === "sham_v2_ready" || route === "sham_v2" || route === "nova_media" || route === "sham_v2_hf") return "sham_v2_internal";
    const previous = await db.query<{ value: string }>(`SELECT value FROM sham_settings WHERE key = 'media_route_v3'`);
    if (previous[0]?.value === "sham_v1") return "sham_v1";
    if (previous[0]?.value === "sham_v2" || previous[0]?.value === "nova_media" || previous[0]?.value === "sham_v2_hf") return "sham_v2_internal";
    const legacy = await db.query<{ value: string }>(`SELECT value FROM sham_settings WHERE key = 'media_order_v2'`);
    return "sham_v2_internal";
  } catch { return "sham_v2_internal"; }
}
export async function setShamMediaRoute(route: ShamMediaRoute, db: Db = prismaDb): Promise<void> {
  await settingsTable(db);
  await db.exec(`INSERT INTO sham_settings (key, value, updated_at) VALUES ('media_route_v4', $1, now()) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()`, route);
}
export type ShamMediaEnabled = Record<ShamMediaRoute, boolean>;
const MEDIA_ROUTES: ShamMediaRoute[] = ["sham_v1", "sham_v2_internal"];
export async function shamMediaRouteEnabled(route: ShamMediaRoute, db: Db = prismaDb): Promise<boolean> {
  try {
    await settingsTable(db);
    const rows = await db.query<{ value: string }>(`SELECT value FROM sham_settings WHERE key = $1`, `media_enabled_${route}`);
    if (rows.length) return rows[0].value === "enabled";
  } catch { /* use the safe default below */ }
  return route === "sham_v2_internal" || route === "sham_v1";
}
export async function shamMediaRouteEnabledMap(db: Db = prismaDb): Promise<ShamMediaEnabled> {
  const values = await Promise.all(MEDIA_ROUTES.map(async (route) => [route, await shamMediaRouteEnabled(route, db)] as const));
  return Object.fromEntries(values) as ShamMediaEnabled;
}
export async function setShamMediaRouteEnabled(route: ShamMediaRoute, enabled: boolean, db: Db = prismaDb): Promise<void> {
  await settingsTable(db);
  await db.exec(`INSERT INTO sham_settings (key, value, updated_at) VALUES ($1, $2, now()) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()`, `media_enabled_${route}`, enabled ? "enabled" : "disabled");
}
/** Compatibility for older Mini App clients; the old external choice now means Sham's own explicit HF route, never Nova's backend. */
export async function shamMediaOrder(db: Db = prismaDb): Promise<ShamMediaOrder> {
  return "own_first";
}
export async function setShamMediaOrder(order: ShamMediaOrder, db: Db = prismaDb): Promise<void> {
  await setShamMediaRoute("sham_v2_internal", db);
}
