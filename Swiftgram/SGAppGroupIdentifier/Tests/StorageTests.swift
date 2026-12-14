import Foundation
import XCTest
@testable import SGAppGroupIdentifier

final class StorageTests: XCTestCase {
    private var directory: URL!
    private var localURL: URL { self.directory.appendingPathComponent("local", isDirectory: true) }
    private var sharedURL: URL { self.directory.appendingPathComponent("shared", isDirectory: true) }

    override func setUpWithError() throws {
        self.directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: self.directory, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try FileManager.default.removeItem(at: self.directory)
    }

    func testSharedContainerIsPreferredOnFirstLaunch() throws {
        let result = try sgResolveAppStorageURL(allowLocalStorage: true, localURL: self.localURL, sharedURL: { self.sharedURL })
        XCTAssertEqual(result, self.sharedURL)
        XCTAssertFalse(FileManager.default.fileExists(atPath: self.localURL.path))
    }

    func testUnsignedAppCreatesPersistentLocalStorage() throws {
        let result = try sgResolveAppStorageURL(allowLocalStorage: true, localURL: self.localURL, sharedURL: { nil })
        XCTAssertEqual(result, self.localURL)
        let database = result.appendingPathComponent("account-test")
        try Data("account".utf8).write(to: database)
        let nextLaunch = try sgResolveAppStorageURL(allowLocalStorage: true, localURL: self.localURL, sharedURL: { self.sharedURL })
        XCTAssertEqual(nextLaunch, result)
        XCTAssertEqual(try Data(contentsOf: nextLaunch.appendingPathComponent("account-test")), Data("account".utf8))
    }

    func testSignedAppsAndExtensionsCannotFallBack() {
        XCTAssertThrowsError(try sgResolveAppStorageURL(allowLocalStorage: false, localURL: self.localURL, sharedURL: { nil }))
        XCTAssertFalse(FileManager.default.fileExists(atPath: self.localURL.path))
    }

    func testOnlyTheUnsignedMainAppCanUsePrivateStorage() {
        #if SG_ALLOW_LOCAL_STORAGE
        XCTAssertTrue(sgAllowsLocalStorage(bundlePath: "/Payload/Resigned.app"))
        #else
        XCTAssertFalse(sgAllowsLocalStorage(bundlePath: "/Payload/Resigned.app"))
        #endif
        XCTAssertFalse(sgAllowsLocalStorage(bundlePath: "/Payload/Resigned.app/PlugIns/Widget.appex"))
        XCTAssertFalse(sgAllowsLocalStorage(bundlePath: ""))
    }

    func testEstablishedLocalStorageDoesNotProbeAppGroups() throws {
        try FileManager.default.createDirectory(at: self.localURL, withIntermediateDirectories: true)
        let result = try sgResolveAppStorageURL(allowLocalStorage: true, localURL: self.localURL, sharedURL: {
            XCTFail("Existing local storage must not resolve an App Group")
            return self.sharedURL
        })
        XCTAssertEqual(result, self.localURL)
    }

    func testSignedAppIgnoresPreviousStandaloneDirectory() throws {
        try FileManager.default.createDirectory(at: self.localURL, withIntermediateDirectories: true)
        let result = try sgResolveAppStorageURL(allowLocalStorage: false, localURL: self.localURL, sharedURL: { self.sharedURL })
        XCTAssertEqual(result, self.sharedURL)
        XCTAssertThrowsError(try sgResolveAppStorageURL(allowLocalStorage: false, localURL: self.localURL, sharedURL: { nil }))
    }

    func testUnwritableStorageDoesNotSelectAnotherDatabase() throws {
        try Data().write(to: self.localURL)
        XCTAssertThrowsError(try sgResolveAppStorageURL(allowLocalStorage: true, localURL: self.localURL, sharedURL: { self.sharedURL }))
    }

    func testMissingApplicationSupportFails() {
        XCTAssertThrowsError(try sgResolveAppStorageURL(allowLocalStorage: true, localURL: nil, sharedURL: { nil }))
    }
}
