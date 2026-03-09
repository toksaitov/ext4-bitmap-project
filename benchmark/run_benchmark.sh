#!/usr/bin/env bash
#
# run_benchmark.sh: measure ext4 block allocation latency under three
# fragmentation scenarios.
#
# Creates a 128 MB ext4 filesystem on a ramdisk (single block group),
# sets up one of three fragmentation patterns, then traces allocations
# with trace-cmd.
#
# Modes:
#   high:   20000 x 4 KB files, delete every other one (~10000 free
#           extents).  Traces 5000 sequential 4 KB allocations.
#   low:    nearly empty filesystem (1-2 free extents).  Traces 5000
#           sequential 4 KB allocations.
#   sparse: 200 x 512 KB files, delete every 4th (50 multi-block free
#           regions).  Traces tar extraction of kernel headers.
#
# Outputs the trace-cmd report to stdout (capture with a redirect on
# the host).  Status messages go to stderr.
#
# Usage: ./run_benchmark.sh <stock|sabotaged> <high|low|sparse>
#

set -euo pipefail

LABEL="${1:?Usage: $0 <stock|sabotaged> <high|low|sparse>}"
MODE="${2:?Usage: $0 <stock|sabotaged> <high|low|sparse>}"

if [[ "$MODE" != "high" && "$MODE" != "low" && "$MODE" != "sparse" ]]; then
    echo "Error: mode must be 'high', 'low', or 'sparse', got '$MODE'" >&2
    exit 1
fi

TAR_SRC=/usr/local/src/linux-6.8.0-94/include/linux
TAR_FILE=/tmp/linux-headers.tar

IMG=/tmp/test.img
MNT=/tmp/mnt_bench
TRACE_OUT=/tmp/trace.dat

cleanup() {
    sync 2>/dev/null || true
    cd /
    umount "$MNT" 2>/dev/null || true
    rm -rf "$MNT" "$IMG" "$TRACE_OUT" "$TAR_FILE" /tmp/trace.dat.cpu* 2>/dev/null || true
}
trap cleanup EXIT

if [[ "$MODE" == "sparse" ]]; then
    echo "Creating tar archive from $TAR_SRC." >&2
    tar cf "$TAR_FILE" -C "$(dirname "$TAR_SRC")" "$(basename "$TAR_SRC")"
fi

echo "Creating 128 MB ext4 image." >&2
dd if=/dev/zero of="$IMG" bs=1M count=128 status=none
mkfs.ext4 -q -F -b 4096 -O ^flex_bg,^resize_inode -N 50000 "$IMG"
mkdir -p "$MNT"
mount -o loop "$IMG" "$MNT"

if [[ "$MODE" == "high" ]]; then
    NFILES=20000
    echo "Creating $NFILES x 4 KB files." >&2
    mkdir -p "$MNT/fill"
    for f in $(seq 0 $((NFILES - 1))); do
        dd if=/dev/zero of="$MNT/fill/f$f" bs=4096 count=1 status=none 2>/dev/null || true
    done
    sync
    echo "Deleting every other file." >&2
    for f in $(seq 0 2 $((NFILES - 1))); do
        rm -f "$MNT/fill/f$f"
    done
    sync

elif [[ "$MODE" == "sparse" ]]; then
    echo "Creating 200 x 512 KB files." >&2
    mkdir -p "$MNT/frag"
    for i in $(seq 1 200); do
        dd if=/dev/zero of="$MNT/frag/f$i" bs=512K count=1 status=none 2>/dev/null || true
    done
    sync
    echo "Deleting every 4th file (50 free regions)." >&2
    for i in $(seq 4 4 200); do
        rm -f "$MNT/frag/f$i"
    done
    sync
fi

if [[ "$MODE" == "high" || "$MODE" == "low" ]]; then
    TRACE_FILES=5000
    TRACE_DIR="$MNT/traced"
    mkdir -p "$TRACE_DIR"
    echo "Tracing $TRACE_FILES allocations ($MODE fragmentation)." >&2
    TRACED_CMD="export PATH=$PATH; for i in \$(seq 0 $((TRACE_FILES - 1))); do dd if=/dev/zero of=$TRACE_DIR/t\$i bs=4096 count=1 status=none 2>/dev/null; done; sync"
    trace-cmd record -o "$TRACE_OUT" -e ext4:ext4_allocate_blocks \
        bash -c "$TRACED_CMD" 2>&2 || true
else
    echo "Tracing tar extraction ($LABEL)." >&2
    trace-cmd record -o "$TRACE_OUT" -e ext4:ext4_allocate_blocks \
        bash -c "export PATH=$PATH; tar xf $TAR_FILE -C $MNT 2>/dev/null; sync" 2>&2 || true
fi

echo "Generating trace report." >&2
trace-cmd report -i "$TRACE_OUT"

echo "Verifying filesystem integrity." >&2
if [[ "$MODE" == "high" || "$MODE" == "low" ]]; then
    FILE_COUNT=$(ls "$TRACE_DIR" | wc -l)
    if [[ "$FILE_COUNT" -ne "$TRACE_FILES" ]]; then
        echo "Error: expected $TRACE_FILES traced files, found $FILE_COUNT." >&2
        exit 1
    fi
    BAD_SIZE=$(find "$TRACE_DIR" -type f ! -size 4096c | wc -l)
    if [[ "$BAD_SIZE" -gt 0 ]]; then
        echo "Error: $BAD_SIZE traced files have wrong size (expected 4096)." >&2
        exit 1
    fi
fi
if [[ "$MODE" == "sparse" ]]; then
    CORRUPTED=$(tar df "$TAR_FILE" -C "$MNT" 2>/dev/null | grep -c 'Contents differ' || true)
    if [[ "$CORRUPTED" -gt 0 ]]; then
        echo "Error: $CORRUPTED extracted files have corrupted content." >&2
        exit 1
    fi
fi
sync
umount "$MNT"
e2fsck -fn "$IMG" >&2
echo "Filesystem integrity check passed." >&2
