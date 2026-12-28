#!/usr/bin/env python3
"""Render local cutover drafts. This tool never publishes or edits the served tree."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'site'
CHAIN = '9f2becd0017a600e'
GENESIS = '49779ddff252a324863f0e86833ce54338eff8dfb8c727d75db5e914df9a8787'


def replace(page, old, new, count=1):
    if page.count(old) != count:
        raise ValueError('Review changed landing page section: ' + old[:45])
    return page.replace(old, new)


def render(page, network):
    pins = dict(network='mainnet-v7', chain_id=CHAIN, genesis_id=GENESIS, protocol_version=7,
                activation='network_wide_earliest_start', genesis_time=1798761600, share_k=4, block_k=6)
    if any(network.get(k) != v for k, v in pins.items()):
        raise ValueError('Review changed network parameters')
    # Strip timer markup, script and timer styles together before constructing either variant.
    css = page.index('/* Mainnet launch countdown */')
    body = page.index('<div class="wrap">', css)
    if page[css:body].count('<aside class="launch"') != 1:
        raise ValueError('Review changed countdown')
    page = page[:css] + '''</style>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
''' + page[body:]
    description = 'Small machines. Prime constellations. A live experimental testnet. Meet the project and explore the chain.'
    summary = 'Explore the project and its live testnet.'
    message = 'Network maintenance is in progress. Please wait for a verified status update.'
    maintenance = replace(replace(page[:page.index('<div class="wrap">')], description, message, 2),
                          summary, message)
    maintenance += '''<div class="wrap">
<header class="mast"><div class="mark">catasterism<span>.</span></div></header>
<main id="main">
  <p class="kicker">Network maintenance</p>
  <h1>Checking the network.</h1>
  <p>We’re checking the ledger and public services before reopening access.
    Keep miners paused and wait for confirmation here before sending transactions.</p>
  <p>Testnet balances, keys and receipts do not transfer to mainnet.</p>
</main>
</div>
</body>
</html>
'''
    page = replace(page, description, 'Explore the experimental Catasterism mainnet and its search for prime constellations.', 2)
    for old, new in [
        (summary, 'Explore the project and its experimental mainnet.'),
        ('RECOVERY TESTNET · EXPERIMENTAL · TEST COINS HAVE NO MONETARY VALUE',
         'MAINNET V7 · EXPERIMENTAL · INDEPENDENT AUDIT PENDING'),
        ('The current testnet accepts the first four as a share and the first five as a block.',
         'Mainnet requires the first four primes for a share and all six for a block.'),
        ('These are current\n        testnet measurements and controls, not fixed limits on future storage, memory or\n        electricity use.',
         'The figures below describe earlier testnet builds. Resource needs grow with the chain.'),
        ('the whole binary', 'recovery testnet binary limit'),
        ('held, not hoped for', 'historical testnet target'),
        ('The default thermal target is 82 °C, with configurable limits.', 'The testnet used a configurable thermal target.'),
        ('Each testnet block', 'Each mainnet block'),
        ('315 test coins', '315 coins'), ('35 test coins', '35 coins'),
        ('Mainnet is on hold. The countdown shows a target only. The software has',
         'The software has'),
        ('For recovery testnet, verify chain <span class="mono">743c9132822e62ea</span>\n        before connecting.',
         f'Before connecting, verify chain <span class="mono">{CHAIN}</span> and genesis '
         f'<span class="mono" style="overflow-wrap:anywhere">{GENESIS}</span>.'),
        ('Terminal command to inspect the testnet', 'Terminal command to inspect mainnet'),
        ('# inspect the live testnet', '# inspect mainnet'),
        ('quadruplet / quintuplet (testnet)', 'quadruplet / sextuplet'),
        ('Recovery candidate node', 'Historical recovery testnet node'),
        ('recovery testnet · 743c9132822e62ea', 'mainnet v7 · ' + CHAIN),
        ('Catasterism is experimental software on a test network. Coins have no value, the\n          parameters may change, and the chain may be reset during testing.',
         'Catasterism is experimental software. Verify the network and protect your keys.'),
        ('<a href="https://stats.catasterism.xyz">Network stats</a>',
         '<a href="https://stats.catasterism.xyz">Network stats</a>\n        '
         '<a href="https://explorer.catasterism.xyz/observatory">Observatory</a>'),
    ]:
        page = replace(page, old, new)
    if any(s in page + maintenance for s in ('743c9132822e62ea', 'a8f4562e57e74f9d',
                                             'first five', 'quintuplet', 'launch-clock', 'countdown')):
        raise ValueError('Stale network copy')
    return {'maintenance': maintenance, 'after-verification': page}


def prepare(directory):
    out = directory.resolve()
    if out.is_relative_to(SITE.resolve()):
        raise ValueError('Choose a new directory outside site/')
    drafts = render((SITE / 'index.html').read_text(), json.loads((ROOT / 'release/mainnet-v7.json').read_text()))
    out.mkdir(mode=0o700)
    for name, html in drafts.items():
        dest = out / name
        dest.mkdir()
        (dest / 'index.html').write_text(html)
        for asset in ('robots.txt', 'sitemap.xml', 'favicon.svg', 'og-catasterism.jpg'):
            source = SITE / asset
            if source.is_symlink():
                raise ValueError('Unexpected asset link')
            shutil.copyfile(source, dest / asset)
    with (out / 'SHA256SUMS').open('x') as sums:
        for item in sorted(out.glob('*/*')):
            sums.write(f'{hashlib.sha256(item.read_bytes()).hexdigest()}  {item.relative_to(out)}\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    prepare(parser.parse_args().out)
    print('Private drafts only. Keep after-verification offline until approved and verified.')
