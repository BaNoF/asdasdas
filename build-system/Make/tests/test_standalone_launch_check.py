"""Exercise simulator selection and the startup gate without Xcode."""

import json
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import StandaloneLaunchCheck as launch


class StandaloneLaunchCheckTests(unittest.TestCase):
    def test_device_artifact_has_runtime_opt_in(self):
        with tempfile.TemporaryDirectory() as scratch:
            ipa = Path(scratch) / 'app.ipa'
            with zipfile.ZipFile(ipa, 'w') as archive:
                archive.writestr('Payload/Swiftgram.app/Info.plist', plistlib.dumps({
                    'SGAllowLocalStorage': True, 'CFBundleSupportedPlatforms': ['iPhoneOS']
                }))
            launch.check_device_archive(ipa)

    def test_simulator_ipa_cannot_be_published_as_device_artifact(self):
        with self.assertRaisesRegex(RuntimeError, 'iPhoneOS'):
            launch.validate_bundle_info({'SGAllowLocalStorage': True, 'CFBundleSupportedPlatforms': ['iPhoneSimulator']}, 'iPhoneOS')

    def test_missing_runtime_opt_in_fails_artifact_check(self):
        with self.assertRaisesRegex(RuntimeError, 'SGAllowLocalStorage'):
            launch.validate_bundle_info({'CFBundleSupportedPlatforms': ['iPhoneOS']}, 'iPhoneOS')

    def test_selects_available_runtime_and_compatible_iphone(self):
        runtimes = {'runtimes': [
            {'isAvailable': False, 'identifier': 'com.apple.CoreSimulator.SimRuntime.iOS-28-0', 'version': '28.0'},
            {'isAvailable': True, 'identifier': 'com.apple.CoreSimulator.SimRuntime.iOS-27-1', 'version': '27.1'},
            {'isAvailable': True, 'identifier': 'com.apple.CoreSimulator.SimRuntime.iOS-26-5', 'version': '26.5'},
        ]}
        types = {'devicetypes': [
            {'productFamily': 'iPhone', 'identifier': 'compatible', 'minRuntimeVersion': 27 << 16},
            {'productFamily': 'iPhone', 'identifier': 'too-new', 'minRuntimeVersion': 28 << 16},
            {'productFamily': 'iPad', 'identifier': 'ipad'},
        ]}
        with patch.object(launch, 'simctl', side_effect=[Mock(stdout=json.dumps(runtimes)), Mock(stdout=json.dumps(types))]):
            self.assertEqual(launch.simulator_configuration(), ('com.apple.CoreSimulator.SimRuntime.iOS-27-1', 'compatible'))

    def test_missing_runtime_fails_instead_of_skipping(self):
        with patch.object(launch, 'simctl', return_value=Mock(stdout='{"runtimes": []}')):
            with self.assertRaisesRegex(RuntimeError, 'No available iOS'):
                launch.simulator_configuration()

    def test_app_exit_before_login_fails(self):
        with tempfile.TemporaryDirectory() as scratch:
            process = Mock()
            process.poll.return_value = 1
            with patch.object(launch.subprocess, 'Popen', return_value=process), patch.object(launch.subprocess, 'run'):
                with self.assertRaisesRegex(RuntimeError, 'App exited before login'):
                    launch.launch_and_wait('test-sim', 'bundle', Path(scratch), 'fresh')

    def test_first_launch_and_relaunch_use_different_storage_flags(self):
        with tempfile.TemporaryDirectory() as scratch:
            output = Path(scratch)
            process = Mock()
            process.poll.return_value = None

            def started(*args, **kwargs):
                kwargs['stdout'].write('[SG.Launch] Standalone login UI visible\n')
                kwargs['stdout'].flush()
                return process

            with patch.object(launch.subprocess, 'Popen', side_effect=started) as popen, patch.object(launch.subprocess, 'run'):
                for attempt, expected in [('fresh', '1'), ('relaunch', '0')]:
                    launch.launch_and_wait('test-sim', 'bundle', output, attempt)
                    self.assertEqual(popen.call_args.kwargs['env']['SIMCTL_CHILD_SG_TEST_LOCAL_STORAGE'], expected)
                    self.assertEqual(popen.call_args.kwargs['env']['SIMCTL_CHILD_SG_TEST_LAUNCH_CHECK'], '1')

    def test_timeout_fails_and_terminates_app(self):
        with tempfile.TemporaryDirectory() as scratch:
            process = Mock()
            process.poll.return_value = None
            with patch.object(launch.subprocess, 'Popen', return_value=process), \
                    patch.object(launch.subprocess, 'run') as run, \
                    patch.object(launch.time, 'monotonic', side_effect=[0, 91]):
                with self.assertRaisesRegex(RuntimeError, 'within 90 seconds'):
                    launch.launch_and_wait('test-sim', 'bundle', Path(scratch), 'fresh')
                self.assertTrue(any('terminate' in call.args[0] for call in run.call_args_list))


if __name__ == '__main__':
    unittest.main()
