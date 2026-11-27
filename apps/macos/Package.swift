// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "PrismMacOS",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "PrismMacOS", targets: ["PrismMacOS"])
    ],
    targets: [
        .executableTarget(name: "PrismMacOS"),
        .testTarget(name: "PrismMacOSTests", dependencies: ["PrismMacOS"])
    ]
)
