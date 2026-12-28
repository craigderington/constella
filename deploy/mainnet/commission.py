#!/usr/bin/env python3
"""Collect read-only prerequisites. Never issue an approval or modify operator records."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys

HOSTS = ('explorer.catasterism.xyz', 'relay2.catasterism.xyz')
RESERVE = 20 * 1024**3


def relay(external):
    records, gaps = {}, []
    for host in HOSTS:
        try:
            addresses = {ipaddress.ip_address(row[4][0]) for row in
                         socket.getaddrinfo(host, 7045, type=socket.SOCK_STREAM)}
        except socket.gaierror as exc:
            addresses = set()
            gaps.append(f'{host} DNS failed ({exc.errno})')
        if not any(a.version == 4 for a in addresses):
            gaps.append(f'{host} missing A record')
        if any(not a.is_global or a.is_multicast or getattr(a, 'ipv4_mapped', None)
               for a in addresses):
            gaps.append(f'{host} unsuitable address')
        records[host] = sorted(map(str, addresses))
    if set(records[HOSTS[0]]) & set(records[HOSTS[1]]):
        gaps.append('shared address')
    connected = []
    if external and not gaps:
        for host, addresses in records.items():
            for ip in addresses:
                try:
                    with socket.create_connection((ip, 7045), timeout=5):
                        connected.append(ip)
                except OSError:
                    gaps.append(f'{host} TCP 7045 failed on {ip}')
    return dict(dns=records, tcp_connected=connected, gaps=gaps)


def ton618(sensor, cap):
    gaps = []
    if (platform.node().split('.')[0].lower(), platform.system(), platform.machine()) != (
            'ton618', 'Linux', 'x86_64'):
        gaps.append('expected TON618 Linux x86_64')
    clock = subprocess.run(['timedatectl', 'show', '-p', 'NTPSynchronized', '--value'],
                           text=True, capture_output=True, timeout=5)
    if clock.returncode or clock.stdout.strip() != 'yes':
        gaps.append('clock synchronization unconfirmed')
    matches = [p.parent for p in Path('/sys/class/hwmon').glob('hwmon*/name')
               if p.read_text().strip() == sensor]
    reading = None
    if not sensor or len(matches) != 1:
        gaps.append('expected one matching CPU sensor')
    else:
        reading = int((matches[0] / 'temp1_input').read_text())
        if not 1000 <= reading < cap * 1000:
            gaps.append('invalid or hot sensor sample')
    return dict(sensor=sensor, sample_millidegrees=reading, cap_celsius=cap, gaps=gaps)


def reserve(path, additional_bytes, additional_inodes):
    fs = os.statvfs(path)
    remaining = fs.f_bavail * fs.f_frsize - additional_bytes
    inodes = fs.f_favail - additional_inodes
    total = fs.f_blocks * fs.f_frsize
    if min(total, fs.f_files, fs.f_frsize) <= 0 or min(additional_bytes, additional_inodes) < 0:
        raise ValueError('invalid filesystem totals or budget')
    gaps = []
    if remaining < RESERVE:
        gaps.append('below 20 GiB reserve')
    for unit, free, size in [('bytes', remaining, total), ('inodes', inodes, fs.f_files)]:
        for threshold, level in [(80, 'critical'), (70, 'capacity action'), (60, 'investigate')]:
            if 100 * (size - free) >= threshold * size:
                gaps.append(f'{unit} at least {threshold}% used: {level}')
                break
    return dict(remaining_bytes=remaining, remaining_inodes=inodes, total_bytes=total,
                total_inodes=fs.f_files, gaps=gaps)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest='action', required=True)
    actions.add_parser('relay').add_argument('--external', action='store_true',
        help='From a separate network only, connect to each resolved address on TCP 7045')
    miner = actions.add_parser('ton618')
    miner.add_argument('--sensor-name', required=True)
    miner.add_argument('--cap', type=int, default=80)
    disk = actions.add_parser('reserve')
    disk.add_argument('path', type=Path)
    disk.add_argument('--additional-bytes', required=True, type=int)
    disk.add_argument('--additional-inodes', required=True, type=int)
    args = cli.parse_args()
    try:
        if args.action == 'relay':
            report = relay(args.external)
        elif args.action == 'ton618':
            if not 40 <= args.cap <= 90:
                cli.error('expected cap between 40 and 90 Celsius')
            report = ton618(args.sensor_name, args.cap)
        else:
            report = reserve(args.path, args.additional_bytes, args.additional_inodes)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        report = dict(gaps=[str(exc)])
    print(json.dumps(dict(scope='diagnostic only', check=args.action, **report), indent=2))
    return int(bool(report['gaps']))


if __name__ == '__main__':
    sys.exit(main())
