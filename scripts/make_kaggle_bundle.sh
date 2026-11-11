#!/usr/bin/env bash
# Build dist/triguard-kaggle.zip: the committed project (with its git history, so runs record the
# commit) plus the trained detector checkpoint named in config/triguard.yaml. Upload the zip to
# Kaggle as a private dataset named "triguard-bundle" (see docs/kaggle.md).
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -n "$(git status --porcelain)" ]; then
  echo "Uncommitted changes: commit them first, so Kaggle runs exactly what git records." >&2
  exit 1
fi
ckpt=$(.venv/bin/python -c "import yaml; print(yaml.safe_load(open('config/triguard.yaml'))['detector']['model'])")
[ -f "$ckpt/model.safetensors" ] || { echo "Detector checkpoint $ckpt not found." >&2; exit 1; }

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git clone -q . "$work/triguard"                    # committed files + .git only
mkdir -p "$work/triguard/$(dirname "$ckpt")"
cp -R "$ckpt" "$work/triguard/$ckpt"
mkdir -p dist
rm -f dist/triguard-kaggle.zip
(cd "$work" && zip -qr - triguard) > dist/triguard-kaggle.zip
echo "built dist/triguard-kaggle.zip ($(du -h dist/triguard-kaggle.zip | cut -f1)) at commit $(git rev-parse --short HEAD)"
