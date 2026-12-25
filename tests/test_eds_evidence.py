"""Virtual time and mocked EDS. No real requests or sleeps."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
import eds_processing as eds


def desktop(target='one', state='Stopped', users=None, flags=None):
    return NS(desktop_id=target, desktop_name=target, desktop_status=state,
              end_user_ids=[] if users is None else users, management_flags=[] if flags is None else flags)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Network prohibited')))
        self.now = 0
        self.enterContext(patch.object(eds.time, 'monotonic', side_effect=lambda: self.now))
        self.enterContext(patch.object(eds.time, 'sleep', side_effect=self.advance))
        self.enterContext(patch.object(eds, 'POLL_SECONDS', 8))
        self.client = Mock()
        self.client.stop_desktops.return_value = NS(body=NS(request_id='stop-request'))
        self.client.modify_entitlement.return_value = NS(body=NS(request_id='unbind-request'))
        self.trace = []

    def advance(self, seconds):
        self.now += seconds

    def run_eds(self, snapshots, multiple=False):
        count = 0
        def describe(request):
            nonlocal count
            snapshot = snapshots[min(count, len(snapshots) - 1)]
            count += 1
            if isinstance(snapshot, Exception):
                raise snapshot
            return NS(body=NS(desktops=snapshot))
        self.client.describe_desktops.side_effect = describe
        return eds.reconcile(self.client, ['one', 'two'] if multiple else ['one'],
                             lambda: None, lambda *args: self.trace.append(deepcopy(args)))

    def test_stop_acknowledgement_is_never_success_without_later_observation(self):
        outcome = self.run_eds([[desktop(state='Running')]])
        self.assertFalse(outcome['verified'])
        self.assertEqual(outcome['status'], 'incomplete')
        self.assertEqual(outcome['actions'][0]['request_id'], 'stop-request')
        self.client.stop_desktops.assert_called_once()
        self.assertNotIn('verification_complete', [item[0] for item in self.trace])

    def test_stop_only_polls_until_really_stopped(self):
        outcome = self.run_eds([[desktop(state='Running')], [desktop(state='Stopping')], [desktop()]])
        self.assertTrue(outcome['verified'])
        self.assertEqual(outcome['polls'], 3)
        self.assertEqual(outcome['observations']['one']['state'], 'Stopped')
        self.assertEqual(self.trace[-1][0], 'verification_complete')

    def test_multi_target_stop_requires_final_same_poll_evidence(self):
        outcome = self.run_eds([
            [desktop('one'), desktop('two', 'Running', ['user'])],
            [desktop('one', 'Running'), desktop('two')],
            [desktop('one'), desktop('two')]], True)
        self.assertEqual(outcome['polls'], 3)
        self.assertTrue(outcome['verified'])
        self.assertEqual(len({x['observed_at'] for x in outcome['observations'].values()}), 1)
        self.assertTrue(all(call.args[0].desktop_id == ['one', 'two']
                            for call in self.client.describe_desktops.call_args_list))

    def test_historical_unbind_evidence_still_requires_empty_users_and_completed_assignment(self):
        policy = dict(primary='one', secondary='two', stop=True, unbind=True)
        observed = dict(state='Stopped', users=[], management_flags=[], observed_at='same-poll')
        outcome = dict(verified=True, observations={'one': dict(observed), 'two': dict(observed)})
        self.assertTrue(eds.confirmed(policy, outcome))
        for key, value in [('management_flags', ['ASSIGNING']), ('users', None),
                           ('management_flags', None), ('users', ['user'])]:
            changed = deepcopy(outcome)
            changed['observations']['two'][key] = value
            self.assertFalse(eds.confirmed(policy, changed))

    def test_multi_stop_never_changes_assignments_even_when_users_present(self):
        outcome = self.run_eds([[desktop('one', users=['user']), desktop('two')]], True)
        self.assertTrue(outcome['verified'])
        self.assertEqual(outcome['initial_observations']['one']['users'], ['user'])
        self.assertEqual(outcome['observations']['one']['users'], ['user'])
        self.assertEqual(outcome['actions'], [])
        self.client.modify_entitlement.assert_not_called()

    def test_missing_or_ambiguous_desktop_never_produces_success(self):
        for snapshot in ([], [desktop(), desktop()]):
            result = self.run_eds([snapshot])
            self.assertFalse(result['verified'])
            self.assertEqual(result['status'], 'desktop_not_verified')
        self.client.stop_desktops.assert_not_called()

    def test_describe_error_retains_partial_evidence_and_cannot_confirm(self):
        result = self.run_eds([[desktop(state='Running')], RuntimeError('sensitive URL')])
        self.assertFalse(result['verified'])
        self.assertEqual(result['status'], 'describe_failed')
        self.assertEqual(result['observations']['one']['state'], 'Running')
        self.assertNotIn('sensitive', str(self.trace))

    def test_uncertain_mutation_can_only_succeed_after_actual_state_check(self):
        self.client.stop_desktops.side_effect = TimeoutError('secret')
        result = self.run_eds([[desktop(state='Running')], [desktop()]])
        self.assertTrue(result['verified'])
        self.assertEqual(result['actions'][0]['status'], 'uncertain')
        self.assertNotIn('secret', str(result))
        self.client.stop_desktops.assert_called_once()

    def test_failing_intent_journal_blocks_mutation(self):
        self.client.describe_desktops.return_value = NS(body=NS(desktops=[desktop(state='Running')]))
        def audit(kind, *args):
            if kind == 'action_intent':
                raise RuntimeError('journal unavailable')
        with self.assertRaises(RuntimeError):
            eds.reconcile(self.client, ['one'], lambda: None, audit)
        self.client.stop_desktops.assert_not_called()

    def test_success_label_without_evidence_is_rejected(self):
        policy = dict(primary='one', secondary='two', stop=True, unbind=True)
        for outcome in ({'status': 'stopped_and_unbound'}, {'verified': True},
                        {'verified': True, 'observations': {'one': {}}}):
            self.assertFalse(eds.confirmed(policy, outcome))
