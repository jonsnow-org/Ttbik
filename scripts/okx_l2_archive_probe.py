#!/usr/bin/env python3
"""Probe official OKX historical L2 archive availability and a bounded sample format.

Read-only research utility. It never uses credentials, account data or trading endpoints.
"""
from __future__ import annotations

import io
import json
import os
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import PurePosixPath

BASE = "https://www.okx.com/api/v5/public/market-data-history"
FAMILIES = ("BTC-USDT", "ETH-USDT", "SOL-USDT")
PROBE_DAY = date(2026, 12, 20)  # T+3 archive should be available by 2026-12-25.
MAX_SAMPLE_MB = 25.0
USER_AGENT = "Ttbik-OKX-Research/1.0"


def _get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _list_day(day: date, module: str) -> dict:
    start = datetime.combine(day, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=1) - timedelta(milliseconds=1)
    params = {
        "module": str(module),
        "instType": "SWAP",
        "instFamilyList": ",".join(FAMILIES),
        "dateAggrType": "daily",
        "begin": str(int(start.timestamp() * 1000)),
        "end": str(int(end.timestamp() * 1000)),
    }
    return _get_json(BASE + "?" + urllib.parse.urlencode(params))


def _first_l2_entry(raw: bytes, filename: str) -> dict:
    def inspect_lines(lines):
        for line in lines:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(item, dict) and ("asks" in item or "bids" in item):
                asks, bids = item.get("asks") or [], item.get("bids") or []
                return {
                    "format": "ndjson",
                    "top_level_keys": sorted(item.keys()),
                    "action": item.get("action"),
                    "timestamp_type": type(item.get("ts")).__name__,
                    "ask_levels": len(asks),
                    "bid_levels": len(bids),
                    "ask_level_fields": len(asks[0]) if asks and isinstance(asks[0], list) else None,
                    "bid_level_fields": len(bids[0]) if bids and isinstance(bids[0], list) else None,
                }
        return None

    name = filename.lower()
    if name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
            for member in archive:
                if not member.isfile():
                    continue
                extracted = archive.extractfile(member)
                if extracted is None:
                    continue
                with extracted:
                    result = inspect_lines(extracted)
                if result:
                    result["member_name"] = PurePosixPath(member.name).name
                    return result
    elif name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for member in archive.namelist():
                if member.endswith("/"):
                    continue
                with archive.open(member) as extracted:
                    result = inspect_lines(extracted)
                if result:
                    result["member_name"] = PurePosixPath(member).name
                    return result
    raise ValueError("No NDJSON orderbook snapshot could be decoded from the sample archive")


def _probe_sample(file_row: dict) -> dict:
    filename = str(file_row.get("filename") or "")
    size_mb = float(file_row.get("sizeMB") or 0)
    url = str(file_row.get("url") or "")
    result = {"filename": filename, "size_mb": size_mb}
    if not url.startswith("https://") or size_mb <= 0:
        result["sample_status"] = "invalid_archive_metadata"
        return result
    if size_mb > MAX_SAMPLE_MB:
        result["sample_status"] = "not_downloaded_sample_too_large"
        result["sample_limit_mb"] = MAX_SAMPLE_MB
        return result
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            raw = response.read(int(MAX_SAMPLE_MB * 1024 * 1024) + 1)
        if len(raw) > int(MAX_SAMPLE_MB * 1024 * 1024):
            result["sample_status"] = "not_downloaded_response_exceeded_limit"
            return result
        result["sample_status"] = "decoded"
        result["sample_schema"] = _first_l2_entry(raw, filename)
    except Exception as exc:
        result["sample_status"] = "sample_download_or_parse_failed"
        result["sample_error"] = str(exc)[:240]
    return result


def main() -> None:
    report = {
        "research_only": True,
        "endpoint": "GET /api/v5/public/market-data-history",
        "modules_tested": {"4": "400-level", "6": "50-level (deprecated; probe only)"},
        "date_utc": PROBE_DAY.isoformat(),
        "families": list(FAMILIES),
        "credentialed": False,
        "orders_submitted": 0,
    }
    try:
        report["modules"] = {}
        for module in ("4", "6"):
            body = _list_day(PROBE_DAY, module)
            module_report = {
                "okx_code": str(body.get("code") or ""),
                "okx_message": str(body.get("msg") or "")[:300],
            }
            if module_report["okx_code"] != "0":
                module_report["status"] = "api_error"
                report["modules"][module] = module_report
                continue
            entries = []
            for group in body.get("data") or []:
                for detail in group.get("details") or []:
                    family = str(detail.get("instFamily") or "")
                    for item in detail.get("groupDetails") or []:
                        entries.append({
                            "inst_family": family,
                            "filename": item.get("filename"),
                            "size_mb": item.get("sizeMB"),
                            "url": item.get("url"),
                        })
            entries.sort(key=lambda row: (row["inst_family"], str(row["filename"])))
            module_report["files_found"] = len(entries)
            module_report["total_size_mb"] = round(
                sum(float(item.get("size_mb") or 0) for item in entries), 3
            )
            module_report["files"] = [
                {key: value for key, value in item.items() if key != "url"}
                for item in entries
            ]
            small = next((item for item in entries
                          if 0 < float(item.get("size_mb") or 0) <= MAX_SAMPLE_MB), None)
            module_report["sample_archive"] = _probe_sample(small) if small else {
                "sample_status": "no_archive_below_size_limit",
                "sample_limit_mb": MAX_SAMPLE_MB,
            }
            report["modules"][module] = module_report
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, RuntimeError) as exc:
        report["status"] = "probe_failed"
        report["error"] = str(exc)[:400]
    else:
        report["status"] = "probe_complete"
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    print(rendered)
    try:
        with open("okx_l2_archive_probe.json", "w", encoding="utf-8") as handle:
            handle.write(rendered + "\n")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write("## OKX historical L2 archive probe\n\n" + rendered + "\n")
    except (KeyError, OSError):
        pass


if __name__ == "__main__":
    main()
