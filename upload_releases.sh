#!/usr/bin/env bash
# Upload each local dsh-<version>.tgz as a GitHub Release asset (tag = version).
# Requires: gh CLI logged in, and this repo pushed with origin set.
set -euo pipefail
cd "$(dirname "$0")"
for f in releases/dsh-*.tgz; do
  ver="${f#releases/dsh-}"; ver="${ver%.tgz}"
  if gh release view "$ver" >/dev/null 2>&1; then
    echo "skip $ver (release exists)"
  else
    echo "create release $ver"
    gh release create "$ver" "$f" --title "dsh $ver" --notes "npm @deepseek-ai/dsh@$ver 原包归档，sha512 integrity 已校验。详见仓库 README 与 manifest.json。"
  fi
done
echo "all releases uploaded"
