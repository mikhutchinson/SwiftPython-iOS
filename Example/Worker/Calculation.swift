import ExtensionFoundation
import Foundation
import SwiftPythonWorkerService

@main
struct Calculation: AppExtension {
    @AppExtensionPoint.Bind var point: AppExtensionPoint {
        AppExtensionPoint.Identifier(host: "com.swiftpython.demo.firstworker", name: "Worker")
    }

    var configuration: some AppExtensionConfiguration {
        ConnectionHandler(onConnection: { PythonWorkerExtensionService.acceptConnection($0) })
    }
}
