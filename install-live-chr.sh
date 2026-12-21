#!/usr/bin/env bash
# EXPERIMENTAL: overwrites the disk currently running Ubuntu. Disposable VPS ONLY.
set -Eeuo pipefail
usage() {
  cat <<'EOF'
Usage: sudo ./install-live-chr.sh --chr-image /root/chr.img --disk /dev/vda [--chr-reserve-mib 1024] [--write]
Without --write: preflight only. Writing is disabled after a failed CHR 7.16.1 split-disk test.
Requires static BusyBox, provider console, and a disposable BIOS-mode test VPS.
EOF
}
chr_image=''; disk=''; reserve=1024; write=false
while (($#)); do
  case $1 in
    --chr-image|--disk|--chr-reserve-mib)
      (($# >= 2)) || { echo "Missing argument for $1" >&2; exit 2; }
      case $1 in --chr-image) chr_image=$2;; --disk) disk=$2;; *) reserve=$2;; esac
      shift 2;;
    --write) write=true; shift;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2;;
  esac
done
[[ -n $chr_image && -n $disk ]] || { usage >&2; exit 2; }
# Verified failed on CHR 7.16.1: RouterOS reported ~24.8 GiB internal space
# and /disk showed no separate data disk after this layout was written.
if $write; then
  echo 'WRITE DISABLED: CHR 7.16.1 test did not expose a separate data partition. See README-install-chr.md.' >&2
  exit 1
fi
[[ $reserve =~ ^[0-9]+$ ]] && ((reserve >= 512)) || { echo 'Reserve must be integer >=512 MiB' >&2; exit 2; }
((EUID == 0)) || { echo 'Run as root' >&2; exit 1; }
for cmd in python3 lsblk blockdev findmnt dd stat readlink file df mktemp cp sync swapoff ip mount umount; do
  command -v "$cmd" >/dev/null || { echo "Missing: $cmd" >&2; exit 1; }
done
[[ ! -d /sys/firmware/efi ]] || { echo 'UEFI live installation is not supported' >&2; exit 1; }
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ -f $script_dir/build-split-image.py && -f $script_dir/prepare-autorun.py ]] || { echo 'Builder or autorun helper missing beside installer' >&2; exit 1; }
chr_image=$(readlink -f -- "$chr_image")
disk=$(readlink -f -- "$disk")
[[ -f $chr_image && -s $chr_image ]] || { echo 'CHR RAW image missing or empty' >&2; exit 1; }
[[ -b $disk && $(lsblk -dnro TYPE -- "$disk") == disk ]] || { echo 'Target must be a whole block disk' >&2; exit 1; }
root_source=$(findmnt -no SOURCE /)
[[ $root_source == /dev/* ]] || { echo 'Root source is not a direct block device' >&2; exit 1; }
root_source=$(readlink -f -- "$root_source")
root_disk=$(lsblk -no PKNAME -- "$root_source" | head -n 1)
[[ -n $root_disk && $disk == "/dev/$root_disk" ]] || { echo "Target $disk is not the boot disk of $root_source" >&2; exit 1; }
bytes=$(blockdev --getsize64 "$disk")
disk_mib=$((bytes / 1048576))
((disk_mib >= reserve + 1024)) || { echo 'Disk too small' >&2; exit 1; }
image_bytes=$(stat -c %s -- "$chr_image")
((image_bytes < reserve * 1048576)) || { echo 'CHR image exceeds reserved area' >&2; exit 1; }
# The entire writer must remain executable after its own root disk is overwritten.
busybox=$(command -v busybox || true)
[[ -n $busybox ]] || { echo 'Install busybox-static first' >&2; exit 1; }
if ! file -b "$busybox" | grep -q 'statically linked'; then
  echo "BusyBox is not static ($busybox). Install busybox-static and retry." >&2
  exit 1
fi
for applet in sh dd sync sleep; do
  "$busybox" --list | grep -Fx "$applet" >/dev/null || { echo "BusyBox missing applet: $applet" >&2; exit 1; }
done
available=$(df -B1 --output=avail /dev/shm | tail -n 1)
needed=$((image_bytes + 128 * 1048576))
((available >= needed)) || { echo "Insufficient /dev/shm free space (need at least $needed bytes)" >&2; exit 1; }
echo "LIVE TEST TARGET: $disk ($disk_mib MiB), current root $root_source"
echo "Official CHR RAW: $chr_image ($image_bytes bytes)"
echo "CHR reserve: $reserve MiB; proposed unformatted partition 3: $((disk_mib-reserve)) MiB"
python3 "$script_dir/prepare-autorun.py" --image "$chr_image" --network-only
echo 'After overwrite SSH will disconnect. RouterOS boot, network mapping and container storage are UNVERIFIED.'
if ! $write; then echo 'Preflight only. Disk writing is disabled after failed CHR 7.16.1 test.'; exit 0; fi

ramdir=$(mktemp -d /dev/shm/install-chr.XXXXXXXX)
trap 'rm -rf -- "$ramdir"' EXIT
cp -- "$busybox" "$ramdir/busybox"
"$ramdir/busybox" sh -c 'exit 0' || { echo 'Static BusyBox failed in RAM' >&2; exit 1; }
image="$ramdir/split.img"
python3 "$script_dir/build-split-image.py" --chr-image "$chr_image" --output "$image" \
  --disk-mib "$disk_mib" --chr-reserve-mib "$reserve"
# Sparse holes do not consume tmpfs space; verify actual usage after building.
[[ $(stat -c %s -- "$image") -eq $((disk_mib * 1048576)) ]] || { echo 'Built image length mismatch' >&2; exit 1; }
python3 "$script_dir/prepare-autorun.py" --image "$image"
[[ $(df -B1 --output=avail /dev/shm | tail -n 1) -gt 67108864 ]] || { echo 'RAM filesystem nearly full' >&2; exit 1; }
cat > "$ramdir/write.sh" <<'EOF'
#!/bin/sh
# Everything referenced below is in RAM or kernel pseudo-filesystems.
BB=$1; IMAGE=$2; DISK=$3
$BB sync
echo 1 > /proc/sys/kernel/sysrq
# Emergency remount all mounted filesystems read-only before raw overwrite.
echo u > /proc/sysrq-trigger
$BB sleep 3
$BB dd if="$IMAGE" of="$DISK" bs=4M || { echo 'DD FAILED; recover through provider console' >&2; exit 1; }
$BB sync
echo 'Disk write complete. Rebooting through kernel SysRq.' >&2
echo s > /proc/sysrq-trigger
$BB sleep 2
echo b > /proc/sysrq-trigger
EOF
printf 'This will DESTROY the running Ubuntu on %s. Type LIVE ERASE %s: ' "$disk" "$disk" >&2
IFS= read -r confirmation </dev/tty
[[ $confirmation == "LIVE ERASE $disk" ]] || { echo 'Cancelled' >&2; exit 1; }
# Do not leave swap on the disk we are about to replace.
swapoff -a
sync
echo 'Point of no return: the kernel will remount filesystems read-only, overwrite the boot disk, and reboot.' >&2
trap - EXIT
exec "$ramdir/busybox" sh "$ramdir/write.sh" "$ramdir/busybox" "$image" "$disk"
