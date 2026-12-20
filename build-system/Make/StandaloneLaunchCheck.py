#!/usr/bin/env python3
"""Run the standalone release app twice on a disposable iOS simulator."""

import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import signal
import struct
import subprocess
import tempfile
import time
import zipfile
import zlib


PREFERRED_SIMULATOR_DEVICE_TYPE = 'com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro-Max'
MINIMUM_SIMULATOR_IPHONE_GENERATION = 16


def simctl(*args, **kwargs):
    return subprocess.run(['xcrun', 'simctl', *args], check=True, **kwargs)


def _iphone_generation(device):
    identity = f"{device.get('name', '')} {device.get('identifier', '')}"
    match = re.search(r'\biPhone[\s-]?(\d+)\b', identity, re.IGNORECASE)
    return int(match.group(1)) if match else -1


def _iphone_variant_rank(device):
    identity = f"{device.get('name', '')} {device.get('identifier', '')}".casefold().replace('-', ' ')
    if 'pro max' in identity:
        return 3
    if re.search(r'\bpro\b', identity):
        return 2
    if re.search(r'\bplus\b', identity):
        return 1
    return 0


def _iphone_selection_rank(device):
    return (
        device.get('identifier') == PREFERRED_SIMULATOR_DEVICE_TYPE,
        _iphone_generation(device),
        _iphone_variant_rank(device),
        device.get('identifier', ''),
    )


def simulator_candidates():
    runtimes = json.loads(simctl('list', 'runtimes', '-j', capture_output=True, text=True).stdout)['runtimes']
    runtimes = [r for r in runtimes if r.get('isAvailable') and r['identifier'].startswith('com.apple.CoreSimulator.SimRuntime.iOS-')]
    if not runtimes:
        raise RuntimeError('No available iOS simulator runtime')
    runtimes.sort(key=lambda r: tuple(int(v) for v in r['version'].split('.')), reverse=True)

    types = json.loads(simctl('list', 'devicetypes', '-j', capture_output=True, text=True).stdout)['devicetypes']
    phones = [d for d in types if d.get('productFamily') == 'iPhone'
              and _iphone_generation(d) >= MINIMUM_SIMULATOR_IPHONE_GENERATION]
    if not phones:
        raise RuntimeError(f'No iPhone {MINIMUM_SIMULATOR_IPHONE_GENERATION} or newer simulator device type is installed')
    phones.sort(key=_iphone_selection_rank, reverse=True)

    # CoreSimulator's min/max runtime metadata can claim a pairing is valid even
    # when `simctl create` rejects it. Try the preferred device/runtime pairs in
    # order and use CoreSimulator itself as the source of truth.
    return [(runtime['identifier'], phone['identifier']) for runtime in runtimes for phone in phones]


def create_simulator(runtime, device_type):
    try:
        result = simctl('create', 'Swiftgram standalone launch check', device_type, runtime,
                        capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        details = (error.stderr or error.stdout or '').strip()
        message = f'Could not create {device_type} simulator with {runtime}'
        if details:
            message += f': {details}'
        raise RuntimeError(message) from error
    udid = result.stdout.strip()
    if not udid:
        raise RuntimeError(f'xcrun simctl create returned no device identifier for {device_type} with {runtime}')
    return udid


def create_compatible_simulator():
    failures = []
    for runtime, device_type in simulator_candidates():
        try:
            udid = create_simulator(runtime, device_type)
            return runtime, device_type, udid
        except RuntimeError as error:
            error_text = str(error).casefold()
            if 'incompatible device' not in error_text and 'code=403' not in error_text:
                raise
            print(f'Simulator candidate {device_type} is incompatible with {runtime}; trying the next one')
            failures.append(f'{device_type} with {runtime}: {error}')

    attempted = '\n'.join(f'  - {failure}' for failure in failures)
    raise RuntimeError(
        f'CoreSimulator could not create any iPhone {MINIMUM_SIMULATOR_IPHONE_GENERATION} or newer '
        f'device/runtime pairing. Tried {len(failures)} pairings:\n{attempted}'
    )


def preflight_simulator():
    runtime, device_type, udid = create_compatible_simulator()
    try:
        display_name = device_type.rsplit('.', 1)[-1].replace('-', ' ')
        print(f'Simulator preflight passed: {display_name} can be created with {runtime}')
    finally:
        subprocess.run(['xcrun', 'simctl', 'delete', udid], check=False)


def validate_bundle_info(info, platform):
    if info.get('SGAllowLocalStorage') is not True:
        raise RuntimeError('Unsigned app is missing SGAllowLocalStorage')
    if platform not in info.get('CFBundleSupportedPlatforms', []):
        raise RuntimeError(f'Expected an IPA for {platform}')


def _png_luminance_samples(path):
    data = Path(path).read_bytes()
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise RuntimeError(f'Expected a PNG screenshot: {path}')
    width = height = bit_depth = color_type = None
    image_data = bytearray()
    offset = 8
    while offset < len(data):
        length = struct.unpack('>I', data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        chunk = data[offset + 8:offset + 8 + length]
        offset += 12 + length
        if kind == b'IHDR':
            width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack('>IIBBBBB', chunk)
            if bit_depth != 8 or compression != 0 or filter_method != 0 or interlace != 0:
                raise RuntimeError(f'Unsupported PNG screenshot format: {path}')
            if color_type not in (0, 2, 4, 6):
                raise RuntimeError(f'Unsupported PNG screenshot color type: {color_type}')
        elif kind == b'IDAT':
            image_data.extend(chunk)
        elif kind == b'IEND':
            break
    if width is None or height is None:
        raise RuntimeError(f'PNG screenshot has no header: {path}')
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
    stride = width * channels
    decoded = zlib.decompress(bytes(image_data))
    if len(decoded) != height * (stride + 1):
        raise RuntimeError(f'PNG screenshot data is truncated: {path}')
    x_start = width // 20
    x_end = width - x_start
    y_start = height * 12 // 100
    y_end = height * 88 // 100
    step = max(1, min(width, height) // 360)
    previous = bytearray(stride)
    samples = []
    cursor = 0
    for y in range(height):
        filter_type = decoded[cursor]
        cursor += 1
        row = bytearray(decoded[cursor:cursor + stride])
        cursor += stride
        for index in range(stride):
            left = row[index - channels] if index >= channels else 0
            above = previous[index]
            above_left = previous[index - channels] if index >= channels else 0
            if filter_type == 1:
                row[index] = (row[index] + left) & 0xff
            elif filter_type == 2:
                row[index] = (row[index] + above) & 0xff
            elif filter_type == 3:
                row[index] = (row[index] + ((left + above) // 2)) & 0xff
            elif filter_type == 4:
                estimate = left + above - above_left
                left_distance = abs(estimate - left)
                above_distance = abs(estimate - above)
                diagonal_distance = abs(estimate - above_left)
                predictor = left if left_distance <= above_distance and left_distance <= diagonal_distance else above if above_distance <= diagonal_distance else above_left
                row[index] = (row[index] + predictor) & 0xff
            elif filter_type != 0:
                raise RuntimeError(f'Unsupported PNG filter: {filter_type}')
        if y_start <= y < y_end and y % step == 0:
            for x in range(x_start, x_end, step):
                pixel = x * channels
                if color_type == 0:
                    luminance = row[pixel]
                elif color_type == 2:
                    luminance = (299 * row[pixel] + 587 * row[pixel + 1] + 114 * row[pixel + 2]) // 1000
                elif color_type == 4:
                    luminance = row[pixel]
                else:
                    alpha = row[pixel + 3]
                    luminance = (299 * row[pixel] + 587 * row[pixel + 1] + 114 * row[pixel + 2]) * alpha // 255000
                samples.append(luminance)
        previous = row
    return samples


def validate_screenshot(path, attempt):
    samples = _png_luminance_samples(path)
    if not samples:
        raise RuntimeError(f'No app-content pixels were sampled in {path}')
    minimum = min(samples)
    maximum = max(samples)
    mean = sum(samples) / len(samples)
    variance = sum((value - mean) ** 2 for value in samples) / len(samples)
    if maximum <= 12 or maximum - minimum <= 12 or variance <= 24:
        raise RuntimeError(f'Login screenshot for {attempt} appears blank in the app content region: {path}')


def check_device_archive(ipa):
    with zipfile.ZipFile(ipa) as archive:
        plists = [name for name in archive.namelist()
                  if name.startswith('Payload/') and name.endswith('.app/Info.plist') and name.count('/') == 2]
        if len(plists) != 1:
            raise RuntimeError('Expected one main app Info.plist')
        info = plistlib.loads(archive.read(plists[0]))
        validate_bundle_info(info, 'iPhoneOS')
        app = Path(plists[0]).parent
        marker = b'[SG.Launch] Standalone storage enabled for main app'
        for framework in ('TelegramCoreFramework', 'TelegramUIFramework'):
            binary = f'{app}/Frameworks/{framework}.framework/{framework}'
            if binary in archive.namelist() and marker in archive.read(binary):
                break
        else:
            raise RuntimeError('Device IPA is missing compiled standalone storage support')
    print('Device IPA: standalone storage code and device platform verified')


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
                if '[SG.Launch] Startup failed:' in text or '[SG.Launch] Standalone keychain check failed:' in text:
                    simctl('io', udid, 'screenshot', str(output / f'failure-{attempt}.png'))
                    raise RuntimeError(f'Standalone startup failed; see {log_path}')
                if process.poll() is not None:
                    raise RuntimeError(f'App exited before login was visible; see {log_path}')
                if '[SG.Launch] Standalone login UI visible' in text:
                    screenshot = output / f'login-{attempt}.png'
                    simctl('io', udid, 'screenshot', str(screenshot))
                    validate_screenshot(screenshot, attempt)
                    return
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
        runtime, device_type, udid = create_compatible_simulator()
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
    parser.add_argument('ipa', type=Path, nargs='?')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--device-archive-only', action='store_true')
    parser.add_argument('--preflight-simulator', action='store_true')
    args = parser.parse_args()
    if args.preflight_simulator:
        if args.ipa is not None or args.output is not None or args.device_archive_only:
            parser.error('--preflight-simulator cannot be combined with IPA-check options')
        preflight_simulator()
    elif args.ipa is None:
        parser.error('ipa is required unless --preflight-simulator is used')
    elif args.device_archive_only:
        if args.output is not None:
            parser.error('--output cannot be combined with --device-archive-only')
        check_device_archive(args.ipa.resolve())
    elif args.output is None:
        parser.error('--output is required for a simulator launch check')
    else:
        check(args.ipa.resolve(), args.output.resolve())
