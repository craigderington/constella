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


def require(ok, message):
    if not ok: raise ValueError(message)


def checkpoint_ok(public, local, network, now, genesis=False):
    try:
        meta = public['meta']
        if meta['network'] != 'mainnet' or meta['chain_id'] != network['chain_id'] or local['chain_id'] != network['chain_id']: return False
        if meta['peer'] != 'true' or meta['check'] != 'ok': return False
        if int(meta['check_count']) != int(meta['check_total']): return False
        for key in ('updated_at', 'check_at'):
            age = (now - dt.datetime.fromisoformat(meta[key].replace('Z', '+00:00'))).total_seconds()
            if not 0 <= age < 90: return False
        if int(meta['height']) != local['height'] or meta['tip'] != local['tip']: return False
        if not re.fullmatch(r'[a-f0-9]{64}', local['tip']): return False
        if local['height'] == 0:
            return (genesis and local['tip'] == network['genesis_id'] and
                    all(int(row[k]) == 0 for row in local['accounts'].values() for k in ('amount', 'nonce', 'next')))
        return int(meta['check_count']) > 0
    except (KeyError, ValueError, TypeError):
        return False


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
    network = json.loads(args.manifest.read_text())
    require(network['network'] == 'mainnet-v5' and network['chain_id'] == 'e46fea4617869975', 'wrong profile; requalify after any identity change')
    require(re.fullmatch(r'sha256:[a-f0-9]{64}', args.expected_image), 'pin the full qualified image ID')
    if args.action == 'release':
        require(network['mainnet_approved'] and network['network_frozen'], 'mainnet is not approved/frozen; mining stays held')
        require(args.checkpoint_client and args.explorer and args.receipt, 'release needs matching client, approved Explorer and a new receipt path')
        require(args.explorer.startswith('https://'), 'use the approved HTTPS mainnet Explorer')
        require(not args.receipt.exists(), 'never overwrite release evidence')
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
    cp('exec', '-T', 'temperature', 'sh', '-ec', 'test ! -e /thermal/mining_cpu_millidegrees; test ! -L /thermal/mining_cpu_millidegrees')
    binding = node['NetworkSettings']['Ports']['7045/tcp'][0]
    require(binding['HostIp'] == '127.0.0.1', 'expected loopback P2P binding')
    local = json.loads(run([str(args.checkpoint_client.resolve()), '127.0.0.1:' + binding['HostPort'], env['CONSTELLA_ADDR']]))
    request = urllib.request.Request(args.explorer.rstrip('/') + '/api/stats', headers={'Cache-Control':'no-cache'})
    with urllib.request.urlopen(request, timeout=15) as response: public = json.load(response)
    require(checkpoint_ok(public, local, network, dt.datetime.now(dt.timezone.utc), args.genesis_bootstrap), 'no fresh matching full checkpoint; stays held')
    again, current_env = inspect()
    require((again['Id'], again['Image'], again['State']['StartedAt'], current_env) == (node['Id'], node['Image'], node['State']['StartedAt'], env), 'miner changed during check; stays held')
    cap = int(env['CONSTELLA_TEMP_MAX']) * 1000
    require(40000 <= cap <= 90000, 'invalid temperature cap')
    # Genuine helper output only. No bypass or sensor generation occurs here.
    script = ('test ! -e /thermal/mining_cpu_millidegrees; test ! -L /thermal/mining_cpu_millidegrees; '
              'test -f /thermal/cpu_millidegrees; test ! -L /thermal/cpu_millidegrees; '
              'value=$(cat /thermal/cpu_millidegrees); case "$value" in ""|*[!0-9]*) exit 1;; esac; '
              'age=$(( $(date +%s) - $(stat -c %Y /thermal/cpu_millidegrees) )); '
              'test "$age" -ge 0; test "$age" -le 3; test "$value" -ge 1000; test "$value" -lt ' + str(cap) + '; '
              'ln -s cpu_millidegrees /thermal/mining_cpu_millidegrees')
    os.umask(0o077)
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    # Prepare durable evidence BEFORE the side effect; retain it after failures.
    with args.receipt.open('x') as stream:
        json.dump({'at': dt.datetime.now(dt.timezone.utc).isoformat(), 'container': node['Id'], 'image': node['Image'],
                   'checkpoint': local, 'manifest_sha256': hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
                   'phase': 'release_requested; check actual duty and accepted shares separately'}, stream, indent=2)
        stream.flush(); os.fsync(stream.fileno())
    cp('exec', '-T', 'temperature', 'sh', '-eu', '-c', script)
    print('Mining gate released; verify actual duty, fresh telemetry and accepted shares. Receipt retained.')


if __name__ == '__main__':
    main()
