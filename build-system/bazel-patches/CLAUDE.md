# Patches to external repositories

`MODULE.bazel` applies registry patches in this directory. Codemagic applies the unsigned-device patch to the
local rules_apple submodule after initializing submodules.

## `rules-apple-unsigned-device.patch`

The pinned rules_apple requires a provisioning profile for device apps and extensions even when signing is disabled.
This patch adds the opt-in `apple.skip_provisioning_profiles` feature to `ios_application` and `ios_extension`.
`Make.py build --disableProvisioningProfiles` passes it together with `disable_legacy_signing` and the existing
Telegram flag that removes profile attributes. All three are needed for an unsigned device IPA with extensions.

Codemagic applies the patch idempotently. For a local unsigned device build, apply it first:

```sh
git -C build-system/bazel-rules/rules_apple apply "$PWD/build-system/bazel-patches/rules-apple-unsigned-device.patch"
```

Ordinary signed builds do not enable the feature and still require profiles. Keep the patch in the parent repository;
do not change the rules_apple submodule pointer to an unpublished commit.

## `xctestrunner-collect-test-diagnostics.patch`

rules_apple's `ios_test_runner` drives xcodebuild through xctestrunner, which passes `-collect-test-diagnostics=never`.
xcodebuild reads that `=` spelling as a build setting and silently ignores it (`-collect-test-diagnostics=bogus` is
accepted; `-collect-test-diagnostics bogus` is rejected), so diagnostics stay `on-failure` and every failing run ends in
`simctl diagnose -l -b --timeout=600 …`, which can hold the run for up to 10 minutes after its last test (and the
timeout stops while the Mac sleeps). The patch passes the flag and its value as two arguments. An xctestrunner bump that
no longer matches the patch fails the build rather than quietly bringing the stall back.

**If a failing run still stalls after its `Test Suite … failed` line:** `pgrep -fl "simctl diagnose"`. A hit means the
patch is not in effect; killing that process is safe (it only collects logs) and the run returns at once with its real
result. Scripts that call xcodebuild themselves pass `-collect-test-diagnostics never`, as two arguments.
