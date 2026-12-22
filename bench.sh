#!/usr/bin/env sh
# bench-suite launcher for Linux and macOS: installs everything it needs into .bench/ (git-ignored),
# then runs the `bench` CLI. Usage mirrors bench.ps1: ./bench.sh run --level quick
set -eu

ROOT="$(cd "$(dirname "$0")" && pwd)"
BENCH_DIR="$ROOT/.bench"
# Pinned uv release; hashes from the release's .sha256 assets (astral-sh/uv 0.13.15, 2026-12-13).
UV_VERSION="0.13.15"

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) ASSET="uv-x86_64-unknown-linux-gnu.tar.gz"; SHA="0bfe1e1319fcf977189b2cae1e39de6525f9412714a580b5c6d209d03e7dceab" ;;
  Linux-aarch64) ASSET="uv-aarch64-unknown-linux-gnu.tar.gz"; SHA="9c7ffc5ef480251577f6388ef1c09b5d717a61df5b23bdbd03ebf63ee9102767" ;;
  Darwin-arm64) ASSET="uv-aarch64-apple-darwin.tar.gz"; SHA="fd5de59c5e2bb987ee79ecfc4176973a0ad0befa8a8833e2dbf09a17678a6c21" ;;
  Darwin-x86_64) ASSET="uv-x86_64-apple-darwin.tar.gz"; SHA="75e3ab5a3697d6dcc63c1a164d22e1737b7f3d14f81ee0a139eae6727f95def5" ;;
  *) echo "Unsupported platform: $(uname -s)-$(uname -m)" >&2; exit 1 ;;
esac

# Temporary files too: uv leaves its lock files there. BENCH_USER_TEMP: see core/footprint.py.
export BENCH_USER_TEMP="${BENCH_USER_TEMP:-${TMPDIR:-/tmp}}"
export TMPDIR="$BENCH_DIR/cache/tmp"
mkdir -p "$TMPDIR"

UV_DIR="$BENCH_DIR/tools/uv/$UV_VERSION"
UV="$UV_DIR/uv"
if [ ! -x "$UV" ]; then
  mkdir -p "$UV_DIR"
  URL="https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$ASSET"
  echo "[bench] Downloading uv $UV_VERSION from $URL"
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$URL" -o "$UV_DIR/$ASSET"
  elif command -v wget >/dev/null 2>&1; then wget -q "$URL" -O "$UV_DIR/$ASSET" # Ubuntu desktop has no curl
  else echo "Neither curl nor wget found: install one (e.g. sudo apt install curl)" >&2; exit 1; fi
  if command -v sha256sum >/dev/null 2>&1; then GOT="$(sha256sum "$UV_DIR/$ASSET" | cut -d' ' -f1)";
  else GOT="$(shasum -a 256 "$UV_DIR/$ASSET" | cut -d' ' -f1)"; fi
  if [ "$GOT" != "$SHA" ]; then rm -f "$UV_DIR/$ASSET"; echo "Wrong uv checksum: $GOT" >&2; exit 1; fi
  tar -xzf "$UV_DIR/$ASSET" -C "$UV_DIR" --strip-components=1
  rm -f "$UV_DIR/$ASSET"
fi

export UV_PYTHON_INSTALL_DIR="$BENCH_DIR/python"
export UV_CACHE_DIR="$BENCH_DIR/cache/uv"
# One venv per OS/arch: the same .bench may be used from Windows and Linux (dual boot, WSL, USB).
export UV_PROJECT_ENVIRONMENT="$BENCH_DIR/venv-$(uname -s | tr 'A-Z' 'a-z')-$(uname -m)"
export UV_PYTHON_PREFERENCE="only-managed"
export PYTHONPYCACHEPREFIX="$BENCH_DIR/cache/pycache" # no __pycache__ in src/

cd "$ROOT"
if [ "${1:-}" = "check" ]; then
  shift
  exec "$UV" run --quiet --frozen --all-extras python scripts/check.py "$@"
fi
exec "$UV" run --quiet --frozen --all-extras bench "$@"
