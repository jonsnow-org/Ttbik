import json, sys, urllib.request
ids = sys.argv[1:]
for m in ids:
    try:
        u = f"https://modelscope.cn/api/v1/models/{m}/repo/files?Revision=master&Recursive=true"
        d = json.load(urllib.request.urlopen(u, timeout=20))
        fs = (d.get("Data") or {}).get("Files") or []
        g = [f"{f['Name']}:{f['Size']/1e9:.2f}G" for f in fs if f['Name'].lower().endswith('.gguf') and ('q4_k_m' in f['Name'].lower() or 'q8_0' in f['Name'].lower())]
        lic = ""
        try:
            info = json.load(urllib.request.urlopen(f"https://modelscope.cn/api/v1/models/{m}", timeout=20))
            lic = (info.get("Data") or {}).get("License")
        except Exception as e:
            lic = f"?{e}"
        print(m, "| code", d.get("Code"), "| files", len(fs), "| license", lic, "|", g[:3])
    except Exception as e:
        print(m, "ERR", e)
