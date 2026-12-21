#!/usr/bin/env python3
"""Inject basic static IPv4 and admin password into CHR RAW image partition 2.

Experimental: follows the upstream installer's /rw/autorun.scr approach.
Must run before the live disk overwrite, as root on the source Ubuntu.
"""
import argparse
import getpass
import ipaddress
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def network():
    routes = json.loads(run('ip', '-4', '-j', 'route', 'show', 'default', stdout=subprocess.PIPE, text=True).stdout)
    routes = [r for r in routes if r.get('gateway') and r.get('dev')]
    if len(routes) != 1:
        raise ValueError(f'expected exactly one IPv4 default route, found {len(routes)}')
    dev, gateway = routes[0]['dev'], ipaddress.IPv4Address(routes[0]['gateway'])
    records = json.loads(run('ip', '-4', '-j', 'addr', 'show', 'dev', dev, stdout=subprocess.PIPE, text=True).stdout)
    addresses = [ipaddress.IPv4Interface(f"{a['local']}/{a['prefixlen']}")
                 for r in records for a in r.get('addr_info', []) if a.get('family') == 'inet' and a.get('scope') == 'global']
    if len(addresses) != 1:
        raise ValueError(f'expected exactly one global IPv4 address on {dev}, found {len(addresses)}')
    return dev, addresses[0], gateway


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True, type=pathlib.Path)
    parser.add_argument('--network-only', action='store_true', help='show detected network without changing image')
    args = parser.parse_args()
    dev, address, gateway = network()
    print(f'Detected Linux NIC: {dev}; IPv4: {address}; gateway: {gateway}; CHR NIC: ether1')
    if args.network_only:
        return
    if os.geteuid() != 0:
        raise ValueError('run as root')
    password = getpass.getpass('Choose CHR admin password (12-64 letters/digits/._-): ')
    if not re.fullmatch(r'[A-Za-z0-9._-]{12,64}', password):
        raise ValueError('password must be 12-64 letters/digits/._-')
    if getpass.getpass('Repeat CHR admin password: ') != password:
        raise ValueError('passwords do not match')
    image = args.image.resolve(strict=True)
    with image.open('rb') as f:
        mbr = f.read(512)
    if len(mbr) != 512 or mbr[510:] != b'\x55\xaa':
        raise ValueError('image is not MBR')
    p2 = mbr[462:478]
    start, sectors = struct.unpack_from('<II', p2, 8)
    if not start or not sectors or (start + sectors) * 512 > image.stat().st_size:
        raise ValueError('invalid CHR partition 2')
    ipcmd = f'/ip address add address={address} interface=ether1'
    if gateway not in address.network:
        ipcmd += f' network={gateway}'
    autorun = ('/ip dhcp-client remove [find]\n'
               f'{ipcmd}\n'
               f'/ip route add dst-address=0.0.0.0/0 gateway={gateway}\n'
               f'/user set 0 name=admin password="{password}"\n'
               '/ip service set telnet disabled=yes\n'
               '/ip service set ftp disabled=yes\n'
               '/ip service set www disabled=yes\n'
               '/ip service set api disabled=yes\n'
               '/ip service set api-ssl disabled=yes\n'
               '/ip service set winbox disabled=yes\n'
               '/ip service set ssh disabled=no port=22\n'
               '/file remove [find name~"autorun"]\n').encode()
    options = f'loop,offset={start * 512},sizelimit={sectors * 512}'
    with tempfile.TemporaryDirectory(prefix='chr-mount-', dir='/dev/shm') as mountpoint:
        run('mount', '-o', options, str(image), mountpoint)
        try:
            rw = pathlib.Path(mountpoint) / 'rw'
            rw.mkdir(exist_ok=True)
            target = rw / 'autorun.scr'
            # The official image may contain a stock autorun.scr. We only
            # modify the RAM-built copy, never the downloaded source image.
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError('autorun.scr is not a regular file')
            if target.exists():
                print('Replacing existing autorun.scr in RAM image copy')
            with target.open('wb') as f:
                f.write(autorun)
                f.flush()
                os.fsync(f.fileno())
            run('sync')
        finally:
            run('umount', mountpoint)
        run('mount', '-o', 'ro,' + options, str(image), mountpoint)
        try:
            if (pathlib.Path(mountpoint) / 'rw' / 'autorun.scr').read_bytes() != autorun:
                raise ValueError('autorun verification failed')
        finally:
            run('umount', mountpoint)
    print('autorun.scr written and read-back verified. Password was not printed; keep it securely.')
    print('WARNING: network settings assume CHR ether1 corresponds to Linux ' + dev)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)
