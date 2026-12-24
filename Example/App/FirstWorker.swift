import ExtensionFoundation
import Foundation
import SwiftUI
import SwiftPythonRuntime

extension AppExtensionPoint {
    @Definition static var calculation: AppExtensionPoint { Name("Worker") }
}

@main
struct FirstWorker: App {
    @State private var report = "Starting Python…"

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                ScrollView {
                    Text(report).font(.body.monospaced()).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading).padding()
                }
                .navigationTitle("First worker")
                .task {
                    do {
                        try PythonWorkerExtensions.configure(extensionPoint: .calculation)
                        let result = try await runExample()
                        let json = try JSONEncoder().encode(result)
                        try json.write(to: URL.documentsDirectory.appending(path: "result.json"), options: .atomic)
                        report = """
                        sum(range(101)) = \(result.sum)

                        Python \(result.python)
                        Host PID \(result.host)

                        Worker PID \(result.first)
                        \(result.started)

                        Replacement PID \(result.second)
                        6 × 7 = \(result.product)

                        Pool shut down.
                        """
                    } catch {
                        report = String(describing: error)
                        try? Data(report.utf8).write(to: URL.documentsDirectory.appending(path: "error.txt"))
                    }
                }
            }
        }
    }
}

struct ResultRecord: Codable {
    let host, first, second, sum, product, microseconds: Int
    let started, python: String
}

private func runExample() async throws -> ResultRecord {
    let host = try await Python.run {
        let value = try Python.import("os").getAttribute("getpid").call()
        return try Int(pythonObject: value)
    }
    let pool = try await PythonProcessPool(workers: 1, blasThreads: 1)
    do {
        let first: Int = try await pool.evalResult("import os\nos.getpid()")
        let sum: Int = try await pool.evalResult("sum(range(101))")
        let python: String = try await pool.evalResult("import sys, ssl, sqlite3\nsys.version.split()[0]")
        let started: String = try await pool.evalResult("from swiftpython import process\nprocess.lstart()")
        let microseconds: Int = try await pool.evalResult("from swiftpython import process\nprocess.start_time_us()")
        let token = await pool.workerLifetimeToken(for: 0)
        try await pool.respawnWorker(0, force: true)
        let second: Int = try await pool.evalResult("import os\nos.getpid()")
        let product: Int = try await pool.evalResult("6 * 7")
        let next = await pool.workerLifetimeToken(for: 0)
        guard token != nil, next != nil, token != next, Set([first, second, host]).count == 3,
              host == Int(ProcessInfo.processInfo.processIdentifier),
              sum == 5050, product == 42, microseconds > 0, !started.isEmpty else {
            throw PythonError.runtimeError("Unexpected worker result or process identity")
        }
        await pool.shutdown()
        return ResultRecord(host: host, first: first, second: second, sum: sum, product: product,
                            microseconds: microseconds, started: started, python: python)
    } catch {
        await pool.shutdown()
        throw error
    }
}
