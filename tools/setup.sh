#!/usr/bin/env bash
# Idempotent setup, from fresh Ubuntu 22.04 to ready. Works in the local
# dev container (FAISS_OPT_LEVEL=generic, no perf, one NUMA node) and on the
# CloudLab server (FAISS_OPT_LEVEL=avx2).
#
# Usage: tools/setup.sh [--only STEP[,STEP...]]
# Steps, in order: packages faiss programs data index envrecord settings
set -euo pipefail
source "$(dirname "$0")/env.sh"

ONLY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --only) ONLY="$2"; shift 2 ;;
    *) die "unknown arg $1" ;;
  esac
done
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }

if [ "$(id -u)" = 0 ]; then SUDO=""; else SUDO="sudo"; fi
export PATH="$HOME/.local/bin:$PATH"

step_packages() {
  log "step packages"
  local pkgs="build-essential git curl ca-certificates numactl libnuma-dev libopenblas-dev libgflags-dev python3-pip tmux jq"
  local missing=""
  for p in $pkgs; do dpkg -s "$p" >/dev/null 2>&1 || missing="$missing $p"; done
  if [ -n "$missing" ]; then
    $SUDO apt-get update -qq
    DEBIAN_FRONTEND=noninteractive $SUDO apt-get install -y -qq $missing >/dev/null
  fi
  # perf: kernel-matched tools on the server. In a container the kernel does
  # not match, but linux-tools-generic still gives us perf 5.15's docs/--help.
  if [ "$IN_CONTAINER" = 1 ]; then
    dpkg -s linux-tools-generic >/dev/null 2>&1 || \
      DEBIAN_FRONTEND=noninteractive $SUDO apt-get install -y -qq linux-tools-common linux-tools-generic >/dev/null \
      || log "WARN: could not install linux-tools-generic in container (perf docs check will SKIP)"
  else
    DEBIAN_FRONTEND=noninteractive $SUDO apt-get install -y -qq \
      "linux-tools-$(uname -r)" linux-tools-common linux-tools-generic >/dev/null \
      || log "WARN: linux-tools install failed; perf-based steps will stop at G1"
  fi
  python3 -m pip install --user -q 'cmake>=3.24,<4' 'numpy<2.3' scipy pandas matplotlib
  cmake --version | head -1
}

step_faiss() { log "step faiss"; "$REPO/tools/faiss_build.sh" both; }

step_programs() {
  log "step programs"
  make -C "$REPO" -j"$NPROC" all
}

step_data() {
  log "step data"
  mkdir -p "$SIFT_DIR"
  # E3 keeps PEBS perf.data (several GB per main run); warn early if DATA_ROOT is small.
  local free_gb; free_gb=$(df -P -BG "$DATA_ROOT" | awk 'NR==2 {gsub("G","",$4); print $4}')
  log "free space at DATA_ROOT=$DATA_ROOT: ${free_gb} GB ($(df -P "$DATA_ROOT" | awk 'NR==2 {print $1}'))"
  if [ "${free_gb:-0}" -lt 40 ]; then
    log "WARN: < 40 GB free at $DATA_ROOT. See NOTES.md runbook step 0 (export DATA_ROOT=/mydata); E3 may run out of disk."
  fi
  declare -A SIZES=([sift_base.fvecs]=516000000 [sift_query.fvecs]=5160000
                    [sift_groundtruth.ivecs]=4040000 [sift_learn.fvecs]=51600000)
  local ok=1
  for f in "${!SIZES[@]}"; do
    [ -f "$SIFT_DIR/$f" ] && [ "$(stat -c %s "$SIFT_DIR/$f")" = "${SIZES[$f]}" ] || ok=0
  done
  if [ "$ok" = 0 ]; then
    local tmp="$DATA_ROOT/data/sift_dl"; mkdir -p "$tmp"
    log "downloading SIFT1M"
    curl -sS --retry 5 -o "$tmp/sift.tar.gz" ftp://ftp.irisa.fr/local/texmex/corpus/sift.tar.gz
    tar -xzf "$tmp/sift.tar.gz" -C "$tmp"
    for f in "${!SIZES[@]}"; do mv -f "$tmp/sift/$f" "$SIFT_DIR/$f"; done
    rm -rf "$tmp"
  fi
  for f in "${!SIZES[@]}"; do
    local s; s="$(stat -c %s "$SIFT_DIR/$f")"
    [ "$s" = "${SIZES[$f]}" ] || die "$f has size $s, expected ${SIZES[$f]}"
  done
  log "SIFT1M present and size-checked in $SIFT_DIR"
}

step_index() {
  log "step index"
  mkdir -p "$INDEX_DIR"
  local man="$INDEX.manifest.json"
  if [ -f "$INDEX" ] && [ -f "$man" ] && \
     [ "$(sha256sum "$INDEX" | cut -d' ' -f1)" = "$(jq -r .index_sha256 "$man")" ]; then
    log "index present with matching manifest"
  else
    # Server: single-threaded build for determinism. Container: any thread count.
    local thr=1; [ "$IN_CONTAINER" = 1 ] && thr="$NPROC"
    log "building index with $thr thread(s) (server: 10-20 min)"
    OMP_NUM_THREADS="$thr" "$BIN/build_index" --data "$SIFT_DIR" --out "$INDEX" \
      --M 16 --efc 200 --threads "$thr"
  fi
  mkdir -p "$REPO/results/index"
  cp "$man" "$REPO/results/index/index_manifest_$(hostname -s).json"
}

step_envrecord() {
  if [ "$IN_CONTAINER" = 1 ]; then log "step envrecord: SKIP (container)"; return 0; fi
  log "step envrecord"
  local d="$REPO/results/env/$(hostname -s)"; mkdir -p "$d"
  uname -a >"$d/uname.txt"
  (perf --version || true) >"$d/perf_version.txt" 2>&1
  lscpu >"$d/lscpu.txt"; lscpu -e >"$d/lscpu_e.txt"
  numactl --hardware >"$d/numactl_hardware.txt"
  (perf list 2>/dev/null || true) >"$d/perf_list.txt"
  {
    echo "thp_enabled: $(cat /sys/kernel/mm/transparent_hugepage/enabled)"
    echo "thp_defrag: $(cat /sys/kernel/mm/transparent_hugepage/defrag)"
    echo "numa_balancing: $(cat /proc/sys/kernel/numa_balancing)"
    echo "perf_event_paranoid: $(cat /proc/sys/kernel/perf_event_paranoid)"
    echo "governor: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo n/a)"
  } >"$d/kernel_settings.txt"
  gcc --version | head -1 >"$d/gcc_version.txt"
  echo "$FAISS_COMMIT" >"$d/faiss_commit.txt"
  cat "$FAISS_CLEAN/stamp.json" "$FAISS_TRACE/stamp.json" >"$d/faiss_stamps.txt" 2>/dev/null || true
  (sha256sum "$INDEX" 2>/dev/null || echo "index missing") >"$d/index_sha256.txt"
}

step_settings() {
  if [ "$IN_CONTAINER" = 1 ]; then log "step settings: SKIP (container)"; return 0; fi
  "$REPO/tools/machine_settings.sh"
}

for s in packages faiss programs data index envrecord settings; do
  want "$s" && "step_$s"
done
log "setup complete"
