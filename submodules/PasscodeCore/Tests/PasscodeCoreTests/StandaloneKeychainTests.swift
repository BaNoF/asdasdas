import XCTest
@testable import PasscodeCore

final class StandaloneKeychainTests: XCTestCase {
    func testStandaloneUsesTheActualSigningAccessGroup() throws {
        let environment = PasscodeEnvironment()
        try environment.configure(PasscodeConfiguration(appGroupIdentifier: "group.org.telegram.tests", processRole: .mainApp, usePrivateKeychain: true), privateAccessGroup: { "NEWTEAM.resigned.bundle" })
        XCTAssertEqual(try environment.sharedAccessGroup(), "NEWTEAM.resigned.bundle")
        XCTAssertEqual(try environment.privateAccessGroup(), "NEWTEAM.resigned.bundle")
    }

    func testExtensionsCannotUseStandaloneKeychain() {
        let environment = PasscodeEnvironment()
        XCTAssertThrowsError(try environment.configure(PasscodeConfiguration(appGroupIdentifier: "group.org.telegram.tests", processRole: .appExtension, usePrivateKeychain: true)))
    }

    func testSharedModeKeepsItsExistingAccessGroup() throws {
        let environment = PasscodeEnvironment()
        try environment.configure(PasscodeConfiguration(appGroupIdentifier: "group.org.telegram.tests", processRole: .mainApp), privateAccessGroup: { "TEAM.org.telegram.tests" })
        XCTAssertEqual(try environment.sharedAccessGroup(), "group.org.telegram.tests")
    }

    func testUnavailablePrivateKeychainDoesNotBecomeAnEmptyCredential() throws {
        let environment = PasscodeEnvironment()
        try environment.configure(PasscodeConfiguration(appGroupIdentifier: "group.org.telegram.tests", processRole: .mainApp, usePrivateKeychain: true), privateAccessGroup: { nil })
        XCTAssertThrowsError(try environment.sharedAccessGroup())
    }
}
