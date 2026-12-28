"""Offline cutover checks for the separate Stats service."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy/mainnet"
sys.path.insert(0, str(DEPLOY))
import stats_check as stats
sys.path.pop(0)


class StatsTests(unittest.TestCase):
    def setUp(self):
        now = datetime.now(timezone.utc).isoformat()
        self.chain = "ab" * 8
        self.genesis = "cd" * 32
        self.row = dict(chain_id=self.chain, network="mainnet", tip=self.genesis, ok=True, peer=True,
                        height=0, ledger_check="ok", ledger_check_height=0, last_block_at=None,
                        blocks=0, miners=0, shares_per_min=0, txs=0, escrow=0, sci_paid=0, sci_claims=0,
                        fetched_at=now, stats_updated_at=now)
        self.status = dict(latest=self.row, healthy=True, stale=False, ledger_disagreement=False)
        self.snapshots = dict(items=[self.row])
        self.blocks = dict(items=[], total_items=0, page=1, page_size=25)

    def check(self, phase="genesis", after=None):
        return stats.validate(self.status, self.snapshots, self.blocks, self.chain, self.genesis, phase, after)

    def test_genesis(self):
        self.assertEqual(self.check()["height"], 0)
        for key, value in (("network", "testnet"), ("tip", "de" * 32), ("chain_id", "12" * 8),
                           ("fetched_at", "2000-01-01T00:00:00Z"), ("ledger_check", "pending"),
                           ("miners", 1), ("escrow", 1), ("ledger_check_height", 1), ("peer", False)):
            old = self.row[key]
            self.row[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            self.row[key] = old
        self.blocks["total_items"] = 1
        with self.assertRaises(ValueError):
            self.check()

    def test_first_share_can_precede_block(self):
        with self.assertRaises(ValueError):
            self.check("active", 0)
        self.row.update(height=1, ledger_check_height=1, tip="ef" * 32, miners=1)
        self.assertEqual(self.check("active", 0)["height"], 1)
        with self.assertRaises(ValueError):
            self.check("active", 1)
        self.row["blocks"] = 1
        with self.assertRaises(ValueError):
            self.check("active", 0)

    def test_mixed_history(self):
        self.snapshots["items"].append(dict(self.row, network="testnet"))
        with self.assertRaises(ValueError):
            self.check()

    def test_active_requires_exact_height_and_canonical_block_page(self):
        tip = "ef" * 32
        self.row.update(height=2, ledger_check_height=1, tip=tip, miners=1, blocks=1)
        block = dict(chain_id=self.chain, block_id=tip, main_chain=True, height=2)
        self.blocks.update(items=[block], total_items=1)
        with self.assertRaises(ValueError):
            self.check("active", 0)
        self.row.update(ledger_check_height=2)
        self.check("active", 0)
        for edit in (dict(chain_id="de" * 8), dict(main_chain=False), dict(block_id="ab" * 32)):
            self.blocks["items"] = [block | edit]
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.check("active", 0)

    def test_active_cross_service_evidence(self):
        self.row.update(height=1, ledger_check_height=1, tip="ef" * 32, miners=1)
        result = self.check("active", 0)
        web = dict(phase="active", qa_only=False, genesis_id=self.genesis, endpoint=stats.ORIGIN,
                   chain_id=self.chain, tip=self.row["tip"], check_at=self.row["fetched_at"],
                   height="1", recent_blocks=[], check_height="1", check_count="1", check_total="1",
                   blocks="0", txs="0", escrow="0", sci_paid="0", sci_claims="0")
        stats.compare_web(result, web, self.genesis, True, False)
        for edit in (dict(qa_only=True), dict(tip="de" * 32), dict(escrow="1"), dict(check_total="2"),
                     dict(check_at="2000-01-01T00:00:00Z"), dict(endpoint="http://127.0.0.1:3073")):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                stats.compare_web(result, web | edit, self.genesis, True, False)

    def test_same_tip_with_stale_block_enrichment_is_refused(self):
        tip = "ef" * 32
        self.row.update(height=7, ledger_check_height=7, tip=tip, miners=1, blocks=1)
        block = dict(chain_id=self.chain, block_id="11" * 32, main_chain=True, height=3)
        self.blocks.update(items=[block], total_items=1)
        result = self.check("active", 0)
        web = dict(phase="active", qa_only=False, genesis_id=self.genesis, endpoint=stats.ORIGIN,
                   chain_id=self.chain, tip=tip, check_at=self.row["fetched_at"],
                   height="7", check_height="7", check_count="1", check_total="1", blocks="1",
                   txs="0", escrow="0", sci_paid="0", sci_claims="0", recent_blocks=[[3, block["block_id"]]])
        stats.compare_web(result, web, self.genesis, True, False)
        for changed in ([], [[3, "22" * 32]], [[2, block["block_id"]]]):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                stats.compare_web(result, web | dict(recent_blocks=changed), self.genesis, True, False)
        for key, bad in (("blocks", True), ("txs", -1), ("escrow", 0.0)):
            self.row[key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check("active", 0)
            self.row[key] = int(web[key])

    def test_isolation_and_budget(self):
        args = ["docker", "compose", "--env-file", "/dev/null"]
        for file in ("compose.yml", "compose.observatory.yml", "compose.stats.yml"):
            args.extend(("-f", str(DEPLOY / file)))
        env = dict(PATH=os.environ["PATH"], HOME=os.environ["HOME"], MAINNET_NODE_IMAGE="qa",
                   MAINNET_EXPLORER_IMAGE="qa", MAINNET_PEERS="qa.invalid:7045", MAINNET_DB_PASSWORD="qa",
                   MAINNET_STATS_IMAGE="qa", MAINNET_STATS_PASSWORD="statsqa", MAINNET_STATS_APACHE="/tmp/qa",
                   MAINNET_CHAIN_ID=self.chain, MAINNET_GENESIS_ID=self.genesis,
                   COMPANION_ALERT_EMAIL="test@example.invalid", MAILGUN_DOMAIN="example.invalid",
                   MAILGUN_API_KEY="fake")
        config = json.loads(subprocess.check_output(args + ["config", "--format", "json"], env=env))
        services = config["services"]
        self.assertTrue(config["networks"]["stats-data"]["internal"])
        self.assertTrue(config["networks"]["stats-poll"]["internal"])
        self.assertEqual({k for k, s in services.items() if "stats-poll" in s["networks"]},
                         {"explorer", "stats-scheduler"})
        self.assertEqual(set(services["stats-db"]["networks"]), {"stats-data"})
        self.assertEqual(services["stats-scheduler"]["deploy"]["replicas"], 1)
        self.assertEqual(services["stats-scheduler"]["environment"]["EXPLORER_URL"], "http://explorer:3071")
        self.assertEqual(services["node"]["environment"]["CONSTELLA_MINE"], "0")
        self.assertEqual(services["node"]["environment"]["CONSTELLA_DUTY"], "0")
        for k in ("stats-app", "stats-migrate", "stats-db", "stats-scheduler"):
            self.assertFalse(services[k].get("ports"))
            if k != "stats-scheduler":
                self.assertFalse(services[k]["environment"].get("MAILGUN_API_KEY"))
        self.assertEqual(services["stats-proxy"]["ports"][0]["host_ip"], "127.0.0.1")
        steady = [s for k, s in services.items() if k != "stats-migrate"]
        self.assertLessEqual(sum(int(s["mem_limit"]) for s in steady), 3072 * 2**20)
        self.assertLessEqual(sum(float(s["cpus"]) for s in steady), 1.66)
        del env["MAINNET_GENESIS_ID"]
        result = subprocess.run(args + ["config", "-q"], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("MAINNET_GENESIS_ID", result.stderr)
