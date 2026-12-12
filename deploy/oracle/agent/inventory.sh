#!/usr/bin/env bash
# Size-and-name inventory of what lives on this server's disk, for the 100 GB rebuild plan (owner, 2026-12-12).
# Prints NO file contents, NO secrets: only paths, byte sizes, names of units/jobs/volumes (masked). Output: one JSON object.
set -u
export LC_ALL=C
python3 - <<'PY'
import json,os,re,subprocess
def sh(c,t=90):
    try: return subprocess.run(c,shell=True,capture_output=True,text=True,timeout=t).stdout.strip()
    except Exception: return ""
def mask(s):
    s=re.sub(r'bot[0-9]+:[A-Za-z0-9_-]+','bot***',s)
    s=re.sub(r'(TOKEN|SECRET|KEY|PASSWORD|PASS)=\S+',r'\1=***',s)
    return re.sub(r'postgres(ql)?://\S+','postgres://***',s)
def du(p):
    o=sh(f"du -sb {p} 2>/dev/null | cut -f1")
    return int(o) if o.isdigit() else None
def top(p,n=12):
    rows=[]
    for l in sh(f"du -b --max-depth=1 {p} 2>/dev/null | sort -rn | head -{n+1}").splitlines():
        b,_,path=l.partition("\t")
        if b.isdigit() and path.rstrip("/")!=p.rstrip("/"): rows.append([path,int(b)])
    return rows
paths=["/opt/ttbik","/var/lib/ttbik","/var/lib/zenobia","/var/backups/ttbik","/var/lib/docker","/home","/root","/var/log","/swapfile","/tmp"]
home_dirs=[d for d in sh("ls -1 /home 2>/dev/null").splitlines() if d]
out={
 "paths": {p: du(p) for p in paths},
 "top_opt": top("/opt/ttbik"), "top_state": top("/var/lib/ttbik"), "top_backups": top("/var/backups/ttbik"),
 "top_home": [r for h in home_dirs for r in top(f"/home/{h}",6)],
 "docker_volumes": [l for l in sh("docker system df -v --format '{{range .Volumes}}{{.Name}}|{{.Size}}{{println}}{{end}}' 2>/dev/null").splitlines() if l],
 "docker_images": sh("docker images --format '{{.Repository}}:{{.Tag}}|{{.Size}}' | head -25").splitlines(),
 "containers_all": sh("docker ps -a --format '{{.Names}}|{{.Image}}|{{.Status}}'").splitlines(),
 "systemd_units": [l.split()[0] for l in sh("systemctl list-unit-files --type=service --state=enabled --no-legend 2>/dev/null").splitlines() if re.search(r'ttbik|sham|oracle|athar|model|caddy|docker|runner',l)],
 "timers": [l.split()[-1] for l in sh("systemctl list-timers --no-legend 2>/dev/null").splitlines() if re.search(r'ttbik|sham|oracle|athar|backup',l)],
 "cron_users": sh("ls -1 /var/spool/cron/crontabs 2>/dev/null").splitlines(),
 "cron_lines": [mask(l)[:160] for u in sh("ls -1 /var/spool/cron/crontabs 2>/dev/null").splitlines() for l in sh(f"cat /var/spool/cron/crontabs/{u} 2>/dev/null").splitlines() if l.strip() and not l.startswith("#")][:20],
 "lsblk": sh("lsblk -b -o NAME,SIZE,TYPE,MOUNTPOINT 2>/dev/null").splitlines(),
 "swap": sh("swapon --show --noheadings --bytes 2>/dev/null").splitlines(),
 "public_ip": sh("curl -s -m 8 https://api.ipify.org 2>/dev/null"),
 "arch": sh("uname -m"), "os": sh("grep PRETTY_NAME /etc/os-release | cut -d'\"' -f2"),
 "model_processes": [mask(l)[:200] for l in sh("ps -eo user,rss,args --sort=-rss | head -6 | tail -5").splitlines()],
 "ports": sh("ss -tlnH 2>/dev/null | awk '{print $4}' | sed 's/.*://' | sort -un | tr '\\n' ' '"),
 "docker_dir_cap_note": sh("docker info --format '{{.DockerRootDir}}'"),
}
print(json.dumps(out))
PY
