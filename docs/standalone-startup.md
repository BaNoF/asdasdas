# Unsigned app startup

An IPA re-signed by Feather may have no access to `group.<bundle id>`. The
unsigned main app opts into `SGAllowLocalStorage` through a Bazel plist fragment.
Signed builds and extensions do not opt in.

The main app uses its shared container when available. Otherwise it creates
`Library/Application Support/Swiftgram` in its own data container. Once this
directory exists, subsequent launches keep using it, including after a new
signature adds App Groups. Recovery and Swiftgram logs resolve the same root.
There is no automatic database migration or account deletion.
Settings that normally use the shared defaults suite use standard app defaults
in standalone mode.

Standalone storage uses the actual default keychain access group returned by
Security, including after the signing bundle identifier changes. Passcode and
wallet secrets remain in Keychain with their existing accessibility and biometric
policies. Extensions cannot open this private database or its passcode records;
sharing with widgets, Siri, Share and notification extensions requires matching
App Group entitlements. Push delivery also requires a working push entitlement.

Codemagic runs storage unit tests, builds `release_sim_arm64`, and installs that
IPA on a disposable simulator before building the device IPA. The first launch
forces the standalone path; the second uses normal container selection. Both
must attach the login controller to a window and successfully read the passcode
keychain. The check also requires account metadata and the same 48-byte database
key across launches. A crash or 90-second timeout fails the workflow. Only the
newly created simulator is installed on or deleted.

The launch check writes console logs, two screenshots, `launch.mp4`, and a result
under `build/launch-check`. Expected recording: startup transitions to the login
screen, the screen contains visible controls, and relaunch returns to the same
screen without remaining blank or displaying an initialization error. For a
visual review on macOS, extract recorded frames with:

```sh
python3 tools/animation_sheet.py build/launch-check/launch.mp4 build/launch-check/frames
```

The simulator check does not verify Feather's final signature, device-specific
behavior, login to a real account, push delivery, or visual correctness. Those
claims require the signed device build and inspection of the recorded frames.
