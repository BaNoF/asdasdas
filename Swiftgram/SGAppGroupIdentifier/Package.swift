// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "SGAppGroupIdentifier",
    platforms: [.macOS(.v10_15), .iOS(.v13)],
    products: [.library(name: "SGAppGroupIdentifier", targets: ["SGAppGroupIdentifier"])],
    targets: [
        .target(name: "SGAppGroupIdentifier", path: "Sources"),
        .testTarget(name: "SGAppGroupIdentifierTests", dependencies: ["SGAppGroupIdentifier"], path: "Tests")
    ]
)
