// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "ClashCoachAI",
    platforms: [
        .iOS(.v17),
        .macOS(.v14)
    ],
    products: [
        .executable(name: "ClashCoachAI", targets: ["ClashCoachAI"])
    ],
    targets: [
        .executableTarget(
            name: "ClashCoachAI",
            path: "Sources",
            resources: [
                .process("Assets.xcassets")
            ]
        )
    ]
)
