#!/usr/bin/env python3
"""Download every published version of @deepseek-ai/dsh from npm and verify integrity."""
import base64, hashlib, json, pathlib, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
OUT = ROOT / "releases"
PKG = "@deepseek-ai/dsh"
REGISTRY = "https://registry.npmjs.org/@deepseek-ai%2fdsh"

def main():
    OUT.mkdir(exist_ok=True)
    with urllib.request.urlopen(REGISTRY, timeout=60) as r:
        meta = json.load(r)
    versions = []
    for ver, info in meta["versions"].items():
        dist = info.get("dist", {})
        url = dist.get("tarball")
        if not url:
            continue
        name = f"dsh-{ver}.tgz"
        path = OUT / name
        if not path.exists():
            print(f"downloading {ver} ...", flush=True)
            with urllib.request.urlopen(url, timeout=120) as r:
                path.write_bytes(r.read())
        data = path.read_bytes()
        sha256 = hashlib.sha256(data).hexdigest()
        integrity = dist.get("integrity", "")
        ok = None
        if integrity.startswith("sha512-"):
            expected = integrity.split("-", 1)[1]
            actual = base64.b64encode(hashlib.sha512(data).digest()).decode()
            ok = actual == expected
            if not ok:
                raise SystemExit(f"integrity mismatch for {ver}")
        versions.append({
            "version": ver,
            "file": f"releases/{name}",
            "size_bytes": len(data),
            "sha256": sha256,
            "npm_integrity": integrity,
            "integrity_verified": ok,
            "published": meta.get("time", {}).get(ver),
            "source_url": url,
        })
        print(f"ok {ver} {len(data)} bytes sha256={sha256[:12]}...", flush=True)
    # sort by publish time
    versions.sort(key=lambda x: x["published"] or "")
    manifest = {
        "package": PKG,
        "description": meta.get("description"),
        "dist_tags": meta.get("dist-tags"),
        "version_count": len(versions),
        "versions": versions,
    }
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    lines = [f"{v['sha256']}  {v['file']}" for v in versions]
    (ROOT / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    print(f"done: {len(versions)} versions, total {sum(v['size_bytes'] for v in versions)} bytes")

if __name__ == "__main__":
    main()
