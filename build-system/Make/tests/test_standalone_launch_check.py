"""Exercise simulator selection and the startup gate without Xcode."""

import json
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import StandaloneLaunchCheck as launch


def write_png(path, width, height, pixel):
    def chunk(kind, payload):
        return (len(payload).to_bytes(4, 'big') + kind + payload +
                zlib.crc32(kind + payload).to_bytes(4, 'big'))

    rows = b''.join(b'\x00' + pixel * width for _ in range(height))
    content = b'\x89PNG\r\n\x1a\n'
    content += chunk(b'IHDR', width.to_bytes(4, 'big') + height.to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00')
    content += chunk(b'IDAT', zlib.compress(rows))
    content += chunk(b'IEND', b'')
    path.write_bytes(content)


def write_rows_png(path, width, rows):
    def chunk(kind, payload):
        return (len(payload).to_bytes(4, 'big') + kind + payload +
                zlib.crc32(kind + payload).to_bytes(4, 'big'))

    content = b'\x89PNG\r\n\x1a\n'
    content += chunk(b'IHDR', width.to_bytes(4, 'big') + len(rows).to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00')
    content += chunk(b'IDAT', zlib.compress(b''.join(b'\x00' + row for row in rows)))
    content += chunk(b'IEND', b'')
    path.write_bytes(content)


class StandaloneLaunchCheckTests(unittest.TestCase):
    def test_device_artifact_requires_compiled_support_in_a_framework(self):
        with tempfile.TemporaryDirectory() as scratch:
            ipa = Path(scratch) / 'app.ipa'
            with zipfile.ZipFile(ipa, 'w') as archive:
                archive.writestr('Payload/Swiftgram.app/Info.plist', plistlib.dumps({
                    'SGAllowLocalStorage': True, 'CFBundleSupportedPlatforms': ['iPhoneOS']
                }))
            with self.assertRaisesRegex(RuntimeError, 'compiled standalone storage'):
                launch.check_device_archive(ipa)
            with zipfile.ZipFile(ipa, 'a') as archive:
                archive.writestr('Payload/Swiftgram.app/Frameworks/TelegramUIFramework.framework/TelegramUIFramework',
                                 b'[SG.Launch] Standalone storage enabled for main app')
            launch.check_device_archive(ipa)

    def test_simulator_ipa_cannot_be_published_as_device_artifact(self):
        with self.assertRaisesRegex(RuntimeError, 'iPhoneOS'):
            launch.validate_bundle_info({'SGAllowLocalStorage': True, 'CFBundleSupportedPlatforms': ['iPhoneSimulator']}, 'iPhoneOS')

    def test_missing_runtime_opt_in_fails_artifact_check(self):
        with self.assertRaisesRegex(RuntimeError, 'SGAllowLocalStorage'):
            launch.validate_bundle_info({'CFBundleSupportedPlatforms': ['iPhoneOS']}, 'iPhoneOS')

    def test_black_screenshot_fails_even_with_status_bar_and_home_indicator(self):
        with tempfile.TemporaryDirectory() as scratch:
            screenshot = Path(scratch) / 'black.png'
            black = b'\x00\x00\x00' * 100
            white = b'\xff\xff\xff' * 100
            write_rows_png(screenshot, 100, [white] * 12 + [black] * 76 + [white] * 12)
            with self.assertRaisesRegex(RuntimeError, 'appears blank'):
                launch.validate_screenshot(screenshot, 'fresh')

    def test_visible_login_controls_pass_screenshot_check(self):
        with tempfile.TemporaryDirectory() as scratch:
            screenshot = Path(scratch) / 'login.png'
            pixels = bytearray(b'\x00\x00\x00' * 100 * 100)
            for y in range(40, 60):
                for x in range(35, 65):
                    index = (y * 100 + x) * 3
                    pixels[index:index + 3] = b'\xff\xff\xff'
            rows = [bytes(pixels[y * 300:(y + 1) * 300]) for y in range(100)]
            write_rows_png(screenshot, 100, rows)
            launch.validate_screenshot(screenshot, 'fresh')

    def test_simulator_candidates_prefer_requested_model_but_include_fallbacks(self):
        runtimes = {'runtimes': [
            {'isAvailable': False, 'identifier': 'com.apple.CoreSimulator.SimRuntime.iOS-28-0', 'version': '28.0'},
            {'isAvailable': True, 'identifier': 'com.apple.CoreSimulator.SimRuntime.iOS-27-1', 'version': '27.1'},
            {'isAvailable': True, 'identifier': 'com.apple.CoreSimulator.SimRuntime.iOS-26-5', 'version': '26.5'},
        ]}
        types = {'devicetypes': [
            {'name': 'iPhone 17 Pro Max', 'productFamily': 'iPhone',
             'identifier': launch.PREFERRED_SIMULATOR_DEVICE_TYPE},
            {'name': 'iPhone 18 Pro Max', 'productFamily': 'iPhone',
             'identifier': 'com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro-Max'},
            {'name': 'iPhone 17 Pro', 'productFamily': 'iPhone',
             'identifier': 'com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro'},
            {'name': 'iPhone 16 Pro Max', 'productFamily': 'iPhone',
             'identifier': 'com.apple.CoreSimulator.SimDeviceType.iPhone-16-Pro-Max'},
            {'name': 'iPhone 11', 'productFamily': 'iPhone',
             'identifier': 'com.apple.CoreSimulator.SimDeviceType.iPhone-11'},
            {'productFamily': 'iPad', 'identifier': 'ipad'},
        ]}
        with patch.object(launch, 'simctl', side_effect=[Mock(stdout=json.dumps(runtimes)), Mock(stdout=json.dumps(types))]):
            candidates = launch.simulator_candidates()

        runtime_27 = 'com.apple.CoreSimulator.SimRuntime.iOS-27-1'
        runtime_26 = 'com.apple.CoreSimulator.SimRuntime.iOS-26-5'
        self.assertEqual(candidates[:3], [
            (runtime_27, launch.PREFERRED_SIMULATOR_DEVICE_TYPE),
            (runtime_27, 'com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro-Max'),
            (runtime_27, 'com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro'),
        ])
        self.assertIn((runtime_27, 'com.apple.CoreSimulator.SimDeviceType.iPhone-16-Pro-Max'), candidates)
        self.assertIn((runtime_26, launch.PREFERRED_SIMULATOR_DEVICE_TYPE), candidates)
        self.assertTrue(all('iPhone-11' not in device_type for _, device_type in candidates))

    def test_create_compatible_simulator_retries_an_incompatible_pairing(self):
        runtime = 'com.apple.CoreSimulator.SimRuntime.iOS-27-1'
        first_device = launch.PREFERRED_SIMULATOR_DEVICE_TYPE
        fallback_device = 'com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro-Max'
        error = launch.subprocess.CalledProcessError(
            147,
            ['xcrun', 'simctl', 'create'],
            stderr='CoreSimulator SimError code=403: Incompatible device',
        )
        with patch.object(launch, 'simulator_candidates', return_value=[
            (runtime, first_device), (runtime, fallback_device),
        ]), patch.object(launch, 'simctl', side_effect=[error, Mock(stdout='simulator-udid')]) as simctl:
            self.assertEqual(
                launch.create_compatible_simulator(),
                (runtime, fallback_device, 'simulator-udid'),
            )
            self.assertEqual(simctl.call_count, 2)

    def test_create_compatible_simulator_reports_all_incompatible_pairings(self):
        candidates = [
            ('com.apple.CoreSimulator.SimRuntime.iOS-27-1', launch.PREFERRED_SIMULATOR_DEVICE_TYPE),
            ('com.apple.CoreSimulator.SimRuntime.iOS-27-1', 'com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro-Max'),
        ]
        with patch.object(launch, 'simulator_candidates', return_value=candidates), \
                patch.object(launch, 'create_simulator', side_effect=RuntimeError('Incompatible device')):
            with self.assertRaisesRegex(RuntimeError, 'Tried 2 pairings'):
                launch.create_compatible_simulator()

    def test_simulator_candidates_never_choose_iphone_11(self):
        runtimes = {'runtimes': [
            {'isAvailable': True, 'identifier': 'com.apple.CoreSimulator.SimRuntime.iOS-27-1', 'version': '27.1'},
        ]}
        types = {'devicetypes': [
            {'name': 'iPhone 11', 'productFamily': 'iPhone',
             'identifier': 'com.apple.CoreSimulator.SimDeviceType.iPhone-11'},
        ]}
        with patch.object(launch, 'simctl', side_effect=[Mock(stdout=json.dumps(runtimes)), Mock(stdout=json.dumps(types))]):
            with self.assertRaisesRegex(RuntimeError, 'No iPhone 16 or newer'):
                launch.simulator_candidates()

    def test_simulator_preflight_creates_and_deletes_selected_device(self):
        runtime = 'com.apple.CoreSimulator.SimRuntime.iOS-27-1'
        device_type = 'com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro-Max'
        with patch.object(launch, 'create_compatible_simulator', return_value=(runtime, device_type, 'simulator-udid')), \
                patch.object(launch.subprocess, 'run') as run:
            launch.preflight_simulator()
            run.assert_called_once_with(['xcrun', 'simctl', 'delete', 'simulator-udid'], check=False)

    def test_missing_runtime_fails_instead_of_skipping(self):
        with patch.object(launch, 'simctl', return_value=Mock(stdout='{"runtimes": []}')):
            with self.assertRaisesRegex(RuntimeError, 'No available iOS'):
                launch.simulator_candidates()

    def test_app_exit_before_login_fails(self):
        with tempfile.TemporaryDirectory() as scratch:
            process = Mock()
            process.poll.return_value = 1
            with patch.object(launch.subprocess, 'Popen', return_value=process), patch.object(launch.subprocess, 'run'):
                with self.assertRaisesRegex(RuntimeError, 'App exited before login'):
                    launch.launch_and_wait('test-sim', 'bundle', Path(scratch), 'fresh')

    def test_startup_error_fails_immediately_and_captures_screen(self):
        with tempfile.TemporaryDirectory() as scratch:
            for failure in ('Startup failed:', 'Standalone keychain check failed:'):
                def started(*args, **kwargs):
                    print(f'[SG.Launch] {failure} test', file=kwargs['stdout'], flush=True)
                    return Mock()

                with self.subTest(failure=failure), patch.object(launch.subprocess, 'Popen', side_effect=started), \
                        patch.object(launch.subprocess, 'run'), patch.object(launch, 'simctl') as simctl:
                    with self.assertRaisesRegex(RuntimeError, 'Standalone startup failed'):
                        launch.launch_and_wait('test-sim', 'bundle', Path(scratch), 'fresh')
                    simctl.assert_called_once_with('io', 'test-sim', 'screenshot', str(Path(scratch) / 'failure-fresh.png'))

    def test_first_launch_and_relaunch_use_different_storage_flags(self):
        with tempfile.TemporaryDirectory() as scratch:
            output = Path(scratch)
            process = Mock()
            process.poll.return_value = None

            def started(*args, **kwargs):
                kwargs['stdout'].write('[SG.Launch] Standalone login UI visible\n')
                kwargs['stdout'].flush()
                return process

            with patch.object(launch.subprocess, 'Popen', side_effect=started) as popen, \
                    patch.object(launch.subprocess, 'run'), patch.object(launch, 'validate_screenshot') as validate_screenshot:
                for attempt, expected in [('fresh', '1'), ('relaunch', '0')]:
                    launch.launch_and_wait('test-sim', 'bundle', output, attempt)
                    self.assertEqual(popen.call_args.kwargs['env']['SIMCTL_CHILD_SG_TEST_LOCAL_STORAGE'], expected)
                    self.assertEqual(popen.call_args.kwargs['env']['SIMCTL_CHILD_SG_TEST_LAUNCH_CHECK'], '1')
                    validate_screenshot.assert_called_once_with(output / f'login-{attempt}.png', attempt)
                    validate_screenshot.reset_mock()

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
