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


def ssh_peer():
    # OpenSSH sets these in the login session. Never infer the address from a
    # hostname or public IP service; a jump host/NAT may be the real peer.
    for key in ('SSH_CONNECTION', 'SSH_CLIENT'):
        fields = os.environ.get(key, '').split()
        if fields:
            try:
                return ipaddress.IPv4Address(fields[0])
            except ipaddress.AddressValueError:
                pass
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True, type=pathlib.Path)
    parser.add_argument('--network-only', action='store_true', help='show detected network without changing image')
    args = parser.parse_args()
    dev, address, gateway = network()
    print(f'Detected Linux NIC: {dev}; IPv4: {address}; gateway: {gateway}; CHR NIC: ether1')
    peer = ssh_peer()
    print(f'Detected SSH client for L777_admin: {peer}' if peer else
          'SSH client IP not detected; you must enter an admin IPv4 manually')
    if args.network_only:
        return
    if os.geteuid() != 0:
        raise ValueError('run as root')
    password = getpass.getpass('Choose CHR admin password (12-64 letters/digits/._-): ')
    if not re.fullmatch(r'[A-Za-z0-9._-]{12,64}', password):
        raise ValueError('password must be 12-64 letters/digits/._-')
    if getpass.getpass('Repeat CHR admin password: ') != password:
        raise ValueError('passwords do not match')
    raw_admin = getpass.getpass('Additional L777_admin IPs/domains (comma-separated, optional, input hidden): ')
    admin_entries = ([str(peer)] if peer else []) + [
        entry.strip() for entry in raw_admin.split(',') if entry.strip()
    ]
    admin_entries = list(dict.fromkeys(admin_entries))
    if not admin_entries:
        raise ValueError('at least one admin address is required')
    has_ipv4 = False
    for entry in admin_entries:
        try:
            ipaddress.IPv4Address(entry)
            has_ipv4 = True
            continue
        except ipaddress.AddressValueError:
            pass
        labels = entry.split('.')
        if len(entry) > 253 or len(labels) < 2 or not all(
            re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
            for label in labels
        ):
            raise ValueError('invalid admin IP/domain entry')
    if not has_ipv4:
        raise ValueError('include at least one literal IPv4 admin address')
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
    # Portable equivalent of the owner's RouterOS export. Do not copy the
    # opaque interface ID *4 from another router into a fresh CHR.
    commands = [
        '/ip dhcp-client remove [find]',
        '/interface bridge add name=bridge',
        '/interface ethernet set [find default-name=ether1] disable-running-check=no',
        '/interface list add name=WAN',
        '/interface list add name=LAN',
        '/interface list member add interface=ether1 list=WAN',
        '/interface list member add interface=bridge list=LAN',
        '/ip neighbor discovery-settings set discover-interface-list=!WAN',
        ipcmd,
        f'/ip route add dst-address=0.0.0.0/0 gateway={gateway}',
        '/ip dns set allow-remote-requests=yes servers=8.8.8.8,8.8.4.4',
        f'/user set 0 name=admin password="{password}"',
        '/ip service set telnet disabled=yes',
        '/ip service set ftp disabled=yes',
        '/ip service set www disabled=yes',
        '/ip service set api disabled=yes',
        '/ip service set api-ssl disabled=yes',
        '/ip service set winbox disabled=no',
        '/ip service set ssh disabled=no port=22',
    ]
    for item in admin_entries:
        commands.append(f'/ip firewall address-list add address={item} list=L777_admin')
    commands += [
        '/ip firewall filter add action=drop chain=input comment="defconf: drop invalid" connection-state=invalid',
        '/ip firewall filter add action=accept chain=input comment=winbox_add_list_L777 dst-port=8291,23,22 in-interface-list=WAN protocol=tcp src-address-list=L777_admin',
        '/ip firewall filter add action=drop chain=forward comment=Drop-Bruteforcers connection-state=new src-address-list=bruteforcer',
        '/ip firewall filter add action=drop chain=input comment=Drop-Bruteforcers connection-state=new src-address-list=bruteforcer',
        '/ip firewall filter add action=jump chain=input connection-state=new dst-port=5060,22,23,53,3389 in-interface-list=WAN jump-target=check-bruteforce protocol=udp',
        '/ip firewall filter add action=jump chain=input connection-state=new dst-port=5060,22,23,53,3389 in-interface-list=WAN jump-target=check-bruteforce protocol=tcp',
        '/ip firewall filter add action=add-src-to-address-list address-list=L1 address-list-timeout=15s chain=input comment=admin_list_L1 in-interface-list=WAN packet-size=428 protocol=icmp',
        '/ip firewall filter add action=add-src-to-address-list address-list=L2 address-list-timeout=15s chain=input comment=admin_list_L2 in-interface-list=WAN packet-size=528 protocol=icmp src-address-list=L1',
        '/ip firewall filter add action=add-src-to-address-list address-list=L777_admin address-list-timeout=30m chain=input comment=admin_list_L777_30m in-interface-list=WAN packet-size=805 protocol=icmp src-address-list=L2',
        '/ip firewall filter add action=accept chain=input comment="defconf: accept established,related,untracked" connection-state=established,related,untracked in-interface-list=WAN',
        '/ip firewall filter add action=accept chain=input comment="defconf: accept ICMP" protocol=icmp',
        '/ip firewall filter add action=drop chain=input comment="defconf: drop all not coming from LAN" in-interface-list=!LAN',
        '/ip firewall filter add action=drop chain=forward comment="defconf: drop invalid" connection-state=invalid',
        '/ip firewall filter add action=accept chain=forward comment="defconf: accept established,related, untracked" connection-state=established,related,untracked',
        '/ip firewall filter add action=drop chain=forward comment="defconf: drop all from WAN not DSTNATed" connection-nat-state=!dstnat connection-state=new in-interface-list=WAN',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-1 address-list-timeout=1m chain=check-bruteforce',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-2 address-list-timeout=1m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-1',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-3 address-list-timeout=1m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-2',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-4 address-list-timeout=15m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-3',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforce-stage-5 address-list-timeout=30m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-4',
        '/ip firewall filter add action=add-src-to-address-list address-list=bruteforcer address-list-timeout=14w2d30m chain=check-bruteforce in-interface-list=WAN src-address-list=bruteforce-stage-5',
        '/ip firewall nat add action=masquerade chain=srcnat out-interface-list=WAN',
        '/system clock set time-zone-name=Europe/Moscow',
        '/system ntp client set enabled=yes',
        '/system ntp client servers add address=time.apple.com',
        '/system ntp client servers add address=time.google.com',
        '/system package update set channel=long-term',
        '/file remove [find name~"autorun"]',
    ]
    autorun = ('\n'.join(commands) + '\n').encode()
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
