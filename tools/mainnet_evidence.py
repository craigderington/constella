#!/usr/bin/env python3
"""Prepare or check private January review records locally. No host or release actions."""
import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mainnet_release_check import ROOT, read, bootstrap_hosts, parse_json

# Empty entries explicitly mean unknown. This is an index into actual reports.
FIELDS = {
    'relay': 'paths',
    'fleet': 'miner payout_public_key duty_percent clock_synced held_reboot sensor_fresh sensor_loss_held stale_held hot_held payout_restored',
    'capacity': 'native_architectures mixed_load_seconds joint_services alternating_forks free_after_restore_bytes oom_events api_p95_ms api_p99_ms restart_agreement_s measured_s limits_s',
    'restore': 'backup_host restore_host source_checkpoint restored_checkpoint source_rows_sha256 restored_rows_sha256 all_accounts_match archive_a_lost archive_b_lost cold_history_verified',
    'alerts': 'raised_utc delivered_utc recovered_utc recovery_delivered_utc recipient_confirmed',
    'packet': 'native_kits_verified provenance_verified services_verified custody_verified advisory_reviewed rollback_rehearsed',
}
TIMINGS = ('cold_catch_up', 'warm_catch_up', 'snapshot_export', 'snapshot_import', 'blank_restore', 'deep_reorg')
HEX = re.compile('[a-f0-9]{64}')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def template(name, candidate):
    record = dict(chain_id=candidate['chain_id'], genesis_id=candidate['genesis_id'],
                  packet_sha256=None, operator=None, measured_utc=None, report_sha256=None)
    record.update(dict.fromkeys(FIELDS[name].split()))
    if name == 'relay':
        record['paths'] = [dict(endpoint=endpoint, failure_domain=None, public_ips=[], external_tcp=None,
                                blank_sync_alone=None, height=None, tip=None, ledger_sha256=None)
                           for endpoint in [*candidate['bootstrap'], None][:2]]
    if name == 'capacity':
        record.update(measured_s=dict.fromkeys(TIMINGS), limits_s=dict.fromkeys(TIMINGS))
    if name == 'fleet':
        record['miner'] = 'TON618'
    return record


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def stamp(value):
    require(isinstance(value, str) and value.endswith('Z'), 'timestamp must be UTC with Z')
    timestamp = datetime.fromisoformat(value)
    require(timestamp.tzinfo == timezone.utc and 'T' in value, 'expected UTC date and time')
    return timestamp


def pin(value):
    return isinstance(value, str) and HEX.fullmatch(value) and int(value, 16) != 0


def number(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def validate(name, record, candidate, packet, now):
    require(set(record) == set(template(name, candidate)), 'missing or unexpected fields')
    require(all(record[k] == candidate[k] for k in ('chain_id', 'genesis_id')), 'different network')
    require(pin(packet) and packet == record['packet_sha256'], 'missing or different packet digest')
    require(isinstance(record['operator'], str) and record['operator'].strip(), 'identify the operator')
    when = stamp(record['measured_utc'])
    require(when <= now, 'report timestamp is in the future')
    require(pin(record['report_sha256']), 'missing original report digest')
    if name == 'relay':
        paths = record['paths']
        require(isinstance(paths, list) and len(paths) == 2, 'need two paths')
        endpoints = [row['endpoint'] for row in paths]
        require(len(bootstrap_hosts(endpoints)) == 2 and set(endpoints) == set(candidate['bootstrap']),
                'both independent hosts must be in the reviewed manifest')
        addresses = []
        for row in paths:
            require(isinstance(row['failure_domain'], str) and row['failure_domain'].strip(), 'missing failure domain')
            require(row['external_tcp'] is True and row['blank_sync_alone'] is True, 'external reachability or sole-path sync missing')
            require(type(row['height']) is int and row['height'] >= 0 and pin(row['tip']) and pin(row['ledger_sha256']), 'incomplete checkpoint')
            if row['height'] == 0:
                require(row['tip'] == candidate['genesis_id'], 'wrong genesis tip')
            else:
                require(row['tip'] != candidate['genesis_id'], 'genesis at positive height')
            require(isinstance(row['public_ips'], list) and all(isinstance(ip, str) for ip in row['public_ips']),
                    'expected a list of public addresses')
            ips = {ipaddress.ip_address(ip) for ip in row['public_ips']}
            ips = {getattr(ip, 'ipv4_mapped', None) or ip for ip in ips}
            require(ips and all(ip.is_global and not ip.is_multicast for ip in ips), 'nonpublic or missing DNS results')
            addresses.append(ips)
        require(addresses[0].isdisjoint(addresses[1]) and
                len({r['failure_domain'].strip().lower() for r in paths}) == 2, 'shared public route or failure domain')
        require(all(paths[0][k] == paths[1][k] for k in ('height', 'tip', 'ledger_sha256')), 'relay disagreement')
    elif name == 'capacity':
        require(isinstance(record['native_architectures'], list) and set(record['native_architectures']) == {'amd64', 'arm64'}, 'both native architectures required')
        require(record['joint_services'] is True and record['alternating_forks'] is True, 'joint load and fork measurements required')
        require(number(record['mixed_load_seconds']) and record['mixed_load_seconds'] > 0, 'no load duration')
        require(type(record['free_after_restore_bytes']) is int and record['free_after_restore_bytes'] >= 20 * 2**30, 'below 20 GiB reserve')
        require(type(record['oom_events']) is int and record['oom_events'] == 0, 'missing or nonzero OOM count')
        p95, p99, restart = (record[k] for k in ('api_p95_ms', 'api_p99_ms', 'restart_agreement_s'))
        require(all(map(number, (p95, p99, restart))) and 0 < p95 <= p99 <= 2000 and 0 < restart <= 60, 'API or recovery budget failed')
        require(all(isinstance(record[k], dict) and set(record[k]) == set(TIMINGS)
                    for k in ('measured_s', 'limits_s')), 'incomplete timing fields')
        for key in TIMINGS:
            actual, limit = record['measured_s'][key], record['limits_s'][key]
            require(number(actual) and number(limit) and 0 < actual <= limit, 'missing or failed time budget: ' + key)
    elif name == 'alerts':
        times = [stamp(record[key]) for key in FIELDS[name].split()[:-1]]
        require(times == sorted(times) and times[-1] <= when and record['recipient_confirmed'] is True, 'delivery and recovery unconfirmed')
    elif name == 'restore':
        require(len({record[k].strip().lower() for k in ('backup_host', 'restore_host') if record[k].strip()}) == 2, 'restore must use a different host')
        for key in ('checkpoint', 'rows_sha256'):
            source = record['source_' + key]
            require(pin(source) and source == record['restored_' + key], 'restore differs: ' + key)
        require(all(record[k] is True for k in FIELDS[name].split()[6:]), 'restore or archive-loss evidence incomplete')
    elif name == 'fleet':
        require(record['miner'] == candidate['first_miner'] == 'TON618' and candidate['first_miner_public_relay'] is False, 'wrong first miner or role')
        require(pin(record['payout_public_key']) and candidate.get('first_miner_payout') == record['payout_public_key'], 'payout does not match reviewed public key')
        require(type(record['duty_percent']) is int and record['duty_percent'] == 25, 'wrong initial duty')
        require(all(record[k] is True for k in FIELDS[name].split()[3:]), 'held restart, clock, custody or sensor checks incomplete')
    else:
        require(all(record[k] is True for k in FIELDS[name].split()), 'packet review incomplete')


def check_record(directory, name, candidate, packet, now, *, expected=None):
    file = directory / (name + '.json')
    report = directory / (name + '.report')
    require(file.is_file() and not file.is_symlink() and file.stat().st_size < 65536, 'missing or unsafe record')
    data = file.read_bytes()
    if expected is not None:
        require(hashlib.sha256(data).hexdigest() == expected, 'changed operator record: ' + name)
    record = parse_json(data)
    validate(name, record, candidate, packet, now)
    require(report.is_file() and not report.is_symlink() and report.stat().st_size > 0 and
            digest(report) == record['report_sha256'], 'missing or different original report')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('init', 'check'))
    parser.add_argument('directory', type=Path)
    parser.add_argument('--packet-sha256')
    args = parser.parse_args()
    candidate = read(ROOT / 'release/mainnet-v7.json')
    os.umask(0o077)
    if args.action == 'init':
        args.directory.mkdir(mode=0o700)
        for name in FIELDS:
            with (args.directory / (name + '.json')).open('x') as f:
                json.dump(template(name, candidate), f, indent=2)
                f.write('\n')
        print('Created empty records only. No measurements or approvals.')
        return 0
    now = datetime.now(timezone.utc)
    failed = False
    for name in FIELDS:
        try:
            check_record(args.directory, name, candidate, args.packet_sha256, now)
            print(name, 'consistent, verify source and scope manually')
        except (TypeError, ValueError, AttributeError, OSError, KeyError, OverflowError) as exc:
            failed = True
            print(name, 'incomplete:', exc)
    print('Consistency only. Operator signature, freshness and production approval remain separate.')
    return int(failed)


if __name__ == '__main__':
    sys.exit(main())
