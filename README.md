# SwiftPython for iOS · Developer Preview

Run Python in a Swift app and move work to an app extension with its own
interpreter. This Swift package includes CPython 3.13.18 and its standard
library, SwiftPythonRuntime, SwiftPythonWorkerService and a complete Xcode project.

## Run FirstWorker

Use Xcode with the iOS 26 SDK on Apple silicon. Keep the unzipped folder
together. Open **Example/FirstWorker.xcodeproj**, choose the **FirstWorker**
scheme and an arm64 iPhone or iPad simulator running iOS 26 or later. Press Run.
The project already references the package. No package registry, Python
installation or project generator is required.

Your first worker computes 5050, reports its process ID and start time and
hands over to a new worker that computes 42. The app shuts down the pool
before displaying the results. See [the Swift code](Example/App/FirstWorker.swift).

For a physical device select your signing team on both targets. Use your own
reverse DNS ID in the project build setting DEMO_IDENTIFIER and the identical
host string in [Calculation.swift](Example/Worker/Calculation.swift). The host
identifier is a compile-time literal. Xcode expands the remaining identifiers.

## Use it in your app

1. In Xcode, add `https://github.com/mikhutchinson/SwiftPython-iOS.git`
   with **Exact Version** set to the value in [VERSION](VERSION).
   You can also add the unpacked **SwiftPython-iOS** folder as a local package.
   Set the app deployment target to iOS 26. Link **SwiftPythonRuntime** in
   the app. Xcode embeds the Python and SwiftPythonEngine frameworks.
2. Add a final Run Script phase to the app, after embedding extensions and
   frameworks. For Xcode's default remote checkout use
   `"${BUILD_DIR%/Build/Products}/SourcePackages/checkouts/SwiftPython-iOS/Integration/embed.sh"`.
   For a local package next to your project, use
   `"$SRCROOT/SwiftPython-iOS/Integration/embed.sh"`. Adjust that path for
   your layout. Clear **Based on dependency analysis**. Set **User Script
   Sandboxing** to No on the app target for this build step. Add
   `$(TARGET_BUILD_DIR)/$(WRAPPER_NAME)/python/lib` to **Output Files** so
   Xcode signs the app again after the script changes its resources.
   The phase owns the app's python/lib directory and signs the standard
   library modules. When upgrading an existing project, add this output
   and clean the build folder once. Without the output, automatic bytecode
   compilation stays disabled on Xcode builds.
3. For workers, use the included project as a template. Add an ExtensionKit
   extension, link **SwiftPythonWorkerService** there without embedding
   frameworks, and embed the extension in the containing app. Match the
   extension point name, host identifier, extension bundle ID, Info.plist
   entries and runpath settings shown in [project.yml](Example/project.yml).
   Enable extension point generation in the host. Configure the point before
   opening a pool. Shut the pool down on both success and error.
4. Build for arm64. Bundle your own application code and dependencies.
   Python runs in the app sandbox. Use Python APIs for local operations.
   For process identity, `from swiftpython import process` gives you
   `process.start_time_us()` and `process.lstart()` automatically. Both
   default to the calling process and accept a positive PID subject to OS
   access. They raise OSError when the system cannot supply a record.
   iOS does not provide arbitrary shell subprocesses.

## Worker memory and startup

SwiftPython checks an 8 MiB reserve by default on iOS before Python execution.
It uses worker reports automatically when choosing between eligible workers.
Keep using the default pool for a persistent namespace. For independent calls
whose globals and imports can be thrown away, declare that once on the pool.

```swift
var config = ProcessPoolConfiguration()
config.scheduling.allowsDiscardingWorkerState = true
let pool = try await PythonProcessPool(workers: 2, configuration: config, blasThreads: 1)
```

This allows a depleted idle worker to be replaced after a successful unpinned
value call. Keep stateful work on a dedicated worker. Explicit worker calls,
handles and reservations restrict recycling. One live worker must remain.
Do not rely on a new interpreter for every job. There is no automatic retry
of user code. If a single import exceeds the process allowance, adding workers
cannot split that import. An unexpected exit alone doesn't identify its cause.

**Size the extension inventory.** For N active workers, N identities leave no
spare. N+1 gives one alternative identity. To arm a standby at full occupancy,
embed and declare at least N+2 identities. The host needs two free at the time
it prepares a standby and can yield one to real demand. Other pools and launches
already in progress can consume those slots. A standby prepares the service
process. Python still needs to start.

**Replace a worker.** After the previous process has demonstrably exited,
an extension can reuse the same identity immediately. Two active workers can
run on two identities. SwiftPython serializes starts without adding a fixed
delay between them. Execution resumes only after the new interpreter passes
runtime validation and the worker completes its handshake. A busy system can
still delay or refuse a launch. Keep the pool alive across jobs when you need
to retain Python state. A replacement starts with fresh state.

`PythonWorkerExtensions.pendingLaunchDeferrals` reports SDK restart waits.
Extension launches do not schedule these waits. An empty snapshot says
nothing about interpreter readiness or available capacity.

**Compile immutable resources once.** The app's embed phase looks for CPython
3.13 in PATH, the standard framework installation or Homebrew on Apple silicon.
It compiles the standard library inside the app before signing. Python source
stays available. Without a compiler the default mode uses source. For
reproducible CI, set these Xcode build settings on the app target.

| Setting | Purpose |
| --- | --- |
| `SWIFTPYTHON_PYTHON313` | Absolute path to your trusted CPython 3.13 build interpreter |
| `SWIFTPYTHON_BYTECODE` | `required` fails the build if missing, `auto` uses a compiler if found, `off` skips compilation |
| `SWIFTPYTHON_BYTECODE_ROOTS` | Optional colon-separated resource directories relative to the app, e.g. `Resources/Python:Packages` |

Copy any extra packages before this phase. Only include immutable Python
resource trees with no symlinks. An explicit root requires a compiler.
The compiler regenerates unchecked-hash caches from source for this signed
bundle. Keep these caches out of writable locations. Clean the app build
when removing a package or changing its cache policy. Measure startup, peak
memory and installed size with your own dependency set.

## Object storage in iOS extensions

Preview 4 adds `ProcessPoolConfiguration.memoryPolicy`. New pools use
`.automatic`. A physical iOS worker with positive headroom below 64 MiB
at startup keeps up to 4 MiB of live Python object arenas in ordinary
memory first. Further arenas can use up to 64 MiB of temporary storage per
worker. Each file is unlinked and preallocated before mapping. SwiftPython
checks for space to leave 512 MiB free before each mapping. Insufficient
space, an unavailable directory or the mapping cap can return allocations
to RAM. Plan for concurrent workers, additional I/O and allocation failures.

**Upgrading from Preview 3** can put Python object contents on local storage.
Set the policy before creating the pool if this is unsuitable.

```swift
var config = ProcessPoolConfiguration()
config.memoryPolicy = .memoryOnly
let pool = try await PythonProcessPool(workers: 2, configuration: config, blasThreads: 1)
```

This controls the object allocator only. Large buffers, native libraries,
Python file operations and the host interpreter are independent. Higher
headroom, missing readings and the simulator leave normal allocation in
place. An explicit allocator installed by the extension takes precedence
over automatic setup. Remove it before requesting memory-only workers.
A conflicting manual install prevents startup.

## Inspect a worker extension

Apps with a user-facing extension can add a read-only SwiftUI inspector.
Keep the original connection-only template for a headless worker. In the
host's extension point definition, add `UserInterface()` after `Name("Worker")`.
In the extension, import ExtensionKit, SwiftUI, SwiftPythonRuntime and
SwiftPythonWorkerService and replace the configuration property.

```swift
var configuration: AppExtensionSceneConfiguration {
    AppExtensionSceneConfiguration(
        PrimitiveAppExtensionScene(id: "inspector", content: {
            PythonWorkerInspector()
        }, onConnection: { _ in false }),
        configuration: ConnectionHandler(onConnection: {
            PythonWorkerExtensionService.acceptConnection($0)
        }))
}
```

Use `EXHostViewController` with the extension identity and scene ID
`inspector`. This view displays the PID, CPU utilization, footprint,
headroom, local command activity and file-backed bytes of its own process.
The optional onSample closure receives these local observations. Keep them
on device. If the system gives the scene a separate process it has no pool
worker attached. Confirm identity before associating a sample with a task.
The view grants no command execution authority. Host controls retain
responsibility for cancellation and shutdown. A scene may have different
memory limits. Check real headroom and avoid relying on a fixed allowance.

## File-backed Python object arenas

For workloads that retain many small Python objects, you can enable
file-backed storage for the worker's Python object allocator. This changes
disk usage and I/O. Evaluate the tradeoff with your data and storage budget.
Configure each process once before starting Python. For example, use this
connection handler inside your worker extension.

```swift
import ExtensionFoundation
import Foundation
import SwiftPythonRuntime
import SwiftPythonWorkerService

private enum WorkerStorage {
    static let setup = Result<Void, Error> {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("PythonArenas", isDirectory: true)
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700])
        try PythonRuntime.shared.configureFileBackedObjectArenas(
            directory: directory, maximumBytes: 64 * 1024 * 1024)
    }
}

// Use as the extension's configuration.
var configuration: some AppExtensionConfiguration {
    ConnectionHandler(onConnection: { connection in
        guard case .success = WorkerStorage.setup else { return false }
        return PythonWorkerExtensionService.acceptConnection(connection)
    })
}
```

Use a private, worker-owned directory. Each backing file is unlinked and
preallocated before use. The example allows up to 64 MiB of live mapped
storage per process. It does not increase the process memory limit or
cover large buffers, native allocations or every Python allocation. Allow
for space used by concurrent workers and handle configuration failures.
This is independent of placement and recycling.

## Handle startup errors

For explicit startup, replace `PythonRuntime.shared.initialize()` with
`try PythonRuntime.shared.initializeIfNeeded()`. The original nonthrowing
method traps on failure. The actor equivalent is
`try await PythonRuntimeActor.shared.initializeIfNeeded()`.
If you use `try await Python.run { … }` directly, it performs the same check
and throws before running your closure if startup fails.

```swift
import SwiftPythonRuntime

func startPython() throws {
    try PythonRuntime.shared.initializeIfNeeded()
}
```

On failure, catch the error, display `error.localizedDescription` and keep
Python features disabled. Correct the configuration and relaunch the app.
The loaded framework must belong to the containing application.

## Launch the app from XCTest

Xcode can prepend its build products to the simulator framework search path.
If the app loads Python.framework from DerivedData, startup rejects that image.
Set both overrides on the application under test **before** calling `launch()`.
Leave the test runner's own environment intact.

```swift
let app = XCUIApplication()
app.launchEnvironment["DYLD_FRAMEWORK_PATH"] = ""
app.launchEnvironment["__XPC_DYLD_FRAMEWORK_PATH"] = ""
app.launch()
```

## License and verification

The SwiftPython [license](LICENSE), [licensing guide](LICENSING.md) and
[third-party notices](Notices/README.md) accompany the SDK. See VERSION for
the preview version. To verify the unpacked files before opening the project,
run `shasum -a 256 -c SHA256SUMS` inside this directory.
