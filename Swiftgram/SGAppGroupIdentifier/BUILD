load("@build_bazel_rules_swift//swift:swift.bzl", "swift_library")

swift_library(
    name = "SGAppGroupIdentifier",
    module_name = "SGAppGroupIdentifier",
    srcs = glob([
        "Sources/**/*.swift",
    ]),
    copts = [
        "-warnings-as-errors",
    ] + select({
        "//Telegram:disableProvisioningProfilesSetting": ["-DSG_ALLOW_LOCAL_STORAGE"],
        "//conditions:default": [],
    }),
    deps = [
    ],
    visibility = [
        "//visibility:public",
    ],
)
