// swift-tools-version: 6.0
import PackageDescription
let package = Package(name: "SwiftPython-iOS", platforms: [.iOS("26.0")],
    products: [
        .library(name: "SwiftPythonRuntime", targets: ["SwiftPythonRuntime", "SwiftPythonEngine", "Python"]),
        .library(name: "SwiftPythonNativeInterop", targets: ["SwiftPythonNativeInterop", "SwiftPythonRuntime", "SwiftPythonEngine", "Python"]),
        .library(name: "SwiftPythonMetalInterop", targets: ["SwiftPythonMetalInterop", "SwiftPythonRuntime", "SwiftPythonEngine", "Python"]),
        .library(name: "SwiftPythonWorkerService", targets: ["SwiftPythonWorkerService", "SwiftPythonRuntime", "SwiftPythonEngine", "Python"])
    ],
    targets: [
        .binaryTarget(name: "SwiftPythonRuntime", path: "SwiftPythonRuntime.xcframework"),
        .binaryTarget(name: "SwiftPythonEngine", path: "SwiftPythonEngine.xcframework"),
        .binaryTarget(name: "SwiftPythonNativeInterop", path: "SwiftPythonNativeInterop.xcframework"),
        .binaryTarget(name: "SwiftPythonMetalInterop", path: "SwiftPythonMetalInterop.xcframework"),
        .binaryTarget(name: "SwiftPythonWorkerService", path: "SwiftPythonWorkerService.xcframework"),
        .binaryTarget(name: "Python", path: "Python.xcframework")
    ])
