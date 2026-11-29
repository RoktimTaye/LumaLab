import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import deploy_target
from scripts.provider_http import ProviderError
from scripts.validate_deploy_config import ConfigError, validate_runtime
from test_deployment import SHA, configuration, deploy


class TargetTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        state = Path(self.directory.name) / 'state' / 'state.json'
        self.patcher = patch.object(deploy_target, 'STATE', state)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.target = deploy_target.Target(configuration())

    def test_failed_migration_never_deploys_either_application(self):
        target = self.target
        target.preflight = Mock()
        target.render = Mock(return_value=[])
        target.frontend = Mock()
        with patch.object(deploy_target, 'run', side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError):
                target.execute()
        target.frontend.assert_not_called()
        self.assertEqual(target.state['phase'], 'migrations')
        self.assertTrue(all(call.args[0] == 'GET' for call in target.render.call_args_list))

    def test_failed_api_gate_never_publishes_frontend(self):
        target = self.target
        target.preflight = Mock()
        target.render = Mock(return_value=[])
        target.ready = Mock(side_effect=RuntimeError('readiness failed'))
        target.frontend = Mock()
        with patch.object(deploy_target, 'run'), patch.object(deploy_target, 'RenderDeployer') as renderer:
            with self.assertRaises(RuntimeError):
                target.execute()
        renderer.return_value.run.assert_called_once()
        target.frontend.assert_not_called()

    def test_existing_pending_vercel_candidate_stops_without_mutation(self):
        self.target.vercel = Mock(return_value={'deployments': [{'uid': 'dpl-existing', 'state': 'BUILDING', 'meta': {'releaseSha': SHA}}], 'pagination': {'next': None}})
        with patch.object(deploy_target, 'run') as command, self.assertRaises(ConfigError):
            self.target.existing_frontend()
        command.assert_not_called()

    def test_existing_ready_vercel_candidate_checks_alias_and_metadata(self):
        self.target.vercel = Mock(side_effect=[
            {'deployments': [{'uid': 'dpl-existing', 'state': 'READY', 'meta': {'releaseSha': SHA}}], 'pagination': {'next': None}},
            {'id': 'dpl-existing', 'projectId': 'prj-stage', 'readyState': 'READY', 'target': 'production'}])
        self.target.alias = Mock(return_value={'deploymentId': 'dpl-existing'})
        with patch.object(deploy_target, 'request_json', return_value={'commit': SHA,
                          'api_origin': 'https://api-stage.onrender.com', 'resource_profile': 'free'}):
            self.assertTrue(self.target.existing_frontend())
        self.assertEqual(self.target.state['candidate_vercel']['id'], 'dpl-existing')

    def test_first_alias_absence_is_distinct_from_provider_failure(self):
        self.target.vercel = Mock(side_effect=ProviderError(404))
        self.assertIsNone(self.target.alias())
        self.target.vercel = Mock(side_effect=ProviderError(403))
        with self.assertRaises(ProviderError):
            self.target.alias()

    def test_render_history_searches_beyond_first_page(self):
        first = [{'deploy': deploy('dep-' + str(i), sha='b' * 40), 'cursor': 'cursor-' + str(i)} for i in range(100)]
        self.target.render = Mock(side_effect=[first, [{'deploy': deploy(), 'cursor': 'last'}]])
        self.assertEqual(self.target.render_history()[-1]['commit']['id'], SHA)
        self.assertIn('cursor=cursor-99', self.target.render.call_args.args[1])

    def test_vercel_history_searches_beyond_first_page_and_caps_fail_closed(self):
        self.target.vercel = Mock(side_effect=[{'deployments': [], 'pagination': {'next': 1000}},
                                               {'deployments': [{'uid': 'dpl-old'}], 'pagination': {'next': None}}])
        self.assertEqual(self.target.vercel_history(), [{'uid': 'dpl-old'}])
        self.assertIn('until=1000', self.target.vercel.call_args.args[0])
        self.target.vercel = Mock(return_value={'deployments': [], 'pagination': {'next': 1000}})
        with self.assertRaises(ConfigError):
            self.target.vercel_history()
        self.target.vercel = Mock(return_value={'deployments': [], 'pagination': {}})
        with self.assertRaises(ConfigError):
            self.target.vercel_history()

    def test_state_never_persists_private_configuration(self):
        data = deploy_target.STATE.read_text()
        self.assertNotIn('private', data)
        self.assertNotIn('DATABASE_URL', data)
        self.assertEqual(json.loads(data)['outcome'], 'in_progress')

    def test_runtime_cannot_receive_owner_credentials_or_wrong_origin(self):
        config = self.target.config
        values = {'DATABASE_URL': configuration()['DATABASE_URL'], 'ALLOWED_ORIGINS': '["https://site-stage.vercel.app"]',
                  'DATABASE_POOL_MAX_SIZE': '2', 'DATABASE_TIMEOUT_SECONDS': '15', 'MAX_UPLOAD_BYTES': '5000000',
                  'MAX_IMAGE_PIXELS': '2000000', 'MAX_IMAGE_SIDE': '2048', 'PREVIEW_MAX_EDGE': '1024',
                  'MAX_TEMP_IMAGE_BYTES': '200000000', 'TEMP_IMAGE_DIR': '/tmp/lumalab/images'}
        validate_runtime(values, config, configuration())
        for key, value in [('DATABASE_DIRECT_URL', 'owner-private'), ('ALLOWED_ORIGINS', '["*"]'),
                           ('MAX_IMAGE_PIXELS', '24000000')]:
            with self.subTest(key=key), self.assertRaises(ConfigError):
                validate_runtime(values | {key: value}, config, configuration())


if __name__ == '__main__':
    unittest.main()
