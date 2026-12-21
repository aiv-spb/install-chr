# Experimental one-disk CHR layout

Based on the MIT-licensed [skurudo/mikrotik-chr-installer](https://github.com/skurudo/mikrotik-chr-installer). The original installer scripts are retained for reference; **do not run them on a production VPS**. They overwrite the entire boot disk.

`build-split-image.py` is a non-destructive first prototype. It accepts a **verified official MikroTik CHR raw `.img`** with exactly two MBR partitions and creates a new sparse disk image. The original CHR partitions remain at the start; partition 3 begins at 1 GiB by default and occupies the rest. No filesystem is created there. The 1 GiB reserve is for testing; `--chr-reserve-mib 512` is available but not yet shown sufficient for updates.

```sh
python3 build-split-image.py --chr-image chr-7.x.img --output test-chr-split.img --disk-mib 4096
```

This is **not a VPS installer**. Boot the output only on a disposable VM with serial/VNC console. Verify (1) CHR boots, (2) its own partition does not grow over partition 3, (3) RouterOS exposes partition 3 as usable container storage, (4) reboot and upgrade preserve both partitions. If any check fails, stop. Do not `dd` this image to a server. VM test and recovery procedure are pending.

No network settings, admin password, or autorun are injected. Do not expose an unconfigured CHR to the internet. This prototype does not assert that RouterOS can use a second partition of the boot disk for containers.
