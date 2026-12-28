#!/usr/bin/env python3
"""What the Lightning Studio can do and how it is doing, written to studio.json on the model-endpoints branch (owner 2026-12-16: our sites and projects
should run on Lightning too; nobody can run commands in the Studio from outside, so the Studio reports itself). No secret is read into the report:
log lines are cut and any long hex/base64 run is masked."""
import base64, json, os, re, shutil, subprocess, time, urllib.request

B = os.path.expanduser("~/models")
REPO = os.environ.get("GITHUB_REPOSITORY", "jonsnow-org/ttbik")


def run(cmd: str, t: int = 20) -> str:
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t).stdout.strip()[-1500:]
    except Exception as e:  # noqa: BLE001
        return f"error: {type(e).__name__}"


def clean(s: str) -> str:
    return re.sub(r"[A-Za-z0-9_\-+/=]{32,}", "<masked>", s)


def tail(path: str, n: int = 25) -> list:
    try:
        return [clean(l[:200]) for l in open(path, errors="ignore").read().splitlines()[-n:]]
    except Exception:  # noqa: BLE001
        return []


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        return 0
    du = shutil.disk_usage(os.path.expanduser("~"))
    rep = {
        "t": int(time.time()), "uptime_s": int(float(open("/proc/uptime").read().split()[0])),
        "cpus": os.cpu_count(), "mem": run("free -m | sed -n 2p"), "disk_home_gb": [round(du.total / 1e9, 1), round(du.free / 1e9, 1)],
        "disk": run("df -h / /teamspace 2>/dev/null | tail -n +2"),
        "docker": run("docker info --format '{{.ServerVersion}} {{.Driver}}' 2>&1 | head -2"),
        "sudo": run("sudo -n true 2>&1 && echo yes || echo no"),
        "node": run("node -v 2>&1; npm -v 2>&1"), "python": run("python3 -V 2>&1"),
        "os": run(". /etc/os-release; echo $PRETTY_NAME"), "arch": run("uname -m"),
        "models": os.environ.get("HOST_MODELS", ""), "procs": run("ps -eo rss,etimes,args --sort=-rss | head -8 | cut -c1-140"),
        # 2026-12-16 speed round: who uses the CPU (the model's self-test saw load 13 on 4 cpus) and what the CPU can do (llama.cpp speed depends on AVX2 / AVX-512 / AMX)
        "load": run("cat /proc/loadavg"),
        "cpu_top": run("top -b -n 2 -d 3 -w 160 | awk '/^top -/{n++} n==2' | sed -n '7,22p' | cut -c1-150"),
        "threads": run("ps -eo nlwp,pcpu,ni,args --sort=-pcpu | head -10 | cut -c1-140"),
        "cpu_model": run("lscpu | grep -E 'Model name|Thread|Core|Socket|MHz' | head -6"),
        "cpu_flags": run("grep -m1 -o -w -E 'avx2|avx512f|avx512_vnni|avx512_bf16|amx_tile|amx_int8|f16c|fma' /proc/cpuinfo | sort -u | tr '\\n' ' '"),
        "cgroup_cpu": run("cat /sys/fs/cgroup/cpu.max 2>/dev/null; cat /sys/fs/cgroup/cpu.stat 2>/dev/null | head -6"),
        "on_start": tail(f"{B}/log/on_start.log", 10), "ensure": tail(f"{B}/log/ensure.log", 25),
        # the backup site (hosting/lightning-site): its own log and the end of the last build, masked like the rest
        "site": tail(f"{B}/log/site.log", 15), "site_build": tail(f"{B}/log/site-build.log", 12), "site_server": tail(f"{B}/log/site-server.log", 8),
        "media": tail(f"{B}/log/media.log", 10), "media_build": tail(f"{B}/log/media-build.log", 6),
        # what runs for the backups and what their scripts printed (a stuck script holds its lock and the records stop: live 2026-12-18 05:06)
        "site_run": tail(f"{B}/log/site-run.log", 8), "media_run": tail(f"{B}/log/media-run.log", 8),
        "site_procs": run("ps -eo pid,etimes,stat,args | grep -E 'lightning-site|cloudflared|server.js|docker (build|run)' | grep -v grep | cut -c1-170"),
        "site_step": run("for f in ~/models/site/step ~/models/media/step; do [ -f $f ] && echo \"$f: $(cat $f) ($(stat -c %y $f | cut -c12-19))\"; done"),
        # why the backup site's server stops (2026-12-19: MODULE_NOT_FOUND in a loop; the last 8 lines do not name the module)
        "site_err": run(f"grep -E 'Cannot find module|Error:' {B}/log/site-server.log 2>/dev/null | sort | uniq -c | tail -4 | cut -c1-200"),
        "site_slots": run("for s in a b; do d=~/models/site/slot-$s; echo \"slot-$s: $(ls $d/node_modules 2>/dev/null | wc -l) modules, standalone $(ls $d/.next/standalone/node_modules 2>/dev/null | wc -l), $(stat -c %y $d 2>/dev/null | cut -c1-16)\"; done; readlink ~/models/site/app"),
        # what the model host's own app printed about tool turns (is the forced-call retry loaded and what it did): masked like the other logs
        # who holds the model ports (2026-12-27: an orphan kept 7860 for two hours and nothing public said which process)
        "ports": run("(ss -ltnp 2>/dev/null || netstat -ltnp 2>/dev/null) | grep -E ':786[0-9] ' | cut -c1-200; ps -eo pid,ppid,pgid,user,etimes,stat,args | grep -E 'modelscope-sham/ap|gh-runner/host' | grep -v grep | cut -c1-200"),
        "host_log": run(f"grep -h -E '^\\[host:shampro\\] (an earlier|port |could not|publish failed|app exited)' {B}/log/shampro.log 2>/dev/null | tail -8 | cut -c1-200"),
        # the app's own crash stack (PYTHONFAULTHANDLER): file, line and function names only
        "crash": run(f"grep -h -A30 'Fatal Python error' {B}/work/shampro/server.log 2>/dev/null | grep -E '^Fatal|File \"' | grep -v '://' | tail -24 | sed -E 's#/teamspace/studios/this_studio/models/##' | cut -c1-200"),
        # which thread died: faulthandler prints every thread and the tail above is only the main one (2026-12-28: five segfaults seen, the faulting thread unknown)
        "crash_thread": run(f"f={B}/work/shampro/server.log; echo \"fatal errors in log: $(grep -c '^Fatal Python error' $f 2>/dev/null)\"; grep -E '^Fatal|^Current thread|^Thread 0x|^  File \"|^Extension modules' $f 2>/dev/null | awk '/^Fatal/{{buf=$0\"\\n\";cur=0;next}} /^Current thread/{{cur=1;buf=buf $0\"\\n\";next}} /^Thread 0x/{{cur=0;next}} cur{{buf=buf $0\"\\n\"}} END{{printf \"%s\", buf}}' | grep -v '://' | head -30 | sed -E 's#/teamspace/studios/this_studio/models/##' | cut -c1-200"),
        # load 10-15 with ~1.2 cores used (2026-12-27 15:58Z) means threads waiting, not computing: stall figures, the app's memory split and its thread states
        "stall": run("for f in cpu io memory; do echo \"$f $(grep some /proc/pressure/$f 2>/dev/null)\"; done; p=$(pgrep -f modelscope-sham/app.py | head -1); [ -n \"$p\" ] && { grep -E '^(VmRSS|RssAnon|RssFile|VmSwap|Threads)' /proc/$p/status; awk '{print \"major_faults\", $12}' /proc/$p/stat; ps -L -p $p -o stat= | sort | uniq -c; }"),
        # 2026-12-27: load 11 with one app using ~1.4 of 4 cores and 3.6 s per token. The CPU line's last figure (st) is time the hypervisor took away
        "cpu_line": run("top -bn2 -d3 | grep -E '^%?Cpu' | tail -1; nproc; taskset -pc $(pgrep -f modelscope-sham/app.py | head -1) 2>/dev/null"),
        # why a host stopped (19:49Z it vanished with no record): its own last lines, without the per-minute phase lines
        "host_tail": run(f"grep -h '^\\[host:shampro\\]' {B}/log/shampro.log 2>/dev/null | grep -v ' phase=' | grep -v '://' | tail -14 | cut -c1-200"),
        # who killed a process (the host vanished at 19:49Z with no line of its own): the kernel's and the user-space memory killer's words
        "kills": run("(sudo -n journalctl --since '-12h' --no-pager 2>/dev/null || journalctl --since '-12h' --no-pager 2>/dev/null) | grep -iE 'out of memory|killed process|oom-kill|oomd.*kill' | grep -v DumpCgroup | tail -8 | cut -c1-200"),
        "agent_log": run(f"grep -h -E 'agent_step|forced retry' {B}/log/shampro.log 2>/dev/null | tail -6; grep -h -A14 Traceback {B}/log/shampro.log 2>/dev/null | grep -E 'Error|Exception|line [0-9]+' | grep -v '://' | tail -12 | cut -c1-220"),
        "site_files": run("ls -la --time-style=+%H:%M ~/models/site ~/models/media 2>&1 | grep -v -E 'site.json|engine.env' | cut -c1-120"),
    }
    body = json.dumps(rep, ensure_ascii=False, indent=1).encode()
    api = f"https://api.github.com/repos/{REPO}/contents/studio.json"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "sham-ai-studio"}
    sha = ""
    try:
        sha = json.loads(urllib.request.urlopen(urllib.request.Request(api + "?ref=model-endpoints", headers=h), timeout=20).read()).get("sha", "")
    except Exception:  # noqa: BLE001
        pass
    data = {"message": "studio report", "branch": "model-endpoints", "content": base64.b64encode(body).decode()}
    if sha:
        data["sha"] = sha
    try:
        urllib.request.urlopen(urllib.request.Request(api, data=json.dumps(data).encode(), method="PUT", headers={**h, "Content-Type": "application/json"}), timeout=30)
    except Exception:  # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
