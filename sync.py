#!/usr/bin/env python3
"""Sync dsh archive: npm tarballs (all versions) + official desktop installers.

Downloads anything new, verifies npm integrity, updates manifest.json /
desktop-manifest.json / SHA256SUMS / version.json / README.md, uploads new files to
GitHub Releases (tag = version), commits and pushes repo changes.
Prints a summary; exits 0 whether or not there was anything new.
"""
import base64, hashlib, json, pathlib, re, subprocess, sys, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
REL = ROOT / "releases"
DESK = ROOT / "desktop"
REGISTRY = "https://registry.npmjs.org/@deepseek-ai%2fdsh"
DESKTOP_SOURCES = {
    "windows-x64": "https://download.deepseek.com/desktop/dsh-latest-windows-x64.exe",
    "macos-arm64": "https://download.deepseek.com/desktop/dsh-latest-macos-arm64.dmg",
    "macos-x64": "https://download.deepseek.com/desktop/dsh-latest-macos-x64.dmg",
    "linux-x64": "https://download.deepseek.com/desktop/dsh-latest-linux-x64.AppImage",
}

def sha256(data): return hashlib.sha256(data).hexdigest()

def head(url):
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "dsh-archive-sync"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return dict(r.headers)

def download(url, path):
    print(f"downloading {url} -> {path.name}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "dsh-archive-sync"})
    with urllib.request.urlopen(req, timeout=600) as r, open(path, "wb") as f:
        expected = int(r.headers.get("Content-Length") or -1)
        while True:
            chunk = r.read(1024 * 1024)
            if not chunk: break
            f.write(chunk)
    actual = path.stat().st_size
    if expected > 0 and actual != expected:
        raise SystemExit(f"download incomplete {path.name}: {actual} != {expected}")

def gh_release_has(tag, asset):
    r = subprocess.run(["gh", "release", "view", tag, "--json", "assets",
                        "--jq", ".assets[].name"], capture_output=True, text=True, cwd=ROOT)
    return r.returncode == 0 and asset in r.stdout.split()

def gh_upload(tag, path, title, notes):
    if gh_release_has(tag, path.name):
        print(f"release {tag} already has {path.name}", flush=True); return False
    exists = subprocess.run(["gh", "release", "view", tag], capture_output=True, cwd=ROOT).returncode == 0
    if exists:
        cmd = ["gh", "release", "upload", tag, str(path), "--clobber"]
    else:
        cmd = ["gh", "release", "create", tag, str(path), "--title", title, "--notes", notes]
    print(" ".join(cmd[:4]), tag, path.name, flush=True)
    subprocess.run(cmd, check=True, cwd=ROOT)
    return True

def main():
    REL.mkdir(exist_ok=True); DESK.mkdir(exist_ok=True)
    new_items = []

    # --- npm versions ---
    with urllib.request.urlopen(REGISTRY, timeout=60) as r:
        meta = json.load(r)
    versions = []
    for ver, info in meta["versions"].items():
        dist = info.get("dist", {}); url = dist.get("tarball")
        if not url: continue
        name = f"dsh-{ver}.tgz"; path = REL / name
        if not path.exists():
            download(url, path); new_items.append(f"npm {ver}")
        data = path.read_bytes()
        integrity = dist.get("integrity", "")
        ok = None
        if integrity.startswith("sha512-"):
            ok = base64.b64encode(hashlib.sha512(data).digest()).decode() == integrity.split("-", 1)[1]
            if not ok: raise SystemExit(f"integrity mismatch {ver}")
        versions.append({"version": ver, "file": f"releases/{name}", "size_bytes": len(data),
                         "sha256": sha256(data), "npm_integrity": integrity,
                         "integrity_verified": ok, "published": meta.get("time", {}).get(ver),
                         "source_url": url})
        gh_upload(ver, path, f"dsh {ver}",
                  f"npm @deepseek-ai/dsh@{ver} 原包归档，sha512 integrity 已校验。桌面版安装包（如有）也在本 Release。详见仓库 README 与 manifest.json。")
    versions.sort(key=lambda x: x["published"] or "")
    manifest = {"package": "@deepseek-ai/dsh", "description": meta.get("description"),
                "dist_tags": meta.get("dist-tags"), "version_count": len(versions), "versions": versions}
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

    # --- desktop installers ---
    desk_manifest_path = ROOT / "desktop-manifest.json"
    desk = json.loads(desk_manifest_path.read_text()) if desk_manifest_path.exists() else {"installers": []}
    known = {(d["platform"], d.get("etag")) for d in desk["installers"]}
    for platform, url in DESKTOP_SOURCES.items():
        try:
            h = head(url)
        except Exception as e:
            print(f"desktop {platform}: HEAD failed {e}", flush=True); continue
        cd = h.get("Content-Disposition", "")
        m = re.search(r'filename="([^"]+)"', cd)
        filename = m.group(1) if m else f"deepseek-harness-{platform}" + pathlib.Path(url).suffix
        etag = (h.get("ETag") or "").strip('"')
        if (platform, etag) in known:
            print(f"desktop {platform}: unchanged {filename}", flush=True); continue
        path = DESK / filename
        if not path.exists() or path.stat().st_size != int(h.get("Content-Length", -1)):
            download(url, path)
        data_hash = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""): data_hash.update(chunk)
        vm = re.search(r"deepseek-harness-([0-9][^-]*-(?:alpha|rc|beta)\.\d+|[0-9]+\.[0-9]+\.[0-9]+)-", filename)
        version = vm.group(1) if vm else None
        entry = {"platform": platform, "version": version, "file": f"desktop/{filename}",
                 "size_bytes": path.stat().st_size, "sha256": data_hash.hexdigest(),
                 "etag": etag, "last_modified": h.get("Last-Modified"), "source_url": url}
        desk["installers"] = [d for d in desk["installers"] if not (d["platform"] == platform and d.get("etag") == etag)]
        desk["installers"].append(entry)
        tag = version or f"desktop-{platform}-{(h.get('Last-Modified') or '')[:16].replace(' ', '-')}"
        gh_upload(tag, path, f"dsh {version or platform}",
                  f"官方桌面版安装包（{platform}），来源 download.deepseek.com，文件名 {filename}。")
        new_items.append(f"desktop {platform} {version or filename}")
        print(f"desktop {platform}: archived {filename}", flush=True)
    desk["installers"].sort(key=lambda d: (d["platform"], d.get("last_modified") or ""))
    desk_manifest_path.write_text(json.dumps(desk, indent=2, ensure_ascii=False) + "\n")

    # --- SHA256SUMS + README ---
    lines = [f"{v['sha256']}  {v['file']}" for v in versions]
    lines += [f"{d['sha256']}  {d['file']}" for d in desk["installers"]]
    (ROOT / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    write_readme(manifest, desk)

    # --- commit & push if changed ---
    subprocess.run(["git", "add", "README.md", "manifest.json", "desktop-manifest.json",
                    "SHA256SUMS", "version.json", "download_all.py", "sync.py", "upload_releases.sh", ".gitignore"],
                   cwd=ROOT, check=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode != 0:
        msg = "Sync dsh archive: " + (", ".join(new_items) if new_items else "metadata update")
        subprocess.run(["git", "-c", "user.name=so135",
                        "-c", "user.email=134460125+so135@users.noreply.github.com",
                        "commit", "-q", "-m", msg], cwd=ROOT, check=True)
        subprocess.run(["git", "push", "-q"], cwd=ROOT, check=True)
        print("committed and pushed:", msg, flush=True)
    print("NEW_ITEMS:", json.dumps(new_items, ensure_ascii=False), flush=True)

def write_readme(m, desk):
    """Write version.json + README.md in history-versions style:
    one table per platform, newest first, direct download URL per row.
    Entries already in version.json that this sync does not generate
    (e.g. self-built unsigned Windows builds) are preserved."""
    dates = {v["version"]: (v["published"] or "")[:10] for v in m["versions"]}

    def dl(tag, filename):
        return ("https://github.com/so135/dsh-archive/releases/download/"
                + urllib.parse.quote(tag, safe="") + "/" + filename)

    generated = []
    for v in m["versions"]:
        generated.append({
            "name": f"dsh {v['version']} for npm", "version": v["version"],
            "platform": "npm", "publish_date": dates[v["version"]],
            "url": dl(v["version"], f"dsh-{v['version']}.tgz")})
    desk_labels = {
        "windows-x64": ("Windows", "dsh {v} for Windows"),
        "macos-arm64": ("macOS", "dsh {v} for macOS arm64"),
        "macos-x64": ("macOS", "dsh {v} for macOS x64"),
        "linux-x64": ("Linux", "dsh {v} for Linux"),
    }
    months = {m: i + 1 for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
         "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
    for d in desk["installers"]:
        platform, label = desk_labels[d["platform"]]
        version = d.get("version")
        filename = pathlib.Path(d["file"]).name
        if version:
            name = label.format(v=version)
            tag = version
            date = dates.get(version, "")
        else:
            name = "dsh for macOS x64（官方未标注版本）"
            tag = f"desktop-{d['platform']}-{(d.get('last_modified') or '')[:16].replace(' ', '-')}"
            lm = re.search(r"(\d{2}) (\w{3}) (\d{4})", d.get("last_modified") or "")
            date = f"{lm.group(3)}-{months[lm.group(2)]:02d}-{lm.group(1)}" if lm else ""
        generated.append({"name": name, "version": version, "platform": platform,
                          "publish_date": date, "url": dl(tag, filename)})

    version_path = ROOT / "version.json"
    existing = []
    if version_path.exists():
        try:
            existing = json.loads(version_path.read_text())
        except Exception:
            existing = []
    generated_urls = {e["url"] for e in generated}
    entries = generated + [e for e in existing if e.get("url") not in generated_urls]
    entries.sort(key=lambda e: (e.get("publish_date") or "", e.get("name") or ""),
                 reverse=True)
    version_path.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n")

    sections = []
    for platform in ["Windows", "macOS", "Linux", "npm"]:
        rows = [f"| {e['name']} | ({e['publish_date']}) | {e['url']} |"
                for e in entries if e["platform"] == platform]
        sections.append(f"## {platform}平台\n\n"
                        "| 软件版本 | 发布日期 | 下载地址 |\n"
                        "| --- | --- | --- |\n" + "\n".join(rows))
    latest = m["dist_tags"].get("latest")
    readme = f"""# [dsh 历史版本](https://www.npmjs.com/package/@deepseek-ai/dsh)

dsh 历史版本

DeepSeek Harness dsh 历史版本下载地址，npm 包来自官方 registry，桌面版来自官方 download.deepseek.com，旧版 Windows 为官方源码自编译（文件名带 `-unsigned`，无签名，安装时可能触发 SmartScreen）

平台：[Windows](#windows平台) · [macOS](#macos平台) · [Linux](#linux平台) · [npm](#npm平台)

相关项目

[dsh-purge 备份](https://github.com/so135/dsh-purge)

{(chr(10) * 2).join(sections)}

## 说明

- 共归档 {m['version_count']} 个 npm 版本，当前 `latest` = `{latest}`，`alpha` = `{m['dist_tags'].get('alpha')}`；定时任务每 6 小时检查一次，有新版本自动下载、上传到 Releases 并更新本页
- macOS / Linux 桌面版官方只提供最新版固定链接，历史版本官方不提供下载，本仓库从开始归档之日起保存每一版；0.1.3-alpha.2 及更早官方还没有桌面应用，无桌面版可下
- 也可以直接用 npm 安装指定版本：`npm install -g @deepseek-ai/dsh@{latest}`
- 校验文件：仓库根目录有 `SHA256SUMS`、`manifest.json`（npm 版本清单）、`desktop-manifest.json`（桌面版清单）和 `version.json`（全部下载地址清单）
- 本仓库只是 dsh 发布包的归档镜像，方便离线保存和回退到任意历史版本。dsh 本体由 DeepSeek 开发，版权归原作者所有；alpha / rc 版本可能包含不兼容变更，不建议用于生产环境
"""
    (ROOT / "README.md").write_text(readme)

if __name__ == "__main__":
    main()
