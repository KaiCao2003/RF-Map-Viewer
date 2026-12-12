// swift-tools-version: 5.9

import PackageDescription

let package = Package(
    name: "RFMappingSwiftUI",
    platforms: [
        .macOS("15.0")
    ],
    products: [
        .executable(name: "RFMappingSwiftUI", targets: ["ViewerLauncher"])
    ],
    targets: [
        // Keep the async executable entry point out of SwiftPM's test runner.
        .executableTarget(name: "ViewerLauncher", dependencies: ["RFMappingSwiftUI"]),
        .target(name: "RFMappingSwiftUI", linkerSettings: [.linkedLibrary("z")]),
        .testTarget(
            name: "RFMappingSwiftUITests",
            dependencies: ["RFMappingSwiftUI"],
            path: "Tests/RFMappingSwiftUITests",
            resources: [.copy("Fixtures")]
        )
    ]
)
