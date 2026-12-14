"""Check signing options passed to Bazel without requiring Xcode."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

import Make


class UnsignedBuildTests(unittest.TestCase):
    def build_command(self, configuration, unsigned):
        with patch.object(Make, 'BuildEnvironment', return_value=SimpleNamespace(bazel_path='bazel')):
            command = Make.BazelCommandLine('bazel', False, False, None)
        command.set_configuration(configuration)
        command.set_build_number(1)
        if unsigned:
            command.set_disable_provisioning_profiles()
        with patch.object(Make, 'call_executable') as invoke:
            command.invoke_build()
        return invoke.call_args.args[0]

    def test_unsigned_device_disables_profiles_and_signing(self):
        args = self.build_command('release_arm64', unsigned=True)
        self.assertIn('Telegram/Swiftgram', args)
        self.assertIn('--ios_multi_cpus=arm64', args)
        self.assertIn('--//Telegram:disableProvisioningProfiles', args)
        self.assertIn('--features=apple.skip_provisioning_profiles', args)
        self.assertIn('--features=disable_legacy_signing', args)

    def test_signed_device_keeps_signing(self):
        args = self.build_command('release_arm64', unsigned=False)
        self.assertNotIn('--//Telegram:disableProvisioningProfiles', args)
        self.assertNotIn('--features=apple.skip_provisioning_profiles', args)
        self.assertNotIn('--features=disable_legacy_signing', args)

    def test_simulator_keeps_ad_hoc_signing_without_profiles(self):
        for configuration in ('debug_sim_arm64', 'release_sim_arm64'):
            with self.subTest(configuration=configuration):
                args = self.build_command(configuration, unsigned=True)
                self.assertIn('--ios_multi_cpus=sim_arm64', args)
                self.assertIn('--//Telegram:disableProvisioningProfiles', args)
                self.assertIn('--features=apple.skip_provisioning_profiles', args)
                self.assertNotIn('--features=disable_legacy_signing', args)
