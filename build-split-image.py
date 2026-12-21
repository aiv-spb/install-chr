#!/usr/bin/env python3
"""Experimental CHR disk-image builder. Never writes a block device.

Uses an official CHR RAW image as a base, leaves the first 1 GiB for CHR,
and creates a third MBR partition in the remaining space. This only tests
partition visibility; RouterOS container support is NOT established.
"""
import argparse
import os
import shutil
import struct
import sys
from pathlib import Path

SECTOR = 512
MIB = 1024 * 1024
GIB = 1024 * MIB


def size_mib(value):
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError('size must be an integer MiB count') from exc
    if number < 1:
        raise argparse.ArgumentTypeError('size must be positive')
    return number


def partition(mbr, index):
    raw = mbr[446 + index * 16:446 + (index + 1) * 16]
    return {'type': raw[4], 'start': struct.unpack_from('<I', raw, 8)[0],
            'sectors': struct.unpack_from('<I', raw, 12)[0], 'raw': raw}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chr-image', required=True, type=Path, help='official CHR .img (not ZIP)')
    parser.add_argument('--output', required=True, type=Path, help='new disk image file')
    parser.add_argument('--disk-mib', required=True, type=size_mib, help='virtual disk size, at least 2048 MiB')
    parser.add_argument('--chr-reserve-mib', type=size_mib, default=1024,
                        help='start of container-data partition; default 1024 MiB')
    args = parser.parse_args()
    source = args.chr_image.resolve(strict=True)
    output = args.output.resolve()
    if not source.is_file() or not source.stat().st_size:
        parser.error('CHR image must be a non-empty regular file')
    if source == output or output.exists():
        parser.error('output must be a NEW file, different from source')
    if args.chr_reserve_mib < 512 or args.disk_mib < args.chr_reserve_mib + 1024:
        parser.error('reserve must be >=512 MiB and data area >=1024 MiB')
    total_bytes = args.disk_mib * MIB
    if total_bytes > (2**32 - 1) * SECTOR:
        parser.error('MBR supports at most ~2 TiB; GPT is not implemented')
    with source.open('rb') as stream:
        mbr = stream.read(SECTOR)
    if len(mbr) != SECTOR or mbr[510:512] != b'\x55\xaa':
        parser.error('source lacks a valid MBR signature')
    parts = [partition(mbr, i) for i in range(4)]
    if parts[0]['sectors'] == 0 or parts[1]['sectors'] == 0:
        parser.error('expected two CHR MBR partitions')
    if parts[2]['sectors'] or parts[3]['sectors'] or any(p['type'] == 0xee for p in parts):
        parser.error('only two-partition non-GPT MBR images are supported')
    reserve_lba = args.chr_reserve_mib * MIB // SECTOR
    image_lba = (source.stat().st_size + SECTOR - 1) // SECTOR
    occupied_end = max(p['start'] + p['sectors'] for p in parts[:2])
    if max(image_lba, occupied_end) > reserve_lba:
        parser.error('CHR image exceeds reserved area')
    total_lba = total_bytes // SECTOR
    remaining = total_lba - reserve_lba
    # Fixed CHS values are placeholders; modern boot loaders use LBA fields.
    entry = bytes([0, 0xfe, 0xff, 0xff, 0x83, 0xfe, 0xff, 0xff]) + struct.pack('<II', reserve_lba, remaining)
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with source.open('rb') as src, output.open('xb') as dst:
            shutil.copyfileobj(src, dst, 4 * MIB)
            dst.truncate(total_bytes)
            dst.seek(446 + 2 * 16)
            dst.write(entry)
            dst.flush()
            os.fsync(dst.fileno())
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    with output.open('rb') as stream:
        check = stream.read(SECTOR)
    third = partition(check, 2)
    if third['start'] != reserve_lba or third['sectors'] != remaining or output.stat().st_size != total_bytes:
        output.unlink(missing_ok=True)
        raise RuntimeError('output validation failed')
    print(f'Created: {output}')
    print(f'CHR image retained in first {args.chr_reserve_mib} MiB; partition 3: {remaining * SECTOR // MIB} MiB (unformatted)')
    print('EXPERIMENTAL: boot in a disposable VM and verify RouterOS sees partition 3 before use on a VPS.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)
