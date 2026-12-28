"""Delete the listed Studios (owner's order 2026-12-28, after the review showed their content is in this repository's history). Studios only: no model, no dataset."""
import json, os, sys, urllib.request, urllib.error
T, OWNER, MS = os.environ["T"], "novaai2026", "https://www.modelscope.cn"
def call(method, path):
    req = urllib.request.Request(MS + path, method=method, headers={"Authorization": f"Bearer {T}", "Cookie": f"m_session_id={T}", "User-Agent": "studio-cleanup"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, r.read(400).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(400).decode("utf-8", "replace")
    except Exception as e:
        return 0, type(e).__name__
done = failed = 0
for name in sys.argv[1].split():
    for path in (f"/api/v1/studio/{OWNER}/{name}", f"/api/v1/studios/{OWNER}/{name}", f"/openapi/v1/studios/{OWNER}/{name}"):
        code, body = call("DELETE", path)
        ok = code == 200 and ('"Success":true' in body.replace(" ", "") or '"success":true' in body.replace(" ", ""))
        print(name, path.split(OWNER)[0], code, ok, body.replace(T, "***")[:160])
        if ok:
            break
    done += ok; failed += not ok
    if failed and not done:
        break          # the first Studio could not be deleted: stop, nothing else to learn
print("DELETED", done, "FAILED", failed)
