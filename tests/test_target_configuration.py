"""Offline target-configuration checks. No Alibaba or Telegram requests."""

import importlib
import json
import os
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "function"))
import index
import eds_processing


class TargetConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket", side_effect=AssertionError("Network prohibited")))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.event = {
            "requestContext": {"http": {"method": "POST"}},
            "body": json.dumps({"action": "stop-test-desktop", "source": "gogol"}),
        }

    def configure(self, **values):
        os.environ.update(values)
        importlib.reload(index)
        self.enterContext(patch.object(eds_processing, 'POLL_SECONDS', 0))
        self.alerts = self.enterContext(patch.object(index, "TelegramAlerts")).return_value
        self.client_factory = self.enterContext(patch.object(index, "EcdClient"))
        self.client = self.client_factory.return_value

    def invoke(self):
        context = SimpleNamespace(credentials=SimpleNamespace(
            access_key_id="offline-only", access_key_secret="offline-only",
            security_token="offline-only",
        ))
        result = index.process_event(None, context)
        return result["statusCode"], json.loads(result["body"])

    def test_default_is_dry_run_without_targets_or_client(self):
        self.configure()
        status, body = self.invoke()
        self.assertEqual((status, body["status"]), (200, "dry_run"))
        self.client_factory.assert_not_called()

    def test_unbind_flag_alone_cannot_enable_cloud_actions(self):
        self.configure(EDS_UNBIND_ENABLED="true")
        status, body = self.invoke()
        self.assertEqual((status, body["status"]), (200, "dry_run"))
        self.client_factory.assert_not_called()

    def test_missing_primary_blocks_stop_before_client_creation(self):
        self.configure(EDS_STOP_ENABLED="true")
        self.assert_invalid()

    def test_missing_secondary_blocks_combined_before_client_creation(self):
        self.configure(EDS_STOP_ENABLED="true", EDS_UNBIND_ENABLED="true",
                       EDS_PRIMARY_DESKTOP_ID="ecd-offline-primary")
        self.assert_invalid()

    def test_duplicate_targets_after_trimming_are_rejected(self):
        self.configure(EDS_STOP_ENABLED="true", EDS_UNBIND_ENABLED="true",
                       EDS_PRIMARY_DESKTOP_ID=" ecd-offline-primary ",
                       EDS_SECONDARY_DESKTOP_ID="ecd-offline-primary")
        self.assert_invalid()

    def test_whitespace_target_is_rejected(self):
        self.configure(EDS_STOP_ENABLED="true", EDS_PRIMARY_DESKTOP_ID="  ")
        self.assert_invalid()

    def assert_invalid(self):
        status, body = self.invoke()
        self.assertEqual((status, body["status"]), (503, "invalid_target_configuration"))
        self.client_factory.assert_not_called()
        self.alerts.finish.assert_not_called()

    def test_stop_only_uses_configured_primary(self):
        self.configure(EDS_STOP_ENABLED="true",
                       EDS_PRIMARY_DESKTOP_ID=" ecd-offline-primary ",
                       EDS_SECONDARY_DESKTOP_ID="ecd-offline-secondary")
        self.client.describe_desktops.return_value.body.desktops = [
            SimpleNamespace(desktop_id="ecd-offline-primary", desktop_status="Running")]
        self.client.stop_desktops.return_value.body.request_id = "offline-request"
        status, body = self.invoke()
        self.assertEqual((status, body["status"]), (409, "incomplete"))
        request = self.client.stop_desktops.call_args.args[0]
        self.assertEqual(request.desktop_id, ["ecd-offline-primary"])
        self.assertEqual(request.region_id, "ap-southeast-1")
        self.client.modify_entitlement.assert_not_called()

    def test_combined_uses_both_configured_targets_and_ignores_legacy_guard(self):
        self.configure(EDS_STOP_ENABLED="true", EDS_UNBIND_ENABLED="true",
                       EDS_PRIMARY_DESKTOP_ID="ecd-offline-primary",
                       EDS_SECONDARY_DESKTOP_ID="ecd-offline-secondary",
                       EDS_EXPECTED_USER_IDS="not-used")
        ids = ["ecd-offline-primary", "ecd-offline-secondary"]
        self.client.describe_desktops.return_value.body.desktops = [
            SimpleNamespace(desktop_id=target, desktop_name=target,
                            desktop_status="Stopped", end_user_ids=[], management_flags=[])
            for target in ids
        ]
        status, body = self.invoke()
        self.assertEqual((status, body["status"]), (200, "stopped_and_unbound"))
        self.assertEqual(set(body["results"]), set(ids))
        self.assertEqual(self.client.describe_desktops.call_args.args[0].desktop_id, ids)
        self.client.stop_desktops.assert_not_called()
        self.client.modify_entitlement.assert_not_called()

    def test_stop_only_rechecks_state_on_each_delivery_and_never_repeats_pending_stop(self):
        self.configure(EDS_STOP_ENABLED='true', EDS_PRIMARY_DESKTOP_ID='offline-primary')
        self.client.stop_desktops.return_value.body.request_id = 'offline-request'
        for state, expected in [('Running', 'incomplete'), ('Stopping', 'incomplete'),
                                ('Stopped', 'stopped_confirmed'), ('Unknown', 'incomplete')]:
            self.client.describe_desktops.return_value.body.desktops = [
                SimpleNamespace(desktop_id='offline-primary', desktop_status=state)]
            self.assertEqual(self.invoke()[1]['status'], expected)
        self.assertEqual(self.client.describe_desktops.call_count, 4)
        self.client.stop_desktops.assert_called_once()

    def test_stop_only_does_not_act_on_missing_or_wrong_target(self):
        self.configure(EDS_STOP_ENABLED='true', EDS_PRIMARY_DESKTOP_ID='offline-primary')
        for desktops in ([], [SimpleNamespace(desktop_id='wrong-target', desktop_status='Running')]):
            self.client.describe_desktops.return_value.body.desktops = desktops
            self.assertEqual(self.invoke()[1]['status'], 'desktop_not_verified')
        self.client.stop_desktops.assert_not_called()


if __name__ == "__main__":
    unittest.main()
