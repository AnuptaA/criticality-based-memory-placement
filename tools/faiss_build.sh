#!/usr/bin/env bash
# Build the two FAISS trees from the pinned commit, both with the SAME
# FAISS_OPT_LEVEL:
#   $FAISS_CLEAN : unpatched, used for every timed run
#   $FAISS_TRACE : trace patch v2 applied, used only for traces
# Each install dir has stamp.json {commit, opt_level, patch_sha256, lib}.
# Rebuilds only if the stamp does not match. Refuses to reuse a tree whose
# opt level differs unless --force is given (then rebuilds it).
#
# Usage: tools/faiss_build.sh [--force] [clean|trace|both]
set -euo pipefail
source "$(dirname "$0")/env.sh"

FORCE=0; WHICH=both
for a in "$@"; do
  case "$a" in
    --force) FORCE=1 ;;
    clean|trace|both) WHICH="$a" ;;
    *) die "unknown arg $a" ;;
  esac
done

case "$FAISS_OPT_LEVEL" in
  generic|dd) TARGET=faiss ;;
  avx2) TARGET=faiss_avx2 ;;
  avx512) TARGET=faiss_avx512 ;;
  sve) TARGET=faiss_sve ;;
  *) die "unsupported FAISS_OPT_LEVEL=$FAISS_OPT_LEVEL" ;;
esac
LIBNAME="lib${TARGET}.a"
# Build dirs are temporary; in the container keep them off the virtiofs mount
# and cap parallelism so heavy C++20 TUs fit in the VM's memory.
if [ "$IN_CONTAINER" = 1 ]; then
  BUILD_TMP="${FAISS_BUILD_TMP:-/root/faiss-build}"; JOBS="${FAISS_JOBS:-4}"
else
  BUILD_TMP="${FAISS_BUILD_TMP:-$FAISS_ROOT}"; JOBS="${FAISS_JOBS:-$NPROC}"
fi
PATCH_SHA="$(sha256sum "$REPO/tools/patch_faiss_trace.py" | cut -d' ' -f1)"
mkdir -p "$FAISS_ROOT"

# --- source checkout (shared) ---
SRC="$FAISS_ROOT/src"
if [ ! -d "$SRC/.git" ]; then
  log "cloning FAISS"
  git clone -q --filter=blob:none https://github.com/facebookresearch/faiss.git "$SRC"
fi
if ! git -C "$SRC" cat-file -e "$FAISS_COMMIT^{commit}" 2>/dev/null; then
  git -C "$SRC" fetch origin
fi

stamp_json() {  # flavor patch_sha
  printf '{"commit": "%s", "opt_level": "%s", "patch_sha256": "%s", "lib": "%s", "target": "%s"}\n' \
    "$FAISS_COMMIT" "$FAISS_OPT_LEVEL" "$2" "$LIBNAME" "$TARGET"
}

build_flavor() {  # flavor install_dir
  local flavor="$1" inst="$2" psha="none"
  [ "$flavor" = trace ] && psha="$PATCH_SHA"
  local want; want="$(stamp_json "$flavor" "$psha")"
  if [ -f "$inst/stamp.json" ]; then
    if [ "$(cat "$inst/stamp.json")" = "$want" ] && [ -f "$inst/lib/$LIBNAME" ]; then
      log "faiss-$flavor up to date ($inst)"; return 0
    fi
    local have_opt
    have_opt="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["opt_level"])' "$inst/stamp.json" 2>/dev/null || echo '?')"
    if [ "$have_opt" != "$FAISS_OPT_LEVEL" ] && [ "$FORCE" != 1 ]; then
      die "faiss-$flavor at $inst was built with opt level '$have_opt', requested '$FAISS_OPT_LEVEL'. Both trees must use the same level; rerun with --force to rebuild."
    fi
    log "faiss-$flavor stamp mismatch; rebuilding"
  fi
  local tree="$FAISS_ROOT/src-$flavor" bdir="$BUILD_TMP/build-$flavor"
  rm -rf "$tree" "$bdir" "$inst"
  mkdir -p "$tree"
  git -C "$SRC" archive "$FAISS_COMMIT" | tar -x -C "$tree"
  if [ "$flavor" = trace ]; then
    python3 "$REPO/tools/patch_faiss_trace.py" "$tree"
  fi
  log "configuring faiss-$flavor (opt=$FAISS_OPT_LEVEL target=$TARGET)"
  cmake -S "$tree" -B "$bdir" \
    -DFAISS_ENABLE_GPU=OFF -DFAISS_ENABLE_PYTHON=OFF -DBUILD_TESTING=OFF \
    -DFAISS_ENABLE_MKL=OFF -DFAISS_ENABLE_EXTRAS=OFF -DFAISS_ENABLE_METAL=OFF \
    -DFAISS_ENABLE_C_API=OFF -DBUILD_SHARED_LIBS=OFF \
    -DCMAKE_BUILD_TYPE=Release -DFAISS_OPT_LEVEL="$FAISS_OPT_LEVEL" >"$FAISS_ROOT/cmake-$flavor.log" 2>&1 \
    || { tail -40 "$FAISS_ROOT/cmake-$flavor.log"; die "cmake failed for $flavor"; }
  log "building faiss-$flavor with -j$JOBS (log: $FAISS_ROOT/make-$flavor.log)"
  cmake --build "$bdir" --target "$TARGET" -j"$JOBS" >"$FAISS_ROOT/make-$flavor.log" 2>&1 \
    || { tail -40 "$FAISS_ROOT/make-$flavor.log"; die "build failed for $flavor"; }
  # Manual install: the library for this opt level plus all headers.
  mkdir -p "$inst/lib" "$inst/include"
  cp "$bdir/faiss/$LIBNAME" "$inst/lib/"
  (cd "$tree" && find faiss -name '*.h' -print0 | xargs -0 -I{} cp --parents {} "$inst/include/")
  sha256sum "$inst/lib/$LIBNAME" | cut -d' ' -f1 >"$inst/lib_sha256.txt"
  stamp_json "$flavor" "$psha" >"$inst/stamp.json"
  rm -rf "$bdir"   # build dir is large; library + headers are all we need
  log "faiss-$flavor installed at $inst"
}

[ "$WHICH" = clean ] || [ "$WHICH" = both ] && build_flavor clean "$FAISS_CLEAN"
[ "$WHICH" = trace ] || [ "$WHICH" = both ] && build_flavor trace "$FAISS_TRACE"

# R6: both trees must share the opt level.
if [ -f "$FAISS_CLEAN/stamp.json" ] && [ -f "$FAISS_TRACE/stamp.json" ]; then
  python3 - "$FAISS_CLEAN/stamp.json" "$FAISS_TRACE/stamp.json" <<'PY'
import json, sys
a, b = (json.load(open(p)) for p in sys.argv[1:3])
if a["opt_level"] != b["opt_level"] or a["commit"] != b["commit"]:
    sys.exit(f"FATAL: clean/trace mismatch: {a} vs {b}")
print(f"faiss-clean and faiss-trace agree: commit={a['commit'][:12]} opt_level={a['opt_level']}")
PY
fi
