"""Offline cutover fixtures. No node, database, image pulls or production routes."""

import importlib.util
import json
import os
import shutil
import subprocess
import unittest
from datetime import datetime, timezone
from email.message import Message
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy" / "mainnet"
spec = importlib.util.spec_from_file_location("web_check", DEPLOY / "web_check.py")
web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web)
CHAIN, GENESIS = "ab" * 8, "cd" * 32


class Web(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc).isoformat()
        self.meta = dict(network="mainnet", chain_id=CHAIN, tip=GENESIS, peer="true", check="ok",
                         check_at=self.now, updated_at=self.now, height="0", blocks="0", known="0",
                         txs="0", escrow="0", sci_paid="0", sci_claims="0", check_count="0",
                         check_height="0", check_total="0")
        self.stats = dict(meta=self.meta, miners=0, shares_per_min=0)
        self.state = dict(network="mainnet", chain=CHAIN, genesis=GENESIS, ready=True, connected=True,
                          indexer_at=self.now, mode="live", proofs=[], height=0, tip=GENESIS,
                          telemetry=dict(enabled=False, nodes=[], traces=[], links=[]))
        self.headers = {"X-Constella-Chain-ID": CHAIN, "X-Constella-Genesis": GENESIS}

    def get(self, path):
        mime = "application/json"
        if path == "/healthz":
            mime, data = "text/plain", b"ok\n"
        elif path in ("/", "/observatory"):
            name = "explorer" if path == "/" else "observatory"
            card = f"{web.ORIGIN}/og-{name}.jpg"
            mime = "text/html"
            data = (f'<span class="net-name">Mainnet</span> chain <code>{CHAIN}</code>'
                    f'<meta property="og:image" content="{card}"><meta name="twitter:image" content="{card}">'
                    '<canvas id="obs-canvas">').encode()
        elif path in web.CARDS:
            mime, data = "image/jpeg", (ROOT / "explorer/internal/web/static" / path[1:]).read_bytes()
        elif path == "/api/observatory/events":
            mime = "text/event-stream"
            data = b": connected\n\ndata: " + json.dumps(dict(kind="reset", state=self.state)).encode() + b"\n"
        else:
            data = json.dumps({"/api/stats": self.stats, "/api/blocks": [],
                               "/api/observatory/snapshot": self.state}[path]).encode()
        response = BytesIO(data)
        response.status = 200
        response.headers = Message()
        response.headers["Content-Type"] = mime
        if path in ("/api/stats", "/api/blocks"):
            for key, value in self.headers.items():
                response.headers[key] = value
        return response

    def test_packet_modes_do_not_overlap(self):
        packet = json.loads((ROOT / "release/mainnet-v7.json").read_text())
        expected = packet["chain_id"], packet["genesis_id"]
        packet.update(network_frozen=False, mainnet_approved=False, status="review", launch_hold=True)
        with self.assertRaises(ValueError):
            web.identity(packet, False, True)
        packet.update(network_frozen=True, mainnet_approved=True, status="approved", launch_hold=False)
        self.assertEqual(web.identity(packet, False, True), expected)
        for override in (dict(genesis_time=1795996800), dict(network_frozen=False), dict(mainnet_approved=1),
                         dict(launch_hold="pending"), dict(launch_hold=None), dict(status="queued"),
                         dict(chain_id="6eb22e34e13a3a2f"), dict(chain_id="e46fea4617869975"),
                         dict(chain_id="36f50d32d358c7c1"),
                         dict(genesis_id="4dd630a479d6cc512cd155644ac61fdc9e0c931aeb6bdaefa2e4a502efc063eb"),
                         dict(network="testnet"), dict(network="mainnet-v5"), dict(qa_only=True), dict(chain_id=CHAIN.upper()),
                         dict(genesis_id="0" * 64), dict(network="mainnet-v6"), dict(network="mainnet-v8"),
                         dict(chain_id="fc1d8c0f5e9350d7"), dict(minimum_share_time=web.TARGET - 1),
                         dict(minimum_live_arrival_time=float(web.TARGET)), dict(share_size=124),
                         dict(activation="miner_only"), dict(wire_magic="51375443"), dict(block_k=5),
                         dict(share_k=4.0), dict(genesis_bits=400), dict(p2p_port=7044)):
            with self.subTest(override), self.assertRaises(ValueError):
                web.identity(packet | override, False, False)
        packet.update(chain_id=CHAIN, genesis_id=GENESIS, qa_only=True, network_frozen=False, mainnet_approved=False)
        self.assertEqual(web.identity(packet, True, False), (CHAIN, GENESIS))
        with self.assertRaises(ValueError):
            web.identity(packet, True, True)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            web.decode('{"mainnet_approved":false,"mainnet_approved":true}')

    def test_genesis_requires_positive_probe_and_zero_state(self):
        self.assertEqual(web.check(self.get, CHAIN, GENESIS, "genesis")["height"], "0")
        for override in (dict(check="pending"), dict(known="1"), dict(check_total="1"), dict(check_height="1"),
                         dict(check_at="2000-01-01T00:00:00Z"), dict(peer="false"), dict(tip="00"*32)):
            with self.subTest(override), self.assertRaises(ValueError):
                web.ledger(self.stats | dict(meta=self.meta | override), [], CHAIN, GENESIS, "genesis", None)
        with self.assertRaises(ValueError):
            web.ledger(self.stats, [{}], CHAIN, GENESIS, "genesis", None)
        with self.assertRaises(ValueError):
            web.ledger(self.stats, [], CHAIN, GENESIS, "active", None)

    def test_same_identity_required_on_both_responses_and_stream(self):
        for path in ("/api/stats", "/api/blocks", "/api/observatory/events"):
            def wrong(url):
                response = self.get(url)
                if url == path:
                    if path.endswith("/events"):
                        data = response.getvalue().replace(GENESIS.encode(), b"0"*64)
                        response.write(data)
                        response.seek(0)
                    else:
                        del response.headers["X-Constella-Genesis"]
                return response
            with self.subTest(path), self.assertRaises(ValueError):
                web.check(wrong, CHAIN, GENESIS, "genesis")

    def test_first_proof_may_arrive_before_first_reward_block(self):
        tip = "ef" * 32
        self.meta.update(height="1", known="1", tip=tip, check_height="1", check_count="1", check_total="1")
        self.stats.update(miners=1, shares_per_min=.2)
        self.state.update(height=1, tip=tip, proofs=[dict(height=1, id=tip, prev=GENESIS)])
        self.assertEqual(web.check(self.get, CHAIN, GENESIS, "active", 0)["tip"], tip)
        with self.assertRaises(ValueError):
            web.ledger(self.stats | dict(meta=self.meta | dict(height="2", known="2")),
                       [], CHAIN, GENESIS, "active", 0)
        with self.assertRaises(ValueError):
            web.check(self.get, CHAIN, GENESIS, "active", 1)
        self.meta["blocks"] = "1"
        block = dict(id=tip, height=1, main=True, block=True)
        web.ledger(self.stats, [block], CHAIN, GENESIS, "active", 0)
        with self.assertRaises(ValueError):
            web.ledger(self.stats, [block | dict(id="ab" * 32)], CHAIN, GENESIS, "active", 0)
        self.meta["blocks"] = "0"
        self.state["proofs"][0]["prev"] = "00"*32
        with self.assertRaises(ValueError):
            web.check(self.get, CHAIN, GENESIS, "active", 0)

    def test_observatory_rejects_boolean_height_and_false_genesis_parent(self):
        with self.assertRaises(ValueError):
            web.projection(self.state | dict(height=False), CHAIN, GENESIS, self.meta, False)
        one, two = "11"*32, "22"*32
        state = self.state | dict(height=2, tip=two, proofs=[
            dict(height=2, id=two, prev=GENESIS), dict(height=1, id=GENESIS, prev=GENESIS)])
        with self.assertRaises(ValueError):
            web.projection(state, CHAIN, GENESIS, self.meta | dict(height="2", tip=two), False)
        state["proofs"][0]["prev"] = one
        state["proofs"][1]["id"] = one
        web.projection(state, CHAIN, GENESIS, self.meta | dict(height="2", tip=two), False)

    def test_optional_telemetry_requires_one_nonmining_observer(self):
        observer = dict(observer=True, active=True, height=0, tip=GENESIS, mining=False)
        self.state["telemetry"].update(enabled=True, nodes=[observer], receiver_at=self.now, loss=False,
                                       truncated=False, rejected="0")
        web.check(self.get, CHAIN, GENESIS, "genesis", peers=True)
        with self.assertRaises(ValueError):
            web.check(self.get, CHAIN, GENESIS, "genesis")
        observer["mining"] = True
        with self.assertRaises(ValueError):
            web.check(self.get, CHAIN, GENESIS, "genesis", peers=True)


@unittest.skipUnless(shutil.which("docker"), "Docker Compose needed for offline rendering")
class Deployment(unittest.TestCase):
    def test_v7_staging_preserves_separate_data_and_roles(self):
        env = dict(PATH=os.environ["PATH"], MAINNET_NODE_IMAGE="node:fake", MAINNET_PEERS="qa.invalid:7045",
                   MAINNET_DB_PASSWORD="synthetic", MAINNET_EXPLORER_IMAGE="explorer:fake",
                   MAINNET_RELAY_IMAGE="sha256:" + "a"*64, MAINNET_TEMP_IMAGE="helper:fake",
                   MAINNET_MINING_ADDRESS="a"*64, MAINNET_SENSOR_NAME="coretemp")
        def render(*files, settings="/dev/null"):
            args = ["docker", "compose", "--env-file", settings]
            for file in files:
                args.extend(["-f", file])
            return json.loads(subprocess.check_output(args + ["config", "--format", "json"], cwd=DEPLOY, env=env))
        cloud = render("compose.yml", "compose.v7.yml")
        self.assertEqual(cloud["name"], "constella-mainnet-v7")
        self.assertEqual(cloud["services"]["node"]["environment"]["CONSTELLA_MINE"], "0")
        self.assertFalse(cloud["services"]["postgres"].get("ports"))
        self.assertTrue(cloud["networks"]["mainnet-database"]["internal"])
        self.assertNotIn("mainnet_v5", json.dumps(cloud))
        self.assertTrue(all(item["name"].startswith("constella-mainnet-v7-") for item in cloud["volumes"].values()))
        miner = render("compose.miner-v7.yml")
        self.assertEqual(miner["name"], "constella-mainnet-v7-miner")
        self.assertTrue(all(item["name"].startswith("constella-mainnet-v7-miner-") for item in miner["volumes"].values()))
        mini = render("compose.relay.yml", settings="relay-mini.env.example")
        self.assertEqual(mini["name"], "constella-mainnet-v7-relay")
        relay = mini["services"]["relay"]
        self.assertEqual(relay["environment"]["CONSTELLA_PEERS"], "explorer.catasterism.xyz:7045")
        self.assertEqual(relay["ports"][0]["host_ip"], "127.0.0.1")
        self.assertEqual(relay["environment"]["CONSTELLA_MINE"], "0")

    def test_second_relay_is_standalone_and_held_on_loopback(self):
        env = dict(PATH=os.environ["PATH"], MAINNET_RELAY_IMAGE="sha256:" + "a"*64,
                   MAINNET_RELAY_PEERS="qa.invalid:7045")
        cmd = ["docker", "compose", "--env-file", "/dev/null", "-f", "compose.relay.yml",
               "config", "--format", "json"]
        config = json.loads(subprocess.check_output(cmd, cwd=DEPLOY, env=env))
        self.assertEqual(set(config["services"]), {"relay"})
        relay = config["services"]["relay"]
        self.assertEqual(relay["restart"], "no")
        self.assertEqual(relay["pull_policy"], "never")
        self.assertEqual(relay["ports"][0]["host_ip"], "127.0.0.1")
        self.assertEqual(relay["environment"]["CONSTELLA_MINE"], "0")
        self.assertEqual(relay["environment"]["CONSTELLA_DUTY"], "0")
        self.assertEqual(relay["environment"]["CONSTELLA_ADVERTISE"], "")
        self.assertFalse(any("TEMP" in k or "ADDR" in k for k in relay["environment"]))
        self.assertEqual([m["target"] for m in relay["volumes"]], ["/data"])
        self.assertEqual(int(relay["mem_limit"]), 512 * 2**20)
        self.assertEqual(float(relay["cpus"]), .5)
        del env["MAINNET_RELAY_PEERS"]
        self.assertNotEqual(subprocess.run(cmd, cwd=DEPLOY, env=env, capture_output=True).returncode, 0)

    def test_merged_projects_stay_private_and_bounded(self):
        env = dict(PATH=os.environ["PATH"], MAINNET_NODE_IMAGE="node:fake", MAINNET_PEERS="127.0.0.1:1",
                   MAINNET_DB_PASSWORD="fake", MAINNET_EXPLORER_IMAGE="explorer:fake",
                   MAINNET_OBSERVER_NODE_IMAGE="observer:fake")
        cmd = ["docker", "compose", "--env-file", "/dev/null", "-f", "compose.yml", "-f", "compose.observatory.yml"]
        for peers in (False, True):
            files = ["-f", "compose.peers.yml"] if peers else []
            raw = subprocess.check_output(cmd + files + ["config", "--format", "json"], cwd=DEPLOY, env=env)
            config = json.loads(raw)
            services = config["services"]
            explorer, node, db = [services[k] for k in ("explorer", "node", "postgres")]
            self.assertEqual(node["environment"]["CONSTELLA_MINE"], "0")
            self.assertEqual(node["environment"]["CONSTELLA_DUTY"], "0")
            self.assertEqual(node["image"], "observer:fake" if peers else "node:fake")
            self.assertEqual(explorer["environment"]["EXPLORER_OBSERVATORY"], "1")
            self.assertEqual(explorer["ports"][0]["host_ip"], "127.0.0.1")
            self.assertFalse(db.get("ports"))
            self.assertTrue(config["networks"]["mainnet-database"]["internal"])
            self.assertEqual(set(db["networks"]), {"mainnet-database"})
            self.assertNotIn("mainnet-database", node["networks"])
            self.assertLessEqual(sum(float(s["cpus"]) for s in services.values()), 1.25)
            self.assertLessEqual(sum(int(s["mem_limit"]) for s in services.values()), 2432 * 2**20)
            if peers:
                self.assertEqual(node["environment"]["CONSTELLA_OBSERVE_SOCKET"],
                                 explorer["environment"]["EXPLORER_OBSERVATORY_SOCKET"])
                for service in (node, explorer):
                    mount, = [v for v in service["volumes"] if v["target"] == "/run/observe"]
                    self.assertEqual(mount["source"], "mainnet-observation")
                    self.assertEqual(mount.get("read_only", False), service is node)
            else:
                self.assertNotIn("EXPLORER_OBSERVATORY_SOCKET", explorer["environment"])
                self.assertNotIn("CONSTELLA_OBSERVE_SOCKET", node["environment"])
