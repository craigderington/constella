#!/usr/bin/env python3
"""Hold/release a separately commissioned physical mainnet miner. Never cloud."""
import argparse
import calendar
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PROJECT = 'constella-mainnet-v5-miner'  # Emergency hold for existing v5 projects.
REVIEW_PROJECT = 'constella-mainnet-v7-miner'
REVIEW_CHAIN = '9f2becd0017a600e'
REVIEW_GENESIS = '49779ddff252a324863f0e86833ce54338eff8dfb8c727d75db5e914df9a8787'
# No reviewed release manifest exists yet. Never trust a pin supplied by that manifest.
QUALIFIED_MANIFEST_SHA256 = None
DOCKER = ['docker', '--host', 'unix:///var/run/docker.sock']
LAUNCH_TARGET_UTC = 1798761600  # 2027-01-01T00:00:00Z
# Operational floor for Craig's fleet. Never change the protocol timestamp
# to reschedule local mining. The hold action remains available at all times.
MINING_NOT_BEFORE_UTC = 1798779600  # 2027-01-01T00:00:00-05:00


def require(ok, message):
    if not ok: raise ValueError(message)


def unique_fields(items):
    fields = dict(items)
    require(len(fields) == len(items), 'duplicate JSON field')
    return fields


def check_release_identity(network):
    """One launch time, bound to the new profile. Never release a retained v5 image."""
    require(type(network.get('genesis_time')) is int and
            network.get('genesis_time') == LAUNCH_TARGET_UTC, 'wrong genesis time for January target')
    require(network.get('network') == 'mainnet-v7' and network.get('protocol_version') == 7 and
            network.get('chain_id') == REVIEW_CHAIN and network.get('genesis_id') == REVIEW_GENESIS,
            'wrong profile; requalify after any identity change')
    require(network.get('activation') == 'network_wide_earliest_start' and
            all(type(network.get(k)) is int and network[k] == LAUNCH_TARGET_UTC
                for k in ('minimum_share_time', 'minimum_live_arrival_time')),
            'network-wide earliest-start rule required')


def genesis_reached(network, now):
    start = network.get('genesis_time')
    return type(start) is int and 0 < start <= now.timestamp()


def release_time_reached(network, now):
    return (now.utcoffset() is not None and genesis_reached(network, now) and
            now.timestamp() >= MINING_NOT_BEFORE_UTC)


def release_window(args, network, manifest):
    """Use the authenticated decision object, never a second read of its window."""
    require(args.packet_dir and args.records and args.allowed_signers,
            'release needs the reviewed packet, private records and independent signer list')
    require(not args.allowed_signers.resolve().is_relative_to(args.packet_dir.resolve()),
            'signer trust cannot come from the packet')
    # Import only for release. Emergency hold must work without the verifier.
    if not sys.path or sys.path[0] != str(ROOT / 'tools'):
        sys.path.insert(0, str(ROOT / 'tools'))
    import mainnet_packet as packet
    import mainnet_release_check as check
    roadmap = check.read(ROOT / 'release/storage-roadmap.json')
    inspected = packet.inspect(args.packet_dir, network, ROOT)
    decision = packet.verify_decision(ROOT, network, roadmap, inspected, args.records,
                                      args.allowed_signers, dt.datetime.now(dt.timezone.utc))
    require(isinstance(decision, dict) and
            decision['manifest_sha256'] == hashlib.sha256(manifest).hexdigest(),
            'signed decision does not cover the selected miner manifest')
    blockers = []
    check.assess(network, roadmap, check.profiles(ROOT, current=True), blockers, decision_verified=True)
    require(not blockers, 'release assessment failed: ' + ', '.join(blockers))
    # The helper has a whole-second clock. Round inward so every permitted
    # second lies entirely inside the signed window, even for subsecond bounds.
    def stamp(name):
        value = decision[name]
        # fromisoformat silently truncates digits beyond microseconds.
        require(isinstance(value, str) and
                re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,6})?Z', value),
                'expected an exact UTC decision timestamp with at most microsecond precision')
        return packet.evidence.stamp(value)
    lower = max(stamp('decided_utc'), stamp('window_start_utc'))
    upper = stamp('window_end_utc')
    start = max(network['genesis_time'], MINING_NOT_BEFORE_UTC,
                calendar.timegm(lower.utctimetuple()) + bool(lower.microsecond))
    end = calendar.timegm(upper.utctimetuple())
    require_window(start, end, dt.datetime.now(dt.timezone.utc))
    return decision, start, end


def require_window(start, end, now):
    require(now.utcoffset() is not None and start <= now.timestamp() < end,
            'outside signed mining window; stays held')


def helper_time_guard(start, end):
    # Recheck inside the helper after process startup, immediately before ln.
    return ('now=$(date +%s); test "$now" -ge ' + str(start) +
            '; test "$now" -lt ' + str(end) + '; ')


def check_first_miner(network, hostname, payout):
    """Independent operator checks still bind the physical host to its payout key."""
    require(network.get('first_miner') == 'TON618' and
            network.get('first_miner_public_relay') is False and
            hostname.split('.', 1)[0].lower() == 'ton618',
            'genesis bootstrap is reserved for TON618, mining only')
    require(isinstance(payout, str) and re.fullmatch(r'[a-f0-9]{64}', payout) and
            int(payout, 16) and network.get('first_miner_payout') == payout,
            'missing or different commissioned TON618 payout key')


def qualified_pair(network, hostname, node, helper):
    """Match the running pair to the independently pinned manifest, even after genesis."""
    host = hostname.split('.', 1)[0].upper()
    miners = network.get('qualified_miners')
    require(isinstance(miners, dict) and host and isinstance(miners.get(host), dict),
            'no qualified miner record for this host')
    record = miners[host]
    env = dict(entry.split('=', 1) for entry in node['Config']['Env'])
    sensor = dict(entry.split('=', 1) for entry in helper['Config']['Env'])['SENSOR_NAME']
    payout = env['CONSTELLA_ADDR']
    require(re.fullmatch('[0-9a-f]{64}', payout) and int(payout, 16) and
            record.get('payout_public_key') == payout and
            record.get('node_image') == node['Image'] and
            record.get('temperature_image') == helper['Image'] and
            record.get('sensor_name') == sensor and
            type(record.get('cap_celsius')) is int and 40 <= record['cap_celsius'] <= 90 and
            str(record['cap_celsius']) == env['CONSTELLA_TEMP_MAX'],
            'unqualified payout, image, sensor or temperature limit')
    if host == 'TON618':
        check_first_miner(network, hostname, payout)
    digest = record.get('checkpoint_sha256')
    require(isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest) and int(digest, 16),
            'missing qualified checkpoint client digest')
    return digest


def read_checkpoint(path, expected_digest, payout):
    # Linux only. A path replacement after hashing must not select a different executable.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as client:
        require(stat.S_ISREG(os.fstat(client.fileno()).st_mode) and
                hashlib.file_digest(client, 'sha256').hexdigest() == expected_digest,
                'wrong checkpoint client')
        fd = client.fileno()
        result = subprocess.check_output([f'/proc/self/fd/{fd}', '127.0.0.1:7045', payout],
                                         pass_fds=(fd,), timeout=45)
    return json.loads(result, object_pairs_hook=unique_fields)


def checkpoint_ok(public, local, network, now, genesis=False):
    try:
        if not genesis_reached(network, now): return False
        meta = public['meta']
        if meta['network'] != 'mainnet' or meta['chain_id'] != network['chain_id'] or local['chain_id'] != network['chain_id']: return False
        if meta['peer'] != 'true' or meta['check'] != 'ok': return False
        if meta['check_count'] != meta['check_total'] or meta['check_height'] != meta['height']: return False
        for key in ('updated_at', 'check_at'):
            age = (now - dt.datetime.fromisoformat(meta[key].replace('Z', '+00:00'))).total_seconds()
            if not 0 <= age < 90: return False
        if type(local['height']) is not int or local['height'] < 0: return False
        if meta['height'] != str(local['height']) or meta['tip'] != local['tip']: return False
        if not re.fullmatch(r'[a-f0-9]{64}', local['tip']) or not int(local['tip'], 16): return False
        if not local['accounts'] or not all(
                re.fullmatch(r'0|[1-9][0-9]{0,19}', row[k]) and int(row[k]) < 2**64
                for row in local['accounts'].values() for k in ('amount', 'nonce', 'next')): return False
        if local['height'] == 0:
            return (genesis and local['tip'] == network['genesis_id'] and
                    all(meta[k] == '0' for k in ('check_height', 'check_count', 'check_total',
                                                'escrow', 'txs', 'sci_paid', 'sci_claims', 'blocks')) and
                    all(row[k] == '0' for row in local['accounts'].values() for k in ('amount', 'nonce', 'next')))
        return (not genesis and local['tip'] != network['genesis_id'] and
                bool(re.fullmatch(r'[1-9][0-9]*', meta['check_count'])))
    except (AttributeError, KeyError, ValueError, TypeError):
        return False


def check_commissioning(config, network, node, helper):
    """Release only the reviewed Linux pair. Emergency hold stays independent."""
    project = REVIEW_PROJECT if network.get('network') == 'mainnet-v7' else PROJECT
    thermal = project + '-thermal'
    expected_mounts = {
        'node': {('/data', project + '-data', True), ('/thermal', thermal, False)},
        'temperature': {('/thermal', thermal, True)},
    }
    for service, container in [('node', node), ('temperature', helper)]:
        spec = config['services'][service]
        labels = container['Config']['Labels']
        require(labels.get('com.docker.compose.project') == project and
                labels.get('com.docker.compose.service') == service, 'wrong project or service')
        require(container['State']['Running'] and not any(container['State'].get(k) for k in ('Paused', 'Restarting', 'OOMKilled')) and
                re.fullmatch(r'sha256:[a-f0-9]{64}', spec['image']) and
                container['Image'] == spec['image'], 'unhealthy or unexpected ' + service + ' image')
        host = container['HostConfig']
        require(host['Memory'] == int(spec['mem_limit']) and host['MemorySwap'] == host['Memory'] and
                host['NanoCpus'] == int(float(spec['cpus']) * 1e9) and
                host['ReadonlyRootfs'], 'unexpected resource limits or writable root on ' + service)
        env = dict(s.split('=', 1) for s in container['Config']['Env'])
        require(spec['environment'].items() <= env.items(), service + ' differs from rendered Compose environment')
        mounts = {(m['Destination'], m.get('Name'), m['RW']) for m in container['Mounts']
                  if m['Type'] == 'volume'}
        require(mounts == expected_mounts[service] and
                all(m['Type'] == 'volume' or (m['Type'] == 'tmpfs' and m['Destination'] == '/tmp')
                    for m in container['Mounts']), 'wrong mainnet data or thermal mounts')
        if service == 'temperature':
            if project == REVIEW_PROJECT:
                require(container['Config'].get('Entrypoint') == spec['entrypoint'] and
                        container['State'].get('Health', {}).get('Status') == 'healthy',
                        'v7 helper must initialize the mining hold before sampling')
            require(host['NetworkMode'] == 'none' and
                    env.get('SENSOR_NAME') and 'SOURCE_FILE' not in env and 'THERMAL_OUTPUT' not in env,
                    'expected isolated native Linux hwmon helper')
            continue
        if project == REVIEW_PROJECT:
            require(labels.get('org.constella.profile') == 'mainnet-v7' and
                    labels.get('org.constella.role') == 'miner' and
                    labels.get('org.constella.chain') == network['chain_id'] and
                    labels.get('org.constella.release-approved') == 'true',
                    'expected explicit v7 release labels on the qualified miner')
        require(labels.get('org.constella.release-approved') in (None, 'true') and
                not labels.get('org.constella.profile', '').endswith('-candidate'), 'candidate node image')
        require(labels.get('org.constella.chain') in (None, network['chain_id']) and
                env.get('CONSTELLA_REINDEX', '0') == '0', 'wrong chain label or reindexing node')
        require(host['RestartPolicy']['Name'] == 'no', 'disable automatic mining restart')
        require(env['CONSTELLA_DUTY'] == '25' and env['CONSTELLA_THREADS'] == '2' and
                env['CONSTELLA_BATTERY_PAUSE'] == '1', 'expected initial 25% duty, two workers and battery pause')
        require(env['CONSTELLA_PRIVATE_NET'] == '0' and not env.get('CONSTELLA_ADVERTISE') and
                set(env['CONSTELLA_PEERS'].split(',')) == set(network['bootstrap']),
                'expected approved mainnet peers')
        bindings = {k: v for k, v in node['NetworkSettings']['Ports'].items() if v}
        require(bindings == {'7045/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '7045'}]},
                'expected only loopback P2P binding')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['hold', 'release'])
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--expected-image', required=True)
    parser.add_argument('--checkpoint-client', type=Path)
    parser.add_argument('--explorer')
    parser.add_argument('--genesis-bootstrap', action='store_true')
    parser.add_argument('--receipt', type=Path)
    parser.add_argument('--packet-dir', type=Path, help='release only, unpacked reviewed packet')
    parser.add_argument('--records', type=Path, help='release only, signed decision and original reports')
    parser.add_argument('--allowed-signers', type=Path, help='release only, independent public signer list')
    args = parser.parse_args()
    manifest = args.manifest.read_bytes()
    network = json.loads(manifest, object_pairs_hook=unique_fields)
    legacy = network.get('network') == 'mainnet-v5' and network.get('chain_id') == 'c3a06d881699acdf'
    require(legacy or (network.get('network') == 'mainnet-v7' and network.get('chain_id') == REVIEW_CHAIN),
            'wrong profile; requalify after any identity change')
    project = PROJECT if legacy else REVIEW_PROJECT
    template = 'compose.miner.yml' if legacy else 'compose.miner-v7.yml'
    require(re.fullmatch(r'sha256:[a-f0-9]{64}', args.expected_image), 'pin the full qualified image ID')
    if args.action == 'release':
        require(network['mainnet_approved'] is True and network['network_frozen'] is True, 'mainnet is not approved/frozen; mining stays held')
        require(network.get('launch_hold') is False, 'mainnet launch hold remains in effect')
        check_release_identity(network)
        require(network.get('status') == 'approved' and network.get('qa_only', False) is False,
                'only the final approved release is eligible')
        require(hashlib.sha256(manifest).hexdigest() == QUALIFIED_MANIFEST_SHA256,
                'manifest has no independently qualified packet pin')
        require(release_time_reached(network, dt.datetime.now(dt.timezone.utc)),
                'genesis or operator mining time missing or not reached')
        require(args.checkpoint_client and args.explorer and args.receipt, 'release needs matching client, approved Explorer and a new receipt path')
        require(args.explorer.startswith('https://') and args.explorer.rstrip('/') == network['explorer'].rstrip('/'),
                'use the approved HTTPS mainnet Explorer')
        require(not args.receipt.exists(), 'never overwrite release evidence')
        require(not any(k.startswith('MAINNET_') for k in os.environ),
                'clear inherited MAINNET_ variables so they cannot override the miner env file')
        decision, start, end = release_window(args, network, manifest)
    compose = DOCKER + ['compose', '--env-file', str(args.env_file.resolve()), '-p', project,
                        '-f', str(ROOT / 'deploy/mainnet' / template)]
    def run(command):
        return subprocess.check_output(command, text=True, timeout=45).strip()
    def cp(*command): return run(compose + list(command))
    config = json.loads(cp('config', '--format', 'json'))
    require(set(config['services']) == {'node', 'temperature'}, 'never operate a cloud or database stack')
    def inspect():
        identifier = cp('ps', '-q', 'node')
        require(identifier and '\n' not in identifier, 'one running physical miner required')
        node = json.loads(run(DOCKER + ['inspect', identifier]))[0]
        env = dict(s.split('=', 1) for s in node['Config']['Env'])
        require(node['Config']['Labels'].get('com.docker.compose.project') == project, 'wrong miner project')
        require(node['Image'] == args.expected_image and node['State']['Running'] and not node['State']['OOMKilled'], 'wrong image or unhealthy miner')
        require(env.get('CONSTELLA_MINE') == '1' and env.get('CONSTELLA_TEMP_FILE') == '/thermal/mining_cpu_millidegrees', 'expected a held physical miner')
        require(re.fullmatch(r'[a-f0-9]{64}', env.get('CONSTELLA_ADDR', '')), 'invalid payout key')
        return node, env
    node, env = inspect()
    if args.action == 'hold':
        cp('exec', '-T', 'temperature', 'rm', '-f', '/thermal/mining_cpu_millidegrees')
        print('Mainnet mining held; validation continues.'); return
    def inspect_helper():
        identifier = cp('ps', '-q', 'temperature')
        require(identifier and '\n' not in identifier, 'one running temperature helper required')
        return json.loads(run(DOCKER + ['inspect', identifier]))[0]
    helper = inspect_helper()
    check_commissioning(config, network, node, helper)
    digest = qualified_pair(network, os.uname().nodename, node, helper)
    if args.genesis_bootstrap:
        check_first_miner(network, os.uname().nodename, env['CONSTELLA_ADDR'])
    helper_exec = DOCKER + ['exec', helper['Id'], 'sh']
    run(helper_exec + ['-ec', 'test ! -e /thermal/mining_cpu_millidegrees; test ! -L /thermal/mining_cpu_millidegrees'])
    local = read_checkpoint(args.checkpoint_client, digest, env['CONSTELLA_ADDR'])
    require(set(local['accounts']) == {env['CONSTELLA_ADDR']}, 'checkpoint missing the requested payout key')
    request = urllib.request.Request(args.explorer.rstrip('/') + '/api/stats', headers={'Cache-Control':'no-cache'})
    with urllib.request.urlopen(request, timeout=15) as response:
        require(response.geturl() == request.full_url, 'unexpected Explorer redirect')
        require(response.headers.get_all('X-Constella-Chain-ID') == [network['chain_id']] and
                response.headers.get_all('X-Constella-Genesis') == [network['genesis_id']],
                'unexpected Explorer deployment identity')
        public = json.load(response, object_pairs_hook=unique_fields)
    require(checkpoint_ok(public, local, network, dt.datetime.now(dt.timezone.utc), args.genesis_bootstrap), 'no fresh matching full checkpoint; stays held')
    again, current_env = inspect()
    current_helper = inspect_helper()
    check_commissioning(config, network, again, current_helper)
    require(qualified_pair(network, os.uname().nodename, again, current_helper) == digest,
            'qualified miner changed during check')
    if args.genesis_bootstrap:
        check_first_miner(network, os.uname().nodename, current_env['CONSTELLA_ADDR'])
    require((current_helper['Id'], current_helper['State']['StartedAt']) == (helper['Id'], helper['State']['StartedAt']),
            'helper changed during check; stays held')
    require((again['Id'], again['Image'], again['State']['StartedAt'], current_env) == (node['Id'], node['Image'], node['State']['StartedAt'], env), 'miner changed during check; stays held')
    cap = int(env['CONSTELLA_TEMP_MAX']) * 1000
    require(40000 <= cap <= 90000, 'invalid temperature cap')
    # Genuine helper output only. No bypass or sensor generation occurs here.
    script = ('test ! -e /thermal/mining_cpu_millidegrees; test ! -L /thermal/mining_cpu_millidegrees; '
              'test -f /thermal/cpu_millidegrees; test ! -L /thermal/cpu_millidegrees; '
              'value=$(cat /thermal/cpu_millidegrees); case "$value" in ""|*[!0-9]*) exit 1;; esac; '
              'age=$(( $(date +%s) - $(stat -c %Y /thermal/cpu_millidegrees) )); '
              'test "$age" -ge 0; test "$age" -le 3; test "$value" -ge 1000; test "$value" -lt ' + str(cap) + '; '
              + helper_time_guard(start, end) +
              'ln -s cpu_millidegrees /thermal/mining_cpu_millidegrees')
    os.umask(0o077)
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    # Prepare durable evidence BEFORE the side effect; retain it after failures.
    with args.receipt.open('x') as stream:
        json.dump({'at': dt.datetime.now(dt.timezone.utc).isoformat(), 'container': node['Id'], 'image': node['Image'],
                   'helper': helper['Id'], 'helper_image': helper['Image'], 'genesis_bootstrap': args.genesis_bootstrap,
                   'checkpoint': local, 'checkpoint_sha256': digest,
                   'mining_not_before_utc': MINING_NOT_BEFORE_UTC,
                   'window_start_utc': decision['window_start_utc'],
                   'window_end_utc': decision['window_end_utc'],
                   'packet_sha256': decision['packet_sha256'],
                   'manifest_sha256': hashlib.sha256(manifest).hexdigest(),
                   'phase': 'release_requested; check actual duty and accepted shares separately'}, stream, indent=2)
        stream.flush(); os.fsync(stream.fileno())
    require_window(start, end, dt.datetime.now(dt.timezone.utc))
    run(helper_exec + ['-eu', '-c', script])
    print('Mining gate released; verify actual duty, fresh telemetry and accepted shares. Receipt retained.')


if __name__ == '__main__':
    main()
