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

## Live Ubuntu installer (disposable BIOS VPS only)

`install-live-chr.sh` is a separate **high-risk experiment** for a test VPS booted from its own disk. The current OS and all its data will be destroyed. It requires a static BusyBox (`busybox-static` on Ubuntu), enough `/dev/shm`, an official CHR RAW image, and provider console/reinstall access. It does not work on UEFI. It stages a sparse image and a static writer in RAM, turns off swap, remounts filesystems read-only via SysRq, overwrites the boot disk, then reboots via SysRq. SSH will drop. A failed write may leave the VPS unbootable. It does **not** configure CHR networking or credentials and does not prove that partition 3 works for containers.

```sh
# Example only: verify the official MikroTik download and your actual disk first.
wget https://download.mikrotik.com/routeros/7.16.1/chr-7.16.1.img.zip
unzip chr-7.16.1.img.zip
sudo ./install-live-chr.sh --chr-image ./chr-7.16.1.img --disk /dev/vda
# Only after inspecting preflight and with provider console ready:
sudo ./install-live-chr.sh --chr-image ./chr-7.16.1.img --disk /dev/vda --write
```

The confirmation phrase is `LIVE ERASE /dev/vda` if that really is the target disk. A successful `dd` is not proof of a bootable CHR or usable container storage. Do not run this on a VPS whose data, availability, or network access matter. The original rescue installer remains the preferred route.

### Automatic network configuration in live mode

The live script now detects the single global IPv4 address and default gateway of the currently running Ubuntu interface. Before erasing it, the script injects `/rw/autorun.scr` into CHR partition 2, reads it back, and prompts privately for a CHR admin password. The script assumes that Ubuntu's uplink maps to CHR `ether1`; this cannot be proven before boot. No password is printed. SSH is enabled; Telnet, FTP, HTTP, API, API-SSL and WinBox are disabled. The autorun deletes itself after execution. Stop if multiple default routes or IPv4 addresses exist. Provider console remains essential if CHR does not run autorun or its interface numbering differs.

If an earlier installation attempt is waiting at the `LIVE ERASE` prompt, **cancel it** and update the checkout before retrying. Do not write an image built by the old version without network configuration.

The official CHR image may already contain `autorun.scr`. The helper replaces it **only in the temporary RAM-built image**, after rejecting symlinks/non-regular files; the downloaded source image is unchanged.

The current SSH client's IPv4 address is read from OpenSSH's `SSH_CONNECTION` (or `SSH_CLIENT`) environment and added to `L777_admin` automatically. Check the detected address in preflight; behind a jump host/NAT this may be the jump/NAT address. The password prompt is hidden; a separate visible prompt accepts optional extra admin IPs/domains. If no IPv4 SSH peer is available, a literal admin IPv4 must be entered before writing. No private addresses are hard-coded into this public repository.
