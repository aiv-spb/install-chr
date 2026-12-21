# Confirmed failure: CHR auto-expands over added partition

**Do not install or format this split layout.** On 2026-12-21, a controlled QEMU test with official CHR 7.16.1 and a 4 GiB sparse image proved that CHR grows its second MBR partition over the proposed third partition during first boot. The guest reached the MikroTik 7.16.1 login prompt, and the image hash changed.

| MBR partition | Before boot (start, size sectors) | After boot (start, size sectors) |
| --- | --- | --- |
| 1 | 34, 65536 | unchanged |
| 2 (CHR) | 65570, 192478 | 65570, **8318942** |
| 3 (proposed data) | 2097152, 6291456 | unchanged |

After boot, partition 2 extends to sector **8384511**, overlapping partition 3 from sector **2097152** through **8384511**. Formatting partition 3 would damage CHR data. The earlier headless QEMU test left the image unchanged and did not prove boot; the later curses/VGA test did, resolving that uncertainty. On the disposable 25 GiB VPS, RouterOS reported ~24.8 GiB internal storage and no separate disk in `/disk print detail`, consistent with the reproduced auto-expansion.

Both VPS installers refuse `--write`. `build-split-image.py` remains for offline research only. `test-qemu-layout.sh` detects and reports an MBR overlap after the guest boots. Do not retry this approach on another VPS. A different approach (for example, putting container directories on CHR's internal filesystem) requires separate verification; it is **not** established by this test.

The repository retains the MIT-licensed [skurudo/mikrotik-chr-installer](https://github.com/skurudo/mikrotik-chr-installer) as reference. Its original installer scripts overwrite the whole system disk; do not run them on a working server.

## Next hypothesis: first boot before adding partition 3 (NOT YET TESTED)

The failed layout added partition 3 **before** CHR's first boot. A controlled alternative is to boot official CHR once with a 1 GiB virtual disk, allow its expansion to finish, shut it down, then enlarge the file to 4 GiB and add partition 3. A second boot must prove that CHR does **not** expand partition 2 again. Until that is shown, this is only a hypothesis; VPS `--write` remains blocked.

All steps use files on Ubuntu, not `/dev/vda`. Stop any other QEMU guest first to leave enough RAM. Phase 1:

```sh
test ! -e /root/chr-stage1-1g.img && cp /root/install-chr/chr-7.16.1.img /root/chr-stage1-1g.img && truncate -s 1G /root/chr-stage1-1g.img
TERM=xterm timeout 240 qemu-system-x86_64 -accel tcg -cpu max -m 512 -smp 1 -display curses -monitor none -serial none -net none -boot c -drive file=/root/chr-stage1-1g.img,format=raw,if=virtio,cache=writethrough
sfdisk --dump /root/chr-stage1-1g.img
```

Only after verifying CHR reached the login prompt and partition 2 expanded to **within** the 1 GiB image should phase 2 be prepared with `build-split-image.py --chr-image /root/chr-stage1-1g.img --output /root/chr-stage2-4g.img --disk-mib 4096 --chr-reserve-mib 1024`. Boot phase 2 in QEMU and inspect MBR overlap before considering any VPS installation. Do not format partition 3 until overlap and RouterOS access are both checked.
