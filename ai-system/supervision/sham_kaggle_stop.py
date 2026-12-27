"""
Stop a running Sham notebook session on Kaggle (owner, 2026-12-27: a session started with old code must be stopped so the restarter pushes the new code).

Kaggle's public API names the call (kernels.KernelsApiService/CancelKernelSession, /api/v1/kernels/cancel-session/{id}) but no call returns the
session id, so this reads the raw JSON of the kernel's own answers and takes the id from there. It prints only field names and numbers.

  python sham_kaggle_stop.py OWNER/SLUG [--probe]
--probe: read and print, cancel nothing.
"""
from __future__ import annotations

import json
import sys
import time

CANDIDATE_KEYS = ("kernelSessionId", "scriptVersionId", "currentKernelSessionId", "currentScriptVersionId", "sessionId",
                  "kernelVersionId", "currentVersionId", "versionId")


def numeric_fields(obj, prefix="", out=None):
    out = {} if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            numeric_fields(v, f"{prefix}{k}.", out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:5]):
            numeric_fields(v, f"{prefix}{i}.", out)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out[prefix.rstrip(".")] = obj
    elif isinstance(obj, str) and obj.isdigit() and len(obj) >= 6:
        out[prefix.rstrip(".")] = int(obj)
    return out


def pick_session_id(raw: dict[str, object]) -> int | None:
    flat = {}
    for name, body in raw.items():
        for k, v in numeric_fields(body).items():
            flat[f"{name}:{k}"] = v
    for key in CANDIDATE_KEYS:
        for k, v in flat.items():
            if k.rsplit(":", 1)[-1].rsplit(".", 1)[-1] == key and isinstance(v, int) and v > 0:
                return v
    return None


def main(argv: list[str]) -> int:
    ref = argv[1]
    probe = "--probe" in argv
    owner, slug = ref.split("/", 1)
    import requests
    from kaggle.api.kaggle_api_extended import KaggleApi
    from kagglesdk.kernels.types.kernels_api_service import (ApiCancelKernelSessionRequest, ApiGetKernelRequest,
                                                             ApiGetKernelSessionStatusRequest, ApiListKernelsRequest)
    raw: dict[str, object] = {}
    real_send = requests.Session.send

    def send(self, req, **kw):
        resp = real_send(self, req, **kw)
        try:
            name = req.url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
            raw[name] = resp.json()
        except Exception:
            pass
        return resp

    requests.Session.send = send
    api = KaggleApi()
    api.authenticate()
    with api.build_kaggle_client() as kaggle:
        k = kaggle.kernels.kernels_api_client
        r = ApiGetKernelSessionStatusRequest(); r.user_name = owner; r.kernel_slug = slug
        st = k.get_kernel_session_status(r)
        status = getattr(st.status, "name", str(st.status))
        print("status:", status)
        g = ApiGetKernelRequest(); g.user_name = owner; g.kernel_slug = slug
        try:
            k.get_kernel(g)
        except Exception as exc:
            print("get_kernel failed:", type(exc).__name__)
        lr = ApiListKernelsRequest(); lr.user = owner; lr.search = slug; lr.page_size = 20
        try:
            k.list_kernels(lr)
        except Exception as exc:
            print("list_kernels failed:", type(exc).__name__)
        for name, body in raw.items():
            if name.lower().startswith("get") or "kernel" in name.lower() or "list" in name.lower():
                print(name, json.dumps(numeric_fields(body), sort_keys=True)[:1500])
        sid = pick_session_id(raw)
        print("session id:", sid)
        if probe:
            return 0
        if "RUNNING" not in status and "QUEUED" not in status:
            print("not running: nothing to stop")
            return 0
        if not sid:
            print("no session id found: cannot stop from the API")
            return 2
        c = ApiCancelKernelSessionRequest(); c.kernel_session_id = int(sid)
        out = k.cancel_kernel_session(c)
        print("cancel answered:", getattr(out, "error_message", "") or "ok")
        for _ in range(12):
            time.sleep(10)
            st = k.get_kernel_session_status(r)
            status = getattr(st.status, "name", str(st.status))
            print("status now:", status)
            if "RUNNING" not in status and "QUEUED" not in status:
                return 0
        return 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        assert pick_session_id({"GetKernel": {"metadata": {"id": 5, "currentKernelSessionId": "123456789"}}}) == 123456789
        assert pick_session_id({"x": {"id": 5}}) is None
        print("self-test ok")
        sys.exit(0)
    sys.exit(main(sys.argv))
