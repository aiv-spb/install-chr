# Test result — split-disk layout failed

On 2026-12-21, a disposable BIOS-mode 25 GiB VPS was installed with official CHR 7.16.1 (128 MiB RAW), a proposed 1 GiB CHR reserve, and an MBR partition 3 occupying the rest. RouterOS booted, but `/system resource print` reported `total-hdd-space: 24.8GiB`; `/disk print detail` listed no separate data disk. We have **not** verified the on-disk MBR after boot, so the exact mechanism is unknown. This layout did not give the requested separate container volume. **Do not retry it on another server.** Both installer scripts now refuse `--write`.

The `build-split-image.py` output is retained only for offline examination. The next investigation is read-only inspection of the resulting partition table from a provider rescue environment, followed by checking MikroTik's documented CHR storage/container behavior. An alternative may be to use a directory on CHR's internal filesystem for containers rather than a separate partition, but this has not been verified. No storage redesign or new destructive test should proceed until those facts are established.

Based on the MIT-licensed [skurudo/mikrotik-chr-installer](https://github.com/skurudo/mikrotik-chr-installer); upstream scripts retained for reference and should not be run on a working VPS.
