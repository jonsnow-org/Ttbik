"""Tiny reverse proxy for a Space: one public port (7860), several model servers behind it.
  /media/...  -> 127.0.0.1:7872 (Nova media: image, Arabic speech, video)
  /computer/... -> 127.0.0.1:7880 (computer hub, when present)
  everything else -> 127.0.0.1:7861 (the chat model)
The prefix is stripped, so each server keeps its own Gradio API paths. Bearer tokens are checked by the servers themselves."""
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse, JSONResponse
import uvicorn

ROUTES = {"media": 7872, "computer": 7880}
import os as _os
DEFAULT = int(_os.environ.get("MUX_DEFAULT_PORT", "7861"))        # the runner-hosted computer hub sits behind this proxy on 7880
app = FastAPI()
client = httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=10.0))
HOP = {"host", "content-length", "connection", "keep-alive", "transfer-encoding", "upgrade", "accept-encoding"}


@app.get("/__mux")
async def mux_state():
    import socket
    out = {}
    for name, port in {**ROUTES, "default": DEFAULT, "side": 7899}.items():
        c = socket.socket(); c.settimeout(1)
        try:
            c.connect(("127.0.0.1", port)); out[name] = "open"
            try:                                                                  # which server is it: the title of its start page (no secret)
                import re, urllib.request
                try:
                    body = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3).read(4000).decode("utf-8", "ignore")
                except Exception as e:                                           # 401 pages carry no title: show the status
                    body = str(getattr(e, "code", type(e).__name__))
                m = re.search(r"<title>([^<]{0,60})", body)
                out[name] += ":" + (m.group(1) if m else body[:30])
            except Exception:
                pass
        except OSError:
            out[name] = "closed"
        finally:
            c.close()
    import hashlib, os
    out["tok"] = {k: hashlib.sha256(os.environ.get(k, "").encode()).hexdigest()[:8] for k in ("HOST_TOKEN", "HOST_TOKEN_MEDIA", "HOST_TOKEN_COMPUTER")}   # 8 hex of a hash: lets the keeper confirm the secrets match without exposing them
    for lf in ("/tmp/models-host/media.err", "/tmp/models-host/media.log"):                                                  # tail of the media server log (no secrets are printed by it)
        try:
            out["media_log"] = lf + ": " + open(lf, "rb").read()[-1200:].decode("utf-8", "ignore"); break
        except Exception as e:  # noqa: BLE001
            out["media_log"] = type(e).__name__
    try:
        import subprocess
        out["ps"] = [l[:140] for l in subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines() if "python" in l or "llama" in l][:14]
        out["ls"] = sorted(os.listdir("/tmp/models-host"))[:20] if os.path.isdir("/tmp/models-host") else "no-dir"
    except Exception as e:  # noqa: BLE001
        out["ps"] = type(e).__name__
    out["media_env_hash"] = None
    try:
        import subprocess
        pid = subprocess.run(["pgrep", "-f", "modelscope-media/app.py"], capture_output=True, text=True).stdout.split()
        if pid:
            raw = open(f"/proc/{pid[0]}/environ", "rb").read().split(b"\0")
            kv = dict(x.split(b"=", 1) for x in raw if b"=" in x)
            out["media_env_hash"] = hashlib.sha256(kv.get(b"NOVA_MEDIA_API_TOKEN", b"")).hexdigest()[:8]
    except Exception as e:  # noqa: BLE001
        out["media_env_hash"] = type(e).__name__
    return out


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD"])
async def proxy(path: str, request: Request):
    first, _, rest = path.partition("/")
    port, tail = (ROUTES[first], rest) if first in ROUTES else (DEFAULT, path)
    if first not in ROUTES and _os.environ.get("MUX_GUARD_DEFAULT_TOKEN"):      # runner mode: the whole server is the computer hub, so every path needs the bearer
        import hmac
        sch, _, sup = request.headers.get("authorization", "").partition(" ")
        if sch.lower() != "bearer" or not hmac.compare_digest(sup.strip(), _os.environ["MUX_GUARD_DEFAULT_TOKEN"]):
            return JSONResponse({"detail": {"error": "Not authenticated"}}, status_code=401)
    if first == "computer":      # the computer hub has no auth of its own and can run a shell: only the derived bearer opens it
        import hmac, os
        exp = os.environ.get("HOST_TOKEN_COMPUTER", "").strip()
        sch, _, sup = request.headers.get("authorization", "").partition(" ")
        if not exp or sch.lower() != "bearer" or not hmac.compare_digest(sup.strip(), exp):
            return JSONResponse({"detail": {"error": "Not authenticated"}}, status_code=401)
    url = f"http://127.0.0.1:{port}/{tail}"
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP}
    body = await request.body()
    try:
        req = client.build_request(request.method, url, params=request.query_params, headers=headers, content=body)
        resp = await client.send(req, stream=True)
    except Exception:
        return JSONResponse({"error": "upstream not ready"}, status_code=503)
    out = {k: v for k, v in resp.headers.items() if k.lower() not in HOP}
    return StreamingResponse(resp.aiter_raw(), status_code=resp.status_code, headers=out, background=None)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=7860, log_level="warning")
