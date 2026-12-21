#!/usr/bin/env bash
# Offline reproduction of the CHR split-disk first-boot behavior.
# Only creates a new image file; never opens a host block device for writing.
set -Eeuo pipefail
usage() {
  cat <<'EOF'
Usage: ./test-qemu-layout.sh --chr-image ./chr-7.16.1.img --output /root/chr-test.img [--disk-mib 4096] [--seconds 240]
Creates a NEW disk image, boots it in isolated QEMU/TCG without network, then saves MBR dumps.
No host block device is modified. Ctrl+C stops the VM early; inspect its output files.
EOF
}
source=''; output=''; disk_mib=4096; seconds=240
while (($#)); do
  case $1 in
    --chr-image|--output|--disk-mib|--seconds)
      (($# >= 2)) || { echo "Missing argument for $1" >&2; exit 2; }
      case $1 in --chr-image) source=$2;; --output) output=$2;; --disk-mib) disk_mib=$2;; *) seconds=$2;; esac
      shift 2;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2;;
  esac
done
[[ -n $source && -n $output ]] || { usage >&2; exit 2; }
[[ $disk_mib =~ ^[0-9]+$ && $seconds =~ ^[0-9]+$ ]] || { echo 'Sizes/times must be integers' >&2; exit 2; }
((disk_mib >= 2048 && seconds >= 30 && seconds <= 1800)) || { echo 'Require disk >=2048 MiB and 30-1800 seconds' >&2; exit 2; }
for cmd in python3 qemu-system-x86_64 sfdisk timeout sha256sum; do
  command -v "$cmd" >/dev/null || { echo "Missing: $cmd" >&2; exit 1; }
done
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ -f $script_dir/build-split-image.py ]] || { echo 'Builder missing beside test script' >&2; exit 1; }
[[ -f $source && -s $source ]] || { echo 'CHR RAW image missing or empty' >&2; exit 1; }
[[ ! -e $output ]] || { echo 'Output already exists; choose a NEW filename' >&2; exit 1; }
python3 "$script_dir/build-split-image.py" --chr-image "$source" --output "$output" --disk-mib "$disk_mib"
echo "Image SHA-256 before boot: $(sha256sum "$output" | cut -d' ' -f1)"
sfdisk --dump "$output" > "${output}.before.sfdisk"
echo "Before boot partition table saved: ${output}.before.sfdisk"
echo "Booting CHR in QEMU (TCG, virtio disk, no network) for up to $seconds seconds."
echo 'Console may be blank if CHR does not send output to serial. Do not treat blank console as proof of boot.'
set +e
timeout --signal=TERM --kill-after=10 "$seconds" \
  qemu-system-x86_64 -accel tcg -m 512 -smp 1 -nographic -monitor none \
  -serial stdio -net none -boot c -drive "file=$output,format=raw,if=virtio,cache=writethrough"
rc=$?
set -e
case $rc in
  0|124|137) echo "QEMU finished/timed out (exit $rc)";;
  *) echo "QEMU failed (exit $rc); guest boot not proven" >&2;;
esac
sfdisk --dump "$output" > "${output}.after.sfdisk"
echo "After boot partition table saved: ${output}.after.sfdisk"
echo "Image SHA-256 after boot: $(sha256sum "$output" | cut -d' ' -f1)"
echo 'Partition-table comparison:'
diff -u "${output}.before.sfdisk" "${output}.after.sfdisk" || true
python3 - "$output" <<'PYMBR'
import struct
import sys
with open(sys.argv[1], 'rb') as stream:
    mbr = stream.read(512)
parts = []
for i in range(4):
    entry = mbr[446 + i * 16:462 + i * 16]
    start, size = struct.unpack_from('<II', entry, 8)
    if entry[4] and size:
        parts.append((i + 1, start, start + size))
failed = False
for i, a_start, a_end in parts:
    for j, b_start, b_end in parts:
        if i < j and max(a_start, b_start) < min(a_end, b_end):
            print(f'FAIL: MBR partitions {i} and {j} OVERLAP at sectors '
                  f'{max(a_start, b_start)}..{min(a_end, b_end) - 1}')
            failed = True
if failed:
    print('DO NOT format or use the added data partition.')
    sys.exit(3)
print('No MBR partition overlap detected; RouterOS visibility still requires separate verification.')
PYMBR
echo 'Share the before/after sfdisk outputs and whether CHR visibly booted. Do not upload the image itself.'
