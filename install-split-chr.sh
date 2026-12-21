#!/usr/bin/env bash
# EXPERIMENTAL. Run only from a rescue environment on a disposable VPS.
set -Eeuo pipefail

usage() {
  cat <<'EOF'
Usage: sudo ./install-split-chr.sh --chr-image /path/chr.img --disk /dev/vda [--chr-reserve-mib 1024] [--write]

Without --write: preflight only. Writing is disabled after a failed CHR 7.16.1 split-disk test.
The script does NOT configure RouterOS network, credentials, or containers.
EOF
}

chr_image=''; disk=''; reserve=1024; write=false
while (($#)); do
  case "$1" in
    --chr-image|--disk|--chr-reserve-mib)
      (($# >= 2)) || { echo "Missing argument for $1" >&2; exit 2; }
      case "$1" in --chr-image) chr_image=$2;; --disk) disk=$2;; *) reserve=$2;; esac
      shift 2;;
    --write) write=true; shift;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2;;
  esac
done
[[ -n $chr_image && -n $disk ]] || { usage >&2; exit 2; }
# Verified failed on CHR 7.16.1: no separate data disk appeared.
if $write; then
  echo 'WRITE DISABLED: CHR 7.16.1 test did not expose a separate data partition. See README-install-chr.md.' >&2
  exit 1
fi
[[ $reserve =~ ^[0-9]+$ ]] || { echo 'Reserve must be integer MiB' >&2; exit 2; }
((reserve >= 512)) || { echo 'Reserve must be at least 512 MiB' >&2; exit 2; }
((EUID == 0)) || { echo 'Run as root in Rescue mode' >&2; exit 1; }
for command in python3 lsblk blockdev findmnt dd cmp stat readlink; do
  command -v "$command" >/dev/null || { echo "Missing: $command" >&2; exit 1; }
done
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ -f $script_dir/build-split-image.py ]] || { echo 'Builder missing beside installer' >&2; exit 1; }
chr_image=$(readlink -f -- "$chr_image")
disk=$(readlink -f -- "$disk")
[[ -f $chr_image && -s $chr_image ]] || { echo 'CHR RAW image missing or empty' >&2; exit 1; }
[[ -b $disk && $(lsblk -dnro TYPE -- "$disk") == disk ]] || { echo 'Target must be a whole block disk' >&2; exit 1; }
[[ $chr_image != "$disk" ]] || { echo 'Source and target are identical' >&2; exit 1; }

# A rescue system must not mount or swap on any part of the target disk.
while IFS= read -r device; do
  [[ -n $device ]] || continue
  if findmnt -rn -S "$device" >/dev/null; then
    echo "Refusing mounted target device: $device" >&2; exit 1
  fi
  if command -v swapon >/dev/null && swapon --noheadings --raw --output NAME | grep -Fxq -- "$device"; then
    echo "Refusing active swap: $device" >&2; exit 1
  fi
done < <(lsblk -nrpo NAME -- "$disk")

bytes=$(blockdev --getsize64 "$disk")
disk_mib=$((bytes / 1048576))
((disk_mib >= reserve + 1024)) || { echo 'Target is too small' >&2; exit 1; }
image_bytes=$(stat -c %s -- "$chr_image")
((image_bytes < reserve * 1048576)) || { echo 'CHR image exceeds reserved area' >&2; exit 1; }
echo "Target disk: $disk ($disk_mib MiB)"
echo "Source CHR RAW: $chr_image ($image_bytes bytes)"
echo "CHR reserve: $reserve MiB; data partition: $((disk_mib-reserve)) MiB"
echo 'WARNING: RouterOS boot and container use of partition 3 are UNVERIFIED.'
if ! $write; then
  echo 'Preflight only. Disk writing is disabled after failed CHR 7.16.1 test.'
  exit 0
fi

# Build BEFORE the point of no return. A sparse image needs free space for its
# actual allocated blocks; on a 512-byte-sector disk the final tail is unused.
tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/install-chr.XXXXXXXX")
trap 'rm -rf -- "$tmpdir"' EXIT
image="$tmpdir/split.img"
python3 "$script_dir/build-split-image.py" --chr-image "$chr_image" --output "$image" \
  --disk-mib "$disk_mib" --chr-reserve-mib "$reserve"
# Detect image stored on a mounted partition of the target disk (normally
# already rejected above), and refuse accidental output on a tiny tmpfs.
available=$(df -B1 --output=avail "$tmpdir" | tail -n 1)
((available >= image_bytes + 64 * 1048576)) || { echo 'Insufficient free space for image build' >&2; exit 1; }

printf 'ERASE %s permanently. Type its exact path to continue: ' "$disk" >&2
IFS= read -r confirmation </dev/tty
[[ $confirmation == "$disk" ]] || { echo 'Cancelled' >&2; exit 1; }
# Recheck mounts immediately before overwrite.
while IFS= read -r device; do
  findmnt -rn -S "$device" >/dev/null && { echo "Target became mounted: $device" >&2; exit 1; }
done < <(lsblk -nrpo NAME -- "$disk")
echo 'Writing disk image. Do not interrupt.' >&2
dd if="$image" of="$disk" bs=4M conv=fsync status=progress
# Compare the entire generated image with the written portion of the target.
head_bytes=$(stat -c %s -- "$image")
cmp -n "$head_bytes" "$image" "$disk"
sync
echo 'Byte comparison passed. Installation image written. Do not boot into public network before securing RouterOS.'
echo 'Use provider console to inspect CHR and partition 3. This is still experimental.'
