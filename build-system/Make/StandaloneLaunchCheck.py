#!/usr/bin/env python3
"""Run the unsigned release app twice on a disposable iOS simulator."""

import argparse
import json
import os
from pathlib import Path
import plistlib
import signal
import subprocess
import tempfile
import time
import zipfile


def simctl(*args, **kwargs):
    return subprocess.run(['xcrun', 'simctl', *args], check=True, **kwargs)


def simulator_configuration():
    runtimes = json.loads(simctl('list', 'runtimes', '-j', capture_output=True, text=True).stdout)['runtimes']
    runtimes = [r for r in runtimes if r.get('isAvailable') and r['identifier'].startswith('com.apple.CoreSimulator.SimRuntime.iOS-')]
    if not runtimes:
        raise RuntimeError('No available iOS simulator runtime')
    runtime = max(runtimes, key=lambda r: tuple(int(v) for v in r['version'].split('.')))
    types = json.loads(simctl('list', 'devicetypes', '-j', capture_output=True, text=True).stdout)['devicetypes']
    version = [int(v) for v in runtime['version'].split('.')]
    runtime_version = (version[0] << 16) | (version[1] << 8) | (version[2] if len(version) > 2 else 0)
    phones = [d for d in types if d.get('productFamily') == 'iPhone'
              and d.get('minRuntimeVersion', 0) <= runtime_version <= d.get('maxRuntimeVersion', 0xffffffff)]
    if not phones:
        raise RuntimeError('No iPhone device type supports the available runtime')
    return runtime['identifier'], phones[-1]['identifier']


def validate_bundle_info(info, platform):
    if info.get('SGAllowLocalStorage') is not True:
        raise RuntimeError('Unsigned app is missing SGAllowLocalStorage')
    if platform not in info.get('CFBundleSupportedPlatforms', []):
        raise RuntimeError(f'Expected an IPA for {platform}')


def check_device_archive(ipa):
    with zipfile.ZipFile(ipa) as archive:
        plists = [name for name in archive.namelist()
                  if name.startswith('Payload/') and name.endswith('.app/Info.plist') and name.count('/') == 2]
        if len(plists) != 1:
            raise RuntimeError('Expected one main app Info.plist')
        info = plistlib.loads(archive.read(plists[0]))
    validate_bundle_info(info, 'iPhoneOS')
    print('Device IPA: standalone storage enabled; device platform verified')


def launch_and_wait(udid, bundle_id, output, attempt):
    log_path = output / f'launch-{attempt}.log'
    env = dict(os.environ, SIMCTL_CHILD_SG_TEST_LAUNCH_CHECK='1',
               SIMCTL_CHILD_SG_TEST_LOCAL_STORAGE='1' if attempt == 'fresh' else '0')
    with log_path.open('w') as log:
        process = subprocess.Popen(['xcrun', 'simctl', 'launch', '--terminate-running-process', '--console', udid, bundle_id],
                                   env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                text = log_path.read_text(errors='replace')
                if '[SG.Launch] Standalone login UI visible' in text:
                    simctl('io', udid, 'screenshot', str(output / f'login-{attempt}.png'))
                    return
                if process.poll() is not None:
                    raise RuntimeError(f'App exited before login was visible; see {log_path}')
                time.sleep(0.25)
            simctl('io', udid, 'screenshot', str(output / f'timeout-{attempt}.png'))
            raise RuntimeError(f'Login was not visible within 90 seconds; see {log_path}')
        finally:
            subprocess.run(['xcrun', 'simctl', 'terminate', udid, bundle_id], check=False)
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def check(ipa, output):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='swiftgram-launch-') as scratch:
        stage = Path(scratch)
        with zipfile.ZipFile(ipa) as archive:
            archive.extractall(stage)
        apps = list((stage / 'Payload').glob('*.app'))
        if len(apps) != 1:
            raise RuntimeError('Expected one app in simulator IPA')
        app = apps[0]
        with (app / 'Info.plist').open('rb') as file:
            info = plistlib.load(file)
        validate_bundle_info(info, 'iPhoneSimulator')
        # zipfile does not restore executable mode bits.
        for path in app.rglob('*'):
            if path.is_file():
                with path.open('rb') as file:
                    magic = file.read(4)
                if magic in (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe'):
                    path.chmod(path.stat().st_mode | 0o111)
        runtime, device_type = simulator_configuration()
        udid = simctl('create', 'Swiftgram standalone launch check', device_type, runtime, capture_output=True, text=True).stdout.strip()
        recording = None
        record_log = None
        try:
            simctl('boot', udid)
            simctl('bootstatus', udid, '-b')
            simctl('install', udid, str(app))
            record_log_path = output / 'recording.log'
            record_log = record_log_path.open('w')
            recording = subprocess.Popen(['xcrun', 'simctl', 'io', udid, 'recordVideo', '--codec=h264', '--force', str(output / 'launch.mp4')],
                                         stdout=record_log, stderr=subprocess.STDOUT)
            record_deadline = time.monotonic() + 10
            while 'Recording started' not in record_log_path.read_text(errors='replace'):
                if recording.poll() is not None or time.monotonic() >= record_deadline:
                    raise RuntimeError('Simulator recording did not start; see recording.log')
                time.sleep(0.1)
            bundle_id = info['CFBundleIdentifier']
            launch_and_wait(udid, bundle_id, output, 'fresh')
            container = Path(simctl('get_app_container', udid, bundle_id, 'data', capture_output=True, text=True).stdout.strip())
            root = container / 'Library/Application Support/Swiftgram/telegram-data'
            key = (root / '.tempkey').read_bytes()
            if len(key) != 48 or not (root / 'accounts-metadata/atomic-state').is_file():
                raise RuntimeError('Local account storage was not initialized')
            # Relaunch without forcing the fallback, to check stable container selection.
            launch_and_wait(udid, bundle_id, output, 'relaunch')
            if (root / '.tempkey').read_bytes() != key:
                raise RuntimeError('Database encryption key changed across launches')
            (output / 'result.txt').write_text('PASS: login visible on first launch and relaunch; local database and encryption key persisted.\n')
        finally:
            if recording is not None:
                if recording.poll() is None:
                    recording.send_signal(signal.SIGINT)
                try:
                    recording.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    recording.kill()
                    recording.wait()
            if record_log is not None:
                record_log.close()
            subprocess.run(['xcrun', 'simctl', 'shutdown', udid], check=False)
            subprocess.run(['xcrun', 'simctl', 'delete', udid], check=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ipa', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--device-archive-only', action='store_true')
    args = parser.parse_args()
    if args.device_archive_only:
        check_device_archive(args.ipa.resolve())
    elif args.output is None:
        parser.error('--output is required for a simulator launch check')
    else:
        check(args.ipa.resolve(), args.output.resolve())
