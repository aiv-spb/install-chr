# Test result — split-disk layout failed

On 2026-12-21, a disposable BIOS-mode 25 GiB VPS was installed with official CHR 7.16.1 (128 MiB RAW), a proposed 1 GiB CHR reserve, and an MBR partition 3 occupying the rest. RouterOS booted, but `/system resource print` reported `total-hdd-space: 24.8GiB`; `/disk print detail` listed no separate data disk. We have **not** verified the on-disk MBR after boot, so the exact mechanism is unknown. This layout did not give the requested separate container volume. **Do not retry it on another server.** Both installer scripts now refuse `--write`.

The `build-split-image.py` output is retained only for offline examination. The next investigation is read-only inspection of the resulting partition table from a provider rescue environment, followed by checking MikroTik's documented CHR storage/container behavior. An alternative may be to use a directory on CHR's internal filesystem for containers rather than a separate partition, but this has not been verified. No storage redesign or new destructive test should proceed until those facts are established.

Based on the MIT-licensed [skurudo/mikrotik-chr-installer](https://github.com/skurudo/mikrotik-chr-installer); upstream scripts retained for reference and should not be run on a working VPS.

## Offline QEMU reproduction from Ubuntu

After reinstalling Ubuntu, the old CHR partition table is gone. `test-qemu-layout.sh` recreates a *new file* image, boots it under QEMU/TCG with no network, then saves `sfdisk --dump` before and after the first boot. It never writes `/dev/vda`. QEMU is not identical to the provider hypervisor, and an empty serial console does not prove CHR booted; inspect the before/after dumps and boot evidence together.

```sh
sudo apt-get install -y qemu-system-x86 util-linux
./test-qemu-layout.sh --chr-image ./chr-7.16.1.img --output /root/chr-test.img --disk-mib 4096 --seconds 240
cat /root/chr-test.img.before.sfdisk
cat /root/chr-test.img.after.sfdisk
```

The output path must not already exist. The 4 GiB image is sparse but QEMU/CHR will allocate some disk blocks. This is diagnostic only; `--write` remains disabled in both VPS installers.

### Offline QEMU observation (2026-12-21)

For a 4 GiB test image, the user supplied identical `sfdisk --dump` output before and after the QEMU run: partition 1 starts at sector 34 (65536 sectors), partition 2 at 65570 (192478 sectors), and partition 3 at 2097152 (6291456 sectors). **The MBR did not change in this file.** The QEMU exit/boot output was not supplied yet, so a successful guest boot is not established by this observation. Do not claim that CHR deleted partition 3 or expanded partition 2 in the MBR; why RouterOS reported ~24.8 GiB internal space and an empty `/disk print` remains unresolved.
