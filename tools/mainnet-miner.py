#!/usr/bin/env python3
"""Hold/release a separately commissioned physical mainnet miner. Never cloud."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PROJECT = 'constella-mainnet-v5-miner'
DOCKER = ['docker', '--host', 'unix:///var/run/docker.sock']
LAUNCH_TARGET_UTC = 1798761600  # 2027-01-01T00:00:00Z


def require(ok, message):
    if not ok: raise ValueError(message)


def genesis_reached(network, now):
    start = network.get('genesis_time')
    return type(start) is int and 0 < start <= now.timestamp()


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
        if not re.fullmatch(r'[a-f0-9]{64}', local['tip']): return False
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
    thermal = PROJECT + '-thermal'
    expected_mounts = {
        'node': {('/data', PROJECT + '-data', True), ('/thermal', thermal, False)},
        'temperature': {('/thermal', thermal, True)},
    }
    for service, container in [('node', node), ('temperature', helper)]:
        spec = config['services'][service]
        labels = container['Config']['Labels']
        require(labels.get('com.docker.compose.project') == PROJECT and
                labels.get('com.docker.compose.service') == service, 'wrong project or service')
        require(container['State']['Running'] and not any(container['State'].get(k) for k in ('Paused', 'Restarting', 'OOMKilled')) and
                re.fullmatch(r'sha256:[a-f0-9]{64}', spec['image']) and
                container['Image'] == spec['image'], 'unhealthy or unexpected ' + service + ' image')
        host = container['HostConfig']
        require(host['Memory'] == int(spec['mem_limit']) and host['NanoCpus'] == int(float(spec['cpus']) * 1e9) and
                host['ReadonlyRootfs'], 'unexpected resource limits or writable root on ' + service)
        env = dict(s.split('=', 1) for s in container['Config']['Env'])
        require(spec['environment'].items() <= env.items(), service + ' differs from rendered Compose environment')
        mounts = {(m['Destination'], m.get('Name'), m['RW']) for m in container['Mounts']
                  if m['Type'] == 'volume'}
        require(mounts == expected_mounts[service] and
                all(m['Type'] == 'volume' or (m['Type'] == 'tmpfs' and m['Destination'] == '/tmp')
                    for m in container['Mounts']), 'wrong mainnet data or thermal mounts')
        if service == 'temperature':
            require(host['NetworkMode'] == 'none' and
                    env.get('SENSOR_NAME') and 'SOURCE_FILE' not in env and 'THERMAL_OUTPUT' not in env,
                    'expected isolated native Linux hwmon helper')
            continue
        require(labels.get('org.constella.release-approved') in (None, 'true') and
                not labels.get('org.constella.profile', '').endswith('-candidate'), 'candidate node image')
        require(labels.get('org.constella.chain') in (None, network['chain_id']) and
                env.get('CONSTELLA_REINDEX', '0') == '0', 'wrong chain label or reindexing node')
        require(host['RestartPolicy']['Name'] == 'no', 'disable automatic mining restart')
        require(env['CONSTELLA_DUTY'] == '25' and env['CONSTELLA_THREADS'] == '2' and
                env['CONSTELLA_BATTERY_PAUSE'] == '1', 'expected initial 25% duty, two workers and battery pause')
        require(env['CONSTELLA_PRIVATE_NET'] == '0' and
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
    args = parser.parse_args()
    manifest = args.manifest.read_bytes()
    network = json.loads(manifest)
    require(network['network'] == 'mainnet-v5' and network['chain_id'] == 'c3a06d881699acdf', 'wrong profile; requalify after any identity change')
    require(re.fullmatch(r'sha256:[a-f0-9]{64}', args.expected_image), 'pin the full qualified image ID')
    if args.action == 'release':
        require(network['mainnet_approved'] is True and network['network_frozen'] is True, 'mainnet is not approved/frozen; mining stays held')
        require(not network.get('launch_hold'), 'mainnet launch hold remains in effect')
        require(network.get('genesis_time') == LAUNCH_TARGET_UTC, 'wrong genesis time for January target')
        # This pin still describes the November binary. No packet can release until
        # a replacement identity and its compiled profile are qualified together.
        require(network['genesis_time'] == 1795996800 and
                network['genesis_id'] == 'd7038d69d89efe5dd79c80cecfdd61771ac146e5644e39de3e225067398cc7fa',
                'wrong genesis; requalify after any identity change')
        require(network.get('status') == 'approved' and network.get('qa_only', False) is False,
                'only the final approved release is eligible')
        require(genesis_reached(network, dt.datetime.now(dt.timezone.utc)), 'genesis time missing or not reached')
        require(args.checkpoint_client and args.explorer and args.receipt, 'release needs matching client, approved Explorer and a new receipt path')
        require(args.explorer.startswith('https://') and args.explorer.rstrip('/') == network['explorer'].rstrip('/'),
                'use the approved HTTPS mainnet Explorer')
        require(not args.receipt.exists(), 'never overwrite release evidence')
        require(not any(k.startswith('MAINNET_') for k in os.environ),
                'clear inherited MAINNET_ variables so they cannot override the miner env file')
    compose = DOCKER + ['compose', '--env-file', str(args.env_file.resolve()), '-p', PROJECT,
                        '-f', str(ROOT / 'deploy/mainnet/compose.miner.yml')]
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
        require(node['Config']['Labels'].get('com.docker.compose.project') == PROJECT, 'wrong miner project')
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
    helper_exec = DOCKER + ['exec', helper['Id'], 'sh']
    run(helper_exec + ['-ec', 'test ! -e /thermal/mining_cpu_millidegrees; test ! -L /thermal/mining_cpu_millidegrees'])
    local = json.loads(run([str(args.checkpoint_client.resolve()), '127.0.0.1:7045', env['CONSTELLA_ADDR']]))
    require(set(local['accounts']) == {env['CONSTELLA_ADDR']}, 'checkpoint missing the requested payout key')
    request = urllib.request.Request(args.explorer.rstrip('/') + '/api/stats', headers={'Cache-Control':'no-cache'})
    with urllib.request.urlopen(request, timeout=15) as response:
        require(response.geturl() == request.full_url, 'unexpected Explorer redirect')
        require(response.headers.get_all('X-Constella-Chain-ID') == [network['chain_id']] and
                response.headers.get_all('X-Constella-Genesis') == [network['genesis_id']],
                'unexpected Explorer deployment identity')
        public = json.load(response)
    require(checkpoint_ok(public, local, network, dt.datetime.now(dt.timezone.utc), args.genesis_bootstrap), 'no fresh matching full checkpoint; stays held')
    again, current_env = inspect()
    current_helper = inspect_helper()
    check_commissioning(config, network, again, current_helper)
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
              'test "$(date +%s)" -ge ' + str(network['genesis_time']) + '; '
              'ln -s cpu_millidegrees /thermal/mining_cpu_millidegrees')
    os.umask(0o077)
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    # Prepare durable evidence BEFORE the side effect; retain it after failures.
    with args.receipt.open('x') as stream:
        json.dump({'at': dt.datetime.now(dt.timezone.utc).isoformat(), 'container': node['Id'], 'image': node['Image'],
                   'helper': helper['Id'], 'helper_image': helper['Image'], 'genesis_bootstrap': args.genesis_bootstrap,
                   'checkpoint': local, 'manifest_sha256': hashlib.sha256(manifest).hexdigest(),
                   'phase': 'release_requested; check actual duty and accepted shares separately'}, stream, indent=2)
        stream.flush(); os.fsync(stream.fileno())
    run(helper_exec + ['-eu', '-c', script])
    print('Mining gate released; verify actual duty, fresh telemetry and accepted shares. Receipt retained.')


if __name__ == '__main__':
    main()
