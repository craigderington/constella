"""Synthetic records for private evidence checks. No network or daemon."""
import unittest
from datetime import datetime, timezone

from tools import mainnet_evidence as evidence


class OperatorRecords(unittest.TestCase):
    def setUp(self):
        self.candidate = evidence.read(evidence.ROOT/'release/mainnet-v7.json')
        self.packet = 'a'*64
        self.now = datetime(2026, 12, 29, tzinfo=timezone.utc)
        self.at = '2026-12-28T14:00:00Z'

    def record(self, name):
        return evidence.template(name, self.candidate) | dict(operator='test', packet_sha256=self.packet,
            report_sha256='b'*64, measured_utc=self.at)

    def check(self, name, row):
        evidence.validate(name, row, self.candidate, self.packet, self.now)

    def test_no_empty_record_or_wrong_network_passes(self):
        for name in evidence.FIELDS:
            for edit in ({}, {'chain_id': 'other'}, {'packet_sha256': 'e'*64}, {'operator': ''}):
                with self.subTest(section=name, edit=edit), self.assertRaises((ValueError, TypeError, AttributeError)):
                    self.check(name, self.record(name) | edit)

    def test_relay_paths_need_disjoint_addresses_and_equal_ledger(self):
        self.candidate['bootstrap'] = ['a.example:7045','b.example:7045']
        row = self.record('relay')
        for path, domain, ip in zip(row['paths'], ('cloud','home'), ('8.8.8.8','1.1.1.1')):
            path.update(failure_domain=domain, public_ips=[ip], external_tcp=True, blank_sync_alone=True,
                        height=0, tip=self.candidate['genesis_id'], ledger_sha256='a'*64)
        self.check('relay',row)
        first, second = row['paths']
        for edit in ({'public_ips':['8.8.8.8']}, {'public_ips':['::ffff:8.8.8.8']}, {'public_ips':[None, '1.1.1.1']},{'failure_domain':' Cloud '},{'tip':'f'*64},
                     {'height':True},{'ledger_sha256':'c'*64},{'blank_sync_alone':False},
                     {'external_tcp':1},{'public_ips':['192.168.1.1']}):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.check('relay', row | {'paths':[first, second | edit]})

    def test_capacity_rejects_overruns_and_nonfinite_data(self):
        row = self.record('capacity') | dict(native_architectures=['amd64','arm64'], mixed_load_seconds=240,
            joint_services=True, alternating_forks=True, free_after_restore_bytes=20*2**30,
            oom_events=0, api_p95_ms=1800, api_p99_ms=2000, restart_agreement_s=60,
            measured_s=dict.fromkeys(evidence.TIMINGS,1), limits_s=dict.fromkeys(evidence.TIMINGS,2))
        self.check('capacity',row)
        for edit in (dict(oom_events=1), dict(api_p99_ms=2001), dict(restart_agreement_s=61),
                     dict(mixed_load_seconds=float('nan')), dict(free_after_restore_bytes=20*2**30-1),
                     dict(limits_s=dict.fromkeys(evidence.TIMINGS,0.5))):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.check('capacity',row | edit)

    def test_restore_requires_both_directions(self):
        row = self.record('restore') | dict(backup_host='a', restore_host='b', source_checkpoint='1'*64,
            restored_checkpoint='1'*64, source_rows_sha256='2'*64, restored_rows_sha256='2'*64,
            all_accounts_match=True, archive_a_lost=True, archive_b_lost=True, cold_history_verified=True)
        self.check('restore',row)
        for edit in (dict(restore_host='A'),dict(restored_rows_sha256='f'*64),dict(archive_a_lost=False),
                     dict(archive_b_lost=False),dict(cold_history_verified=False)):
            with self.subTest(edit=edit),self.assertRaises(ValueError):
                self.check('restore',row | edit)

    def test_alerts_require_actual_delivery(self):
        row = self.record('alerts') | dict(raised_utc='2026-12-28T12:00:00Z',delivered_utc='2026-12-28T12:00:10Z',
            recovered_utc='2026-12-28T12:10:10Z',recovery_delivered_utc=self.at,recipient_confirmed=True)
        self.check('alerts',row)
        for edit in (dict(recipient_confirmed=False),dict(recovered_utc='2026-12-28T11:00:00Z')):
            with self.assertRaises(ValueError):
                self.check('alerts',row | edit)

    def test_only_commissioned_ton618_with_all_controls(self):
        self.candidate['first_miner_payout'] = '1'*64
        row = self.record('fleet') | dict(payout_public_key='1'*64, duty_percent=25,
            clock_synced=True, held_reboot=True, sensor_fresh=True, sensor_loss_held=True,
            stale_held=True, hot_held=True, payout_restored=True)
        self.check('fleet', row)
        for edit in (dict(miner='Mini'), dict(duty_percent=100), dict(sensor_loss_held=False),
                     dict(payout_public_key='2'*64), dict(payout_restored=1)):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.check('fleet', row | edit)

    def test_packet_requires_each_confirmation(self):
        row = self.record('packet') | dict(native_kits_verified=True, provenance_verified=True,
            services_verified=True, custody_verified=True, advisory_reviewed=True, rollback_rehearsed=True)
        self.check('packet', row)
        for field in evidence.FIELDS['packet'].split():
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.check('packet', row | {field:False})
