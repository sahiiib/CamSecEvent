"""Offline validation and independent action selection; sockets prohibited."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
import index
import eds_processing
from target_policy import validate, InvalidPolicy

DOCUMENT = dict(schema_version=1, region='ap-southeast-1',
                targets=['ecd-offline-one', 'ecd-offline-two'], stop=True, unbind=False)


class TargetConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'EVENT_WORKER_REGION': 'eu-central-1'}, clear=True))
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Network prohibited')))
        self.client_factory = self.enterContext(patch.object(index, 'EcdClient'))
        self.client = self.client_factory.return_value
        self.enterContext(patch.object(eds_processing, 'POLL_SECONDS', 0))
        self.context = NS(credentials=NS(access_key_id='offline', access_key_secret='offline', security_token='offline'))

    def invoke(self, stop=False, unbind=False, targets=None):
        policy = dict(DOCUMENT, revision=1, stop=stop, unbind=unbind,
                      targets=targets or DOCUMENT['targets'])
        result = index.process_event(None, self.context, policy=policy, mutation_scope=nullcontext)
        return json.loads(result['body'])

    def test_dry_run_never_creates_cloud_client(self):
        self.assertEqual(self.invoke()['status'], 'dry_run')
        self.client_factory.assert_not_called()

    def test_unbind_alone_and_combined_are_explicitly_blocked_without_stop(self):
        for stop in (False, True):
            self.assertEqual(self.invoke(stop=stop, unbind=True)['status'], 'unbind_not_ready')
        self.client_factory.assert_not_called()

    def test_multiple_stop_targets_do_not_require_unbind(self):
        self.client.describe_desktops_with_options.return_value.body.desktops = [
            NS(desktop_id=t, desktop_status='Running') for t in DOCUMENT['targets']]
        self.assertEqual(self.invoke(stop=True)['status'], 'incomplete')
        self.assertEqual([c.args[0].desktop_id for c in self.client.stop_desktops_with_options.call_args_list],
                         [[t] for t in DOCUMENT['targets']])
        self.client.modify_entitlement.assert_not_called()
        self.assertEqual(self.client_factory.call_args.args[0].endpoint, 'ecd.ap-southeast-1.aliyuncs.com')
        self.assertTrue(all(c.args[0].region_id == 'ap-southeast-1' for c in self.client.stop_desktops_with_options.call_args_list))

    def test_one_target_still_supported(self):
        self.client.describe_desktops_with_options.return_value.body.desktops = [
            NS(desktop_id='ecd-offline-one', desktop_status='Stopped')]
        self.assertEqual(self.invoke(stop=True, targets=['ecd-offline-one'])['status'], 'stopped_confirmed')
        self.client.stop_desktops_with_options.assert_not_called()

    def test_wrong_or_missing_target_blocks_all_mutations(self):
        self.client.describe_desktops_with_options.return_value.body.desktops = [NS(desktop_id='ecd-other', desktop_status='Running')]
        self.assertEqual(self.invoke(stop=True)['status'], 'desktop_not_verified')
        self.client.stop_desktops_with_options.assert_not_called()

    def test_validation_rejects_malformed_duplicate_or_excessive_targets(self):
        for targets in ([], None, 'ecd-one', ['ecd-one', 'ecd-one'], [' ecd-one'], ['one'], [None],
                        [True], [['ecd-one']], ['ecd-' + 'x' * 65], ['ecd-x\n'],
                        ['ecd-' + str(i) for i in range(21)]):
            with self.subTest(targets=targets), self.assertRaises(InvalidPolicy):
                validate(dict(DOCUMENT, targets=targets))

    def test_validation_strict_schema_region_and_actions(self):
        for key, values in {'schema_version': [True, 1.0, '1', 2],
                            'region': ['eu-central-1', None, [], {}],
                            'stop': ['true', 1, None], 'unbind': ['false', 0, None]}.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(InvalidPolicy):
                    validate(dict(DOCUMENT, **{key: value}))
        for doc in (None, [], {}, dict(DOCUMENT, bind=True)):
            with self.assertRaises(InvalidPolicy):
                validate(doc)

    def test_valid_actions_do_not_change_target_list(self):
        for stop in (True, False):
            for unbind in (True, False):
                self.assertEqual(validate(dict(DOCUMENT, stop=stop, unbind=unbind))['targets'], DOCUMENT['targets'])
