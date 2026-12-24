# SwiftPython for iOS · Developer Preview

Run Python in a Swift app and move work to an app extension with its own
interpreter. This local Swift package includes CPython 3.13.18 and its standard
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

1. Add the unpacked **SwiftPython-iOS** folder as a local package in Xcode.
   Set the app deployment target to iOS 26. Link **SwiftPythonRuntime** in
   the app. Xcode embeds the Python and SwiftPythonEngine frameworks.
2. Add a final Run Script phase to the app, after embedding extensions and
   frameworks. For a package next to your project, use
   `"$SRCROOT/SwiftPython-iOS/Integration/embed.sh"`. Adjust that path for
   your layout. Clear **Based on dependency analysis**. Set **User Script
   Sandboxing** to No on the app target for this build step. The phase owns
   the app's python/lib directory and signs the standard library modules.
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

The SwiftPython [license](LICENSE), [licensing guide](LICENSING.md) and
[third-party notices](Notices/README.md) accompany the SDK. See VERSION for
the preview version. To verify the unpacked files before opening the project,
run `shasum -a 256 -c SHA256SUMS` inside this directory.
