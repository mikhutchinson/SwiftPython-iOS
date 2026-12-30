# SwiftPython for iPhone and iPad

Run Python in a Swift app and move work to an app extension with its own
interpreter. This local Swift package includes CPython 3.13.18 and its standard
library, SwiftPythonRuntime, SwiftPythonWorkerService, SwiftPythonMetalInterop,
SwiftPythonNativeInterop and a complete Xcode project.

For worker GPU compute, link SwiftPythonMetalInterop in the app. The
extension needs only SwiftPythonWorkerService. The foreground app owns
the Metal queue and explicitly grants access per result call. Allow source
compilation only for trusted code. For cooperating workers, pass
`transfer: .mapped(capacity: 20 << 20)` to `makeScope` and use
`metal.empty` with `buffer.view(writable=True)` or `buffer.view()` in
Python. Release views and slices before submitting the buffer for GPU use.
Mapped grants require shared storage. The default transfer mode copies.

For trusted source, a grid of 2,048 threads can use a 208,364-element
buffer directly. Each ordinary binding needs at least one scalar per thread.
Use an explicit binding such as `metal.read("float32", shape=(2,))` for
a fixed-size lookup table and keep the shader's indices within that shape.
Inspect `metal.capabilities()`, `kernel.capabilities()` and `metal.memory()`
before dispatch. After `job.wait()`, use `job.stats()` for GPU timing where
available. A binding error identifies the kernel, binding, shape and grid
when known.

## Native worker usage

Network and Bluetooth share eight asynchronous operations per invocation.
Read `network.capabilities()["limits"]` or `bluetooth.capabilities()["limits"]`.
Run each event reader in its own task. A running reader keeps its slot between
events. Close it or finish the task to free the slot. If another operation
raises a retryable `backpressure` error, wait for a slot before submitting
that operation again. Leave the resource open. Never replay an entire
partially sent stream based on one refused chunk. A refusal after one or
more successful chunks reports `retryable=False` and `bytes_completed`
for both `send_stream()` and `write_chunks()`.

```python
from swiftpython import network, bluetooth

async def send(host, port, data):
    async with network.open_connection(host, port, timeout=10) as peer:
        await peer.send_stream(data)

async def discover(device):
    async with bluetooth.connect(device, timeout=15) as peer:
        return await peer.services()
```

Both contexts wait for readiness. Bluetooth entry waits for capacity on
the same link within its timeout. A timeout releases the pending link.
You can also use
`peer = await network.open_connection(host, port)` and call `peer.close()`
when finished. A single send accepts at most 256 KiB. For streams,
`send_stream()` uses 64 KiB chunks. A Bluetooth `servicesInvalidated` event
requires reconnection for further GATT access. You can still disconnect.

### Receiving TCP and UDP data

Check both `data` and `eof`. A clean TCP half-close can deliver final bytes.
Later reads return empty data with `eof=True` and keep the write side available.
Use `protocol="udp"` with numeric loopback addresses (`127.0.0.1` or `::1`)
to exchange empty datagrams. Each returns `data=b""`, `complete=True` and
`eof=False`. A larger datagram than the requested maximum is consumed and
raises `datagramTooLarge`. These loopback flows use an interface-bound socket
and emit ready without Network.framework path updates. Hostnames and external
routes still use Network.framework. Empty datagrams on those paths may end
further receives.

**A receive timeout or task cancellation closes the connection handle.**
An interrupted `listener.accept()` can resume on the same event loop.
To check for idle time without cancelling a read, keep the original task.

```python
import asyncio

async def read_with_heartbeat(peer):
    read = asyncio.create_task(peer.receive(timeout=None))
    try:
        while not (await asyncio.wait({read}, timeout=10))[0]:
            await peer.send(b"PING")
        return await read
    finally:
        if not read.done():
            read.cancel()
            await asyncio.gather(read, return_exceptions=True)
```

Use this example only when your peer understands that heartbeat.

For long synchronous loops using Objective-C through ctypes, limit the
lifetime of temporary objects explicitly.

```python
from swiftpython import autorelease_pool

def collect(read_sample, save):
    with autorelease_pool():
        save(float(read_sample()))
```

Use a fresh block for each sample or batch. Keep the block on one thread.
Do not suspend, yield or await inside it. Copy needed values before exit.
Borrowed native pointers can become invalid on exit. The SDK never inserts
periodic drains into a running command.

## Worker diagnostics

A failed acquisition can throw `ProcessPoolCapacityError` with reason
`noFreeIdentity`. Compare `reservedInInventory` with `capacity`. This
describes the failed acquisition only. Never replay earlier stages of a
compound operation based on this error.

For a lost command, inspect `ProcessPoolErrorDiagnostic.from(error).workerMemory`.
When available, the last sample includes the process ID, uptime in nanoseconds
and physical footprint. On devices, `estimatedLimitBytes` adds that footprint
to the process headroom at sampling time. The allowance can change. A sample
cannot establish the cause of termination or whether a command took effect.

### Command outcomes

For ordinary eval, invoke and method calls, a failed recovery now throws
`ProcessPoolCommandFailure` with the original `commandError` and a separate
`recoveryError`. A capacity refusal in `recoveryError` describes the
replacement. It never means the first call is safe to repeat. Inspect
`ProcessPoolErrorDiagnostic.from(error).commandState` on the caught error.
The original classification and memory sample remain available.

To get the same typed transport error when recovery succeeds, enable
`configuration.scheduling.reportsCommandFailures` before creating a pool.
The default preserves the earlier direct worker error in that case.
This setting does not change callback, stream, cancellation or explicit
forced replacement errors.

```swift
var configuration = ProcessPoolConfiguration()
configuration.scheduling.reportsCommandFailures = true
let pool = try await PythonProcessPool(workers: 1, configuration: configuration)
do {
    let value: Int = try await pool.evalResult("6 * 7")
    print(value)
} catch {
    let report = ProcessPoolErrorDiagnostic.from(error)
    switch report.commandState {
    case .notSubmitted: print("Refused before dispatch")
    case .started: print("Worker started the command. Result unknown.")
    case .unconfirmed: print("Execution uncertain")
    case .replyReceived: print("Reply received")
    case nil: print("No command evidence")
    }
    print(report.recoveryCapacity as Any)
}
await pool.shutdown()
```

A start receipt means the worker entered execution after admission. It
cannot establish whether a particular write completed. An older worker
without receipts can leave execution unconfirmed. Resolve uncertain effects
from application state. Never replay on a missing reply or on a missing
receipt. A non-submission finding applies only to that single attempt.

## Optional networking and Bluetooth

Link SwiftPythonNativeInterop in the containing app. Keep SwiftPythonWorkerService
in the extension. This example observes a path without initializing a radio.

```swift
import SwiftPythonRuntime
import SwiftPythonNativeInterop

func pathStatus(_ pool: PythonProcessPool) async throws -> String {
    let broker = AppleNativeIOBroker(allowing: [.path])
    let grant = try NativeIOScope(broker: broker, allowing: [.path])
    return try await pool.evalResult("""
        import asyncio
        from swiftpython import network
        asyncio.run(network.connectivity())['status']
        """, nativeIO: grant, timeout: 15)
}
```

Each grant lasts one result call. Use a fresh grant for the next call. Only
grant trusted code access to the necessary operations. Ordinary Python sockets
keep the sandbox of the process running Python. A path status describes
routing and cannot prove authorization or Internet connectivity.

The matched worker must declare native.io.v2. Listeners bind to 127.0.0.1 by
default. A broader bind needs an explicit numeric host and allowLANListeners
on the broker. Restrict destinations and accepted peers in the app. Use the
scope's lifetime, byteBudget and action policy to narrow each grant.

For a continuous producer keep a NativeIOService in the app. Use its
attachment(after:) as the broker for one fresh scope and use network.attach
or bluetooth.attach in Python. Keep the last consumed sequence in the app.
Handle eventGap explicitly. Never replay a write after a lost worker reply.
Call await service.shutdown() when the app is done with the producer.

### Opt in to service recovery

Look for `NativeIOListenerRecovery.supportedCapabilities` in Swift. In a
granted worker check `network.capabilities().get("listener_recovery")`
for host support, eligible grants, enabled state and activation number.
The default is off. Python cannot enable it. Older hosts omit this field.

For unattended worker replacement use `NativeIOSupervisor` with an explicit
recovery handler. A listener can also use the optional `listenerRecovery:`
argument with a private record URL, app-approved service revision UUID and
finite lifetime. Choose `.create` once. Call `pauseForBackground()` when
the last scene goes into the background. Await the old run, recheck policy
and use `.resume` on a fresh supervisor at foreground entry or app launch.
Use a fixed port or announce the new port. Clients must reconnect.
Checkpoint each completed exchange. Reconcile uncertain effects independently.

For Bluetooth choose a stable `NativeBluetoothRestoration` identifier per
app-owned manager and supply it through `NativeBluetoothPolicy`. Recreate
the approved service early in the app delegate, using `.restoreOnly` on a
system restoration launch. Receive native events with `NativeIOService`'s
`onEvent` even when a Python worker is unavailable. Eligibility depends
on the app's declared background mode and a pending Bluetooth event.

For local network access configure NSLocalNetworkUsageDescription and list
specific Bonjour types in NSBonjourServices in the app. Multicast and UDP
broadcast need the Apple-approved com.apple.developer.networking.multicast
entitlement and an explicit multicastEntitled declaration on the broker.
For BLE set NSBluetoothAlwaysUsageDescription in the app. Use
`await bluetooth.authorization()` with the authorization grant. The broker
refuses to initiate a Bluetooth prompt unless allowBluetoothPrompt is true.
Exercise permission flows on physical devices. Background operation depends
on app lifecycle and applicable bluetooth-central or bluetooth-peripheral
background modes. A worker grant does not extend app execution time.

## Optional foreground location and NFC

Link SwiftPythonNativeInterop in the containing app. Keep sensor permissions
and signing in that app. Create a fresh scope after the user requests a
reading. For location, add `NSLocationWhenInUseUsageDescription` to the
app's Info.plist with your purpose. Set `allowLocationPrompt` only if the
app should ask for permission on the first request.

```swift
let broker = AppleNativeIOBroker(allowing: [])
    .withForegroundSensors(allowing: [.location], allowLocationPrompt: true)
let grant = try NativeIOScope(broker: broker, allowing: [.location], lifetime: 40)
let accuracy: Double = try await pool.evalResult("""
    import asyncio
    from swiftpython import gps
    asyncio.run(gps.location(timeout=30))["horizontal_accuracy"]
    """, nativeIO: grant, timeout: 35)
```

Core Location chooses the positioning source. Check `latitude`, `longitude`,
`horizontal_accuracy` in meters, `timestamp` in Unix seconds and
`reduced_accuracy` before using a fix.

For NFC, add `NFCReaderUsageDescription` and enable **Near Field Communication
Tag Reading** on the app target under Signing & Capabilities with your own
team and App ID. Declare `nfcEntitled: true` only for a provisioned host.
The system still checks availability and signing. Use a supported physical
iPhone.

```swift
let reader = AppleNativeIOBroker(allowing: [])
    .withForegroundSensors(allowing: [.readNDEF], nfcEntitled: true)
let scan = try NativeIOScope(broker: reader, allowing: [.readNDEF], lifetime: 70)
let count: Int = try await pool.evalResult("""
    import asyncio
    from swiftpython import nfc
    messages = asyncio.run(nfc.read_ndef(timeout=60))
    sum(len(message) for message in messages)
    """, nativeIO: scan, timeout: 65)
```

One scan reads one tag. Each message is a list of records with integer
`tnf` and byte strings `type`, `identifier` and `payload`. A scan accepts
up to 64 messages, 256 records and 256 KiB of combined record bytes.
Treat tag contents as untrusted. Both sensors require an active app to
start. Entering the background ends a pending read. The modules'
`capabilities()` results describe host grants only.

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

## Bundle a signed native Python extension

The runtime checks native packages under the containing app's
`python/lib/python3.13/site-packages`. A marker under an arbitrary resource
directory will fail the inventory check even when the framework is signed.

For example, build a module named `samplemath` against this SDK's Python
framework for the selected platform. Use separate device and simulator
builds. In a build phase **after** `Integration/embed.sh` and **before** the
app is signed, install the framework and its two reciprocal text files.
The embed phase replaces the standard library tree on every build.

| File relative to the app | Content for an arm64 device build |
| --- | --- |
| `python/lib/python3.13/site-packages/samplemath.cpython-313-iphoneos.fwork` | `Frameworks/samplemath.framework/samplemath` |
| `Frameworks/samplemath.framework/samplemath.origin` | `python/lib/python3.13/site-packages/samplemath.cpython-313-iphoneos.fwork` |

Use the runtime's exact extension suffix with `.so` replaced by `.fwork`.
For the simulator both marker references use `iphonesimulator`. For
`tools.samplemath`, put the marker under `site-packages/tools/` and use
`tools.samplemath` as the framework and executable name. Each framework
needs a matching `CFBundleExecutable`, package type `FMWK` and a unique
bundle identifier. Keep every component free of symbolic links.

Write the origin before signing the nested framework. Declare the build
phase's outputs so Xcode signs the containing app last on incremental
builds too. Keep the files immutable at runtime. If only the host needs the
module, add the signed site directory to that interpreter's search path only.
Import discovery is separate from sandbox access. Runtime validation still
checks the signed inventory before any package command.

## Install pure Python wheels in a worker pool

Choose one dedicated writable directory for each environment. For sharing on
iOS, grant the app and participating worker targets access to the same App
Group. Resolve its container in the app and pass a directory inside it.
The SDK does not select a group or create entitlements. Keep downloaded
packages separate from the signed Python tree.

```swift
// pool creation follows PythonWorkerExtensions.configure(extensionPoint:)
var config = ProcessPoolConfiguration()
config.packageEnvironment = try PythonPackageEnvironment(directory: environmentURL)
let pool = try await PythonProcessPool(workers: 2, configuration: config)
do {
    let result = try await pool.runPip(
        ["pip", "install", "--no-index", "--find-links", wheelDirectory.path,
         "python-dateutil"], worker: 0, timeout: 60)
    if result.exitCode == 0 {
        let version: String = try await pool.evalResult(
            "import dateutil\ndateutil.__version__", worker: 1)
        print(version)
    } else {
        print(result.output)
    }
} catch {
    await pool.shutdown()
    throw error
}
await pool.shutdown()
```

Pass a tokenized command. Route `pip`, `pip3` and `python -m pip` (also
`python3 -m pip`) to `runPip`. An app with a Python launcher inside a
configured worker can call `from swiftpython import packages` and then
`packages.run(argv)` to use its current streams and receive an integer exit
code. If you reset `sys.path`, call `packages.activate()` afterward for
metadata and import discovery. The SDK does not intercept shell strings or
calls to a separately bundled pip.

The SDK uses the embedded interpreter's pip to resolve and download wheels.
Use trusted indexes or local wheels. The supported subset includes
`--version`, `install`, `--quiet`, `--user`, `--upgrade`, `--pre`, `--no-deps`,
`--no-index`, `--find-links` and `--index-url`. Prefer pinned requirements for
repeatability. Pure wheels must support this Python version, declare
`none-any` tags and install into purelib. Native code, source builds,
startup hooks and non-library payloads require build-time integration.
The SDK does not generate shell executables. Unknown switches fail explicitly.

Default and `--user` installs share the selected environment's
`site-packages`. An explicit `--target`, `--prefix` or `--root` uses the
specified location instead and does not add it to imports. Use a dedicated
package directory for these destinations too. A successful install stages
and validates the new set before an atomic directory exchange. A concurrent
writer may be refused. Allow room for the old tree, new tree and downloads.
Already imported modules keep Python's normal cache semantics. Replace
workers before relying on an upgrade. Create a new pool to switch environments.

A Swift task cancellation can withdraw the install before the worker claims
the final exchange. A stop or lost connection after that point can leave
the caller without a receipt. Inspect the destination from a fresh worker
before deciding whether to retry. The SDK never replays an install. The next
managed install reclaims interrupted staging under its writer lock. For
explicit destinations the host owns cleanup of abandoned sibling staging
directories. A worker exit alone does not identify its cause.

## Worker memory and startup

Fresh workers validate the bundled runtime before answering the first probe.
This includes every replacement. Each bootstrap response has its own budget
(`ProcessPoolConfiguration.bootstrapTimeout`, 30 seconds by default). Set it
on the configuration before creating the pool if needed. This is a per-response
limit, not a deadline for the entire pool. The default `healthCheckTimeout` for
a running worker remains 5 seconds. Remove any increase made solely to cover
startup once you have tested the new SDK with your signed bundle.

Each validation pass scans the package directories again, checks for forbidden
entries and verifies native markers, framework files and reciprocal origins.
No prior process's inventory is reused. A successful bootstrap is required
before dispatch. Replacing a worker does not resubmit a command that already
ran or might have run.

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

In package pools, workers with file-backed arenas also use that same budget
for eligible large CPython allocations, including compiler scratch space.
Memory-only workers keep the original allocators. Native libraries, Python
file operations and the host interpreter remain independent. Higher
headroom, missing readings and the simulator leave normal allocation in
place. An explicit allocator installed by the extension takes precedence
over automatic setup. Remove it before requesting memory-only workers.
A conflicting manual install prevents startup.

## Worker capacity and diagnostics

Use one collector per construction attempt. The ordinary initializer still
works. A collector also works with sidecar workers, which do not draw from
the Apple identity inventory.

```swift
let trace = ProcessPoolDiagnostics(capacity: 64)
do {
    let pool = try await PythonProcessPool(workers: 2, diagnostics: trace)
    await pool.shutdown()
} catch let failure as ProcessPoolCapacityError {
    // This construction failed. No user command was issued to this pool.
    print(failure.reason, failure.workerID, failure.requestedWorkers)
    print(failure.reservedByPool, failure.reservedInInventory, failure.capacity)
    if failure.cleanupFailed { print("Cleanup still needs attention") }
} catch {
    let snapshot = trace.snapshot()
    print(snapshot.constructionFailure?.failure as Any)
    print(snapshot.cleanupFailure?.failure as Any)
}
```

Apple worker pools in one process share the declared identities. With two
identities and a live one-worker pool, a second two-worker pool can acquire
slot 0 and fail at slot 1. Catch `ProcessPoolCapacityError` directly even
without a collector. Its `noFreeIdentity` reason reports counts at refusal,
before partial cleanup. An idle, retiring or quarantined owner may still
hold a reservation. The counts give no guarantee about the next acquisition.
Size pools together and shut down unneeded pools. A one-worker peer can
coexist with the first pool when the other identity is available.

Read `trace.snapshot().records` for ordered startup, replacement and failure
events. The buffer holds 1–256 records and reports how many it dropped.
The first construction and cleanup failures survive overflow. The collector
stores categories and numeric identifiers, never command text, paths,
tracebacks or environment values. A slot can have many lifetimes.
Correlate Apple launch events by operation ID, including a standby that has
no slot until adoption. Invalidation can accompany normal retirement.
Only confirmed exit is evidence of process death. A missing reply alone
does not identify the cause.

`notSubmitted` describes only the observed refusal or physical attempt.
A failed replacement says nothing about an earlier command. A lost reply
after dispatch has an unknown outcome. Check for side effects before
deciding what to do next. Recovery never replays a submitted user command.
A launch reservation can be returned immediately when the adapter proves
it never requested launch. Uncertain launches still require retirement proof.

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
cover every native or Python allocation. Allow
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

## Generate a worker inventory

From the directory containing the extracted SwiftPython-iOS folder, choose
an unused host identifier belonging to your team. Generate into a new sibling
directory. This leaves the signed SDK inputs intact.

```bash
python3 SwiftPython-iOS/Integration/workers.py MyWorkers --workers 6 --host com.example.MyWorkers
(cd MyWorkers && xcodegen generate)
```

Add `--group group.com.example.MyWorkers` only for an App Group already
provisioned for the app and each extension. Sign every target with your team.
The tool creates Xcode targets, bundle identifiers, entitlement input when
requested, and the ordered inventory. Register and provision the identifiers
separately. It makes no portal changes.

The example still starts a single worker. Select the number of active workers
in `PythonProcessPool(workers:)`. Four active workers with six identities
leave two identities for standby or other pools. Benchmark launch and memory
on your devices. Thermal pressure can serialize compute even with several
live processes. Use `pool.resourceSnapshot()` and a fresh
`ProcessPoolDiagnostics` for each construction attempt.

The installed `swiftpython` package and its embedded modules support
`importlib.util.find_spec`. A descriptor proves discovery only. Check the
declared capability and grant before requesting a native operation.

## License and verification

The SwiftPython [license](LICENSE), [licensing guide](LICENSING.md) and
[third-party notices](Notices/README.md) accompany the SDK. See VERSION for
the SDK version. To verify the unpacked files before opening the project,
run `shasum -a 256 -c SHA256SUMS` inside this directory.
