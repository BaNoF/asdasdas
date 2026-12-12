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

// Only unsigned builds opt into standalone storage. Extensions must never open
// a separate account database when their shared container is unavailable.
public func sgAppStorageURL() throws -> URL {
    let fileManager = FileManager.default
    let isExtension = Bundle.main.bundlePath.hasSuffix(".appex")
    let allowsLocalStorage = Bundle.main.object(forInfoDictionaryKey: "SGAllowLocalStorage") as? Bool == true && !isExtension
    let localURL = fileManager.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?.appendingPathComponent("Swiftgram", isDirectory: true)
    #if targetEnvironment(simulator)
    let forceLocalStorage = allowsLocalStorage && ProcessInfo.processInfo.environment["SG_TEST_LOCAL_STORAGE"] == "1"
    #else
    let forceLocalStorage = false
    #endif

    return try sgResolveAppStorageURL(allowLocalStorage: allowsLocalStorage, localURL: localURL, forceLocalStorage: forceLocalStorage, sharedURL: {
        fileManager.containerURL(forSecurityApplicationGroupIdentifier: sgAppGroupIdentifier())
    }, fileManager: fileManager)
}

func sgResolveAppStorageURL(allowLocalStorage: Bool, localURL: URL?, forceLocalStorage: Bool = false, sharedURL: () -> URL?, fileManager: FileManager = .default) throws -> URL {
    // Keep the chosen database across launches even if a later signature gains
    // App Groups. Silently changing containers would look like a lost account.
    if allowLocalStorage, let localURL, forceLocalStorage || fileManager.fileExists(atPath: localURL.path) {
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
    if let storageURL = try? sgAppStorageURL(), sgUsesLocalStorage(storageURL) {
        return .standard
    }
    return UserDefaults(suiteName: sgAppGroupIdentifier())
}
