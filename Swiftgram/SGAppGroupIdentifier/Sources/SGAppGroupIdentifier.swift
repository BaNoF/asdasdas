import Foundation

public let FALLBACK_BASE_BUNDLE_ID: String = "app.swiftgram.ios"

public func sgBaseBundleIdentifier() -> String {
    let baseBundleId: String
    if let bundleId: String = Bundle.main.bundleIdentifier {
        if Bundle.main.bundlePath.hasSuffix(".appex") {
            if let lastDotRange: Range<String.Index> = bundleId.range(of: ".", options: [.backwards]) {
                baseBundleId = String(bundleId[..<lastDotRange.lowerBound])
            } else {
                baseBundleId = FALLBACK_BASE_BUNDLE_ID
            }
        } else {
            baseBundleId = bundleId
        }
    } else {
        baseBundleId = FALLBACK_BASE_BUNDLE_ID
    }
    return baseBundleId
}

public func sgAppGroupIdentifier() -> String {
    let result: String = "group.\(sgBaseBundleIdentifier())"
    
    #if DEBUG
    print("APP_GROUP_IDENTIFIER: \(result)")
    #endif
    
    return result
}

func sgAllowsLocalStorage(bundlePath: String) -> Bool {
    #if SG_ALLOW_LOCAL_STORAGE
    guard bundlePath.hasSuffix(".app") else {
        return false
    }
    NSLog("[SG.Launch] Standalone storage enabled for main app")
    return true
    #else
    return false
    #endif
}

private let allowsLocalStorage = sgAllowsLocalStorage(bundlePath: Bundle.main.bundlePath)

public func sgAppStorageURL() throws -> URL {
    let fileManager = FileManager.default
    let localURL = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?.appendingPathComponent("Swiftgram", isDirectory: true)

    return try sgResolveAppStorageURL(allowLocalStorage: allowsLocalStorage, localURL: localURL, sharedURL: {
        #if targetEnvironment(simulator)
        if allowsLocalStorage && ProcessInfo.processInfo.environment["SG_TEST_LOCAL_STORAGE"] == "1" {
            return nil
        }
        #endif
        #if canImport(Darwin)
        return fileManager.containerURL(forSecurityApplicationGroupIdentifier: sgAppGroupIdentifier())
        #else
        return nil
        #endif
    }, fileManager: fileManager)
}

func sgResolveAppStorageURL(allowLocalStorage: Bool, localURL: URL?, sharedURL: () -> URL?, fileManager: FileManager = .default) throws -> URL {
    // Keep the chosen database across launches even if a later signature gains
    // App Groups. Silently changing containers would look like a lost account.
    if allowLocalStorage, let localURL, fileManager.fileExists(atPath: localURL.path) {
        try fileManager.createDirectory(at: localURL, withIntermediateDirectories: true)
        return localURL
    }
    if let sharedURL = sharedURL() {
        return sharedURL
    }
    guard allowLocalStorage, let localURL else {
        throw NSError(domain: "SG.Storage", code: 1, userInfo: [NSLocalizedDescriptionKey: "The shared app container is unavailable. Unlock the device and restart the app."])
    }
    try fileManager.createDirectory(at: localURL, withIntermediateDirectories: true)
    NSLog("[SG.Launch] Using standalone app storage")
    return localURL
}

public func sgUsesLocalStorage(_ url: URL) -> Bool {
    guard let supportURL = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else {
        return false
    }
    return url.standardizedFileURL == supportURL.appendingPathComponent("Swiftgram", isDirectory: true).standardizedFileURL
}

public func sgSharedUserDefaults() -> UserDefaults? {
    guard let storageURL = try? sgAppStorageURL() else {
        return nil
    }
    if sgUsesLocalStorage(storageURL) {
        return .standard
    }
    return UserDefaults(suiteName: sgAppGroupIdentifier())
}
