# Experimental one-disk CHR layout

Based on the MIT-licensed [skurudo/mikrotik-chr-installer](https://github.com/skurudo/mikrotik-chr-installer). The original installer scripts are retained for reference; **do not run them on a production VPS**. They overwrite the entire boot disk.

`build-split-image.py` is a non-destructive first prototype. It accepts a **verified official MikroTik CHR raw `.img`** with exactly two MBR partitions and creates a new sparse disk image. The original CHR partitions remain at the start; partition 3 begins at 1 GiB by default and occupies the rest. No filesystem is created there. The 1 GiB reserve is for testing; `--chr-reserve-mib 512` is available but not yet shown sufficient for updates.

```sh
python3 build-split-image.py --chr-image chr-7.x.img --output test-chr-split.img --disk-mib 4096
```

This is **not a VPS installer**. Boot the output only on a disposable VM with serial/VNC console. Verify (1) CHR boots, (2) its own partition does not grow over partition 3, (3) RouterOS exposes partition 3 as usable container storage, (4) reboot and upgrade preserve both partitions. If any check fails, stop. Do not `dd` this image to a server. VM test and recovery procedure are pending.

No network settings, admin password, or autorun are injected. Do not expose an unconfigured CHR to the internet. This prototype does not assert that RouterOS can use a second partition of the boot disk for containers.

## Disposable VPS installer (destructive, experimental)

`install-split-chr.sh` builds the image and writes it to an **explicit whole disk**. Run it **only in provider Rescue mode**, where no partition of that disk is mounted or used as swap. It refuses mounted targets. Have provider VNC/serial console and a recovery snapshot. It uses the official CHR RAW image you supply; it does not fetch or verify its authenticity for you. It does not configure static IP, firewall, or administrator password. Do not boot into an exposed public network until you can secure RouterOS through the provider console.

```sh
# In Rescue mode on a disposable VPS, after obtaining the official CHR RAW .img:
sudo ./install-split-chr.sh --chr-image /root/chr.img --disk /dev/vda
# Review the preflight. If correct, repeat with --write:
sudo ./install-split-chr.sh --chr-image /root/chr.img --disk /dev/vda --write
```

The second command asks you to type the exact disk path before erasing. Substitute the actual whole disk from `lsblk`; **do not copy `/dev/vda` blindly**. Default CHR reserve is 1024 MiB. To experiment with 512 MiB, add `--chr-reserve-mib 512` to both commands; 512 MiB has not been validated for upgrades. The installer writes a complete disk image (including zeros across the data area), so it can take a long time and will destroy all previous data on the selected disk. `--write` is never implied.

**Important limitation:** this installer creates partition 3 but leaves it unformatted. There is no proof yet that RouterOS can access it as container storage or that CHR will not grow its own partition over it on first boot. If the test fails, restore the provider snapshot; do not use this on a working server.
