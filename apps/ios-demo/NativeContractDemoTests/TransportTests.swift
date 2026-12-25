import Foundation
import Network
import XCTest
import AsyncNativeContract
@testable import NativeContractDemo

final class TransportTests: XCTestCase {
    func testRefreshRequestUsesCapturedSlotAndCanonicalWireIdentity() async throws {
        let slot = try await makeSlot(account: .a, requestIdStart: 41)
        let credential = Credential.demo(account: .a, version: 0)
        let request = try RefreshWire.makeRequest(
            baseURL: URL(string: "http://127.0.0.1:8080")!,
            runId: "task4-run",
            slot: slot,
            credential: credential
        )
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: try XCTUnwrap(request.httpBody)) as? [String: Any])

        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.url?.path, "/v1/refresh")
        XCTAssertEqual(object.keys.sorted(), ["account", "refreshToken", "requestId", "requestTag", "runId", "version"])
        XCTAssertEqual(object["runId"] as? String, "task4-run")
        XCTAssertEqual(object["requestTag"] as? String, "task4-p1:refresh:3")
        XCTAssertEqual(object["requestId"] as? String, "41")
        XCTAssertEqual(object["account"] as? String, "A")
        XCTAssertEqual(object["refreshToken"] as? String, "demo-A-v0")
        XCTAssertEqual(object["version"] as? Int, 1)
    }

    func testWrongCorrelationCannotBecomeRefreshSuccess() async throws {
        let slot = try await makeSlot(account: .a, requestIdStart: 1)
        let body = Data(#"{"version":1,"runId":"task4-run","requestTag":"task4-p1:refresh:3:wrong-correlation","outcome":"success","credential":{"account":"A","version":1,"accessToken":"demo-A-v1","refreshToken":"demo-A-v1"}}"#.utf8)

        let outcome = RefreshWire.parseResponse(
            body,
            statusCode: 200,
            expectedRunId: "task4-run",
            slot: slot
        )

        XCTAssertEqual(outcome, .failure("wrongCorrelation"))
    }

    func testMalformedAndDuplicateKeyResponsesBecomeFailure() async throws {
        let slot = try await makeSlot(account: .a, requestIdStart: 1)
        let malformed = Data(#"{"version":1,"runId":"task4-run","requestTag":"task4-p1:refresh:3","outcome": "#.utf8)
        let duplicate = Data(#"{"version":1,"version":1,"runId":"task4-run","requestTag":"task4-p1:refresh:3","outcome":"success","credential":{"account":"A","version":1,"accessToken":"demo-A-v1","refreshToken":"demo-A-v1"}}"#.utf8)

        XCTAssertEqual(RefreshWire.parseResponse(malformed, statusCode: 200, expectedRunId: "task4-run", slot: slot), .failure("malformed"))
        XCTAssertEqual(RefreshWire.parseResponse(duplicate, statusCode: 200, expectedRunId: "task4-run", slot: slot), .failure("malformed"))
    }

    /// The wire carries integers only; Foundation would round `1.0000000000000001` to 1
    /// before any NSNumber check, so non-integer number literals are rejected while scanning.
    func testNonIntegerNumberLiteralsAreMalformedBeforeFoundationRoundsThem() async throws {
        let slot = try await makeSlot(account: .a, requestIdStart: 1)
        func body(envelope: String, credential: String) -> Data {
            Data(#"{"version":\#(envelope),"runId":"task4-run","requestTag":"task4-p1:refresh:3","outcome":"success","credential":{"account":"A","version":\#(credential),"accessToken":"demo-A-v1","refreshToken":"demo-A-v1"}}"#.utf8)
        }
        XCTAssertEqual(
            RefreshWire.parseResponse(body(envelope: "1", credential: "1"), statusCode: 200, expectedRunId: "task4-run", slot: slot),
            .success(.demo(account: .a, version: 1))
        )
        for literal in ["1.0", "1e0", "1E0", "1.0000000000000001", "10e-1"] {
            for (envelope, credential) in [(literal, "1"), ("1", literal)] {
                XCTAssertEqual(
                    RefreshWire.parseResponse(body(envelope: envelope, credential: credential), statusCode: 200, expectedRunId: "task4-run", slot: slot),
                    .failure("malformed"),
                    "envelope \(envelope), credential \(credential)"
                )
            }
        }
    }

    func testServerFailureCodesRemainRedactedAndStable() async throws {
        let slot = try await makeSlot(account: .a, requestIdStart: 1)
        let body = Data(#"{"version":1,"runId":"task4-run","requestTag":"task4-p1:refresh:3","outcome":"failure","failure":"server"}"#.utf8)

        XCTAssertEqual(RefreshWire.parseResponse(body, statusCode: 500, expectedRunId: "task4-run", slot: slot), .failure("server"))
    }

    /// Only a 401 with exactly the rejection envelope for this request is a confirmed refusal.
    func testOnlyExact401RejectionEnvelopeIsRejected() async throws {
        let slot = try await makeSlot(account: .a, requestIdStart: 1)
        let cases: [(name: String, status: Int, body: String, expected: String)] = [
            ("exact rejection", 401, Self.rejection, "rejected"),
            ("empty 401", 401, "", "malformed"),
            ("unparsable 401", 401, "<html>login</html>", "malformed"),
            ("401 with another failure", 401, Self.serverFailure, "malformed"),
            ("401 with an extra key", 401, String(Self.rejection.dropLast()) + #","detail":"x"}"#, "malformed"),
            ("401 with a repeated key", 401, String(Self.rejection.dropLast()) + #","failure":"rejected"}"#, "malformed"),
            ("401 with a success envelope", 401, Self.success, "malformed"),
            ("401 for another request", 401, Self.rejection.replacingOccurrences(of: "refresh:3", with: "refresh:9"), "wrongCorrelation"),
            ("401 for another run", 401, Self.rejection.replacingOccurrences(of: "task4-run", with: "other-run"), "wrongCorrelation"),
            ("401 for another request with an extra key", 401, String(Self.rejection.dropLast()).replacingOccurrences(of: "refresh:3", with: "refresh:9") + #","detail":"x"}"#, "malformed"),
            ("403 for another request", 403, Self.rejection.replacingOccurrences(of: "refresh:3", with: "refresh:9"), "wrongCorrelation"),
            ("rejection with 200", 200, Self.rejection, "malformed"),
            ("rejection with 403", 403, Self.rejection, "malformed"),
            ("rejection with 500", 500, Self.rejection, "server"),
            ("success with 503", 503, Self.success, "server"),
            ("empty 599", 599, "", "server"),
            ("rejection with 600", 600, Self.rejection, "malformed"),
        ]
        for testCase in cases {
            XCTAssertEqual(
                RefreshWire.parseResponse(Data(testCase.body.utf8), statusCode: testCase.status, expectedRunId: "task4-run", slot: slot),
                .failure(testCase.expected),
                testCase.name
            )
        }
    }

    /// `refreshFailures` in integration/contract.json: the first code that applies, over real HTTP.
    func testURLSessionFailureCodesFollowTheFrozenOrder() async throws {
        let oversized = String(repeating: " ", count: RefreshWire.maximumBodyBytes + 1)
        let cases: [(name: String, reply: LoopbackReply, expected: String)] = [
            ("500 with a valid body", LoopbackReply(status: 500, body: Self.serverFailure), "server"),
            ("503 with a malformed body", LoopbackReply(status: 503, body: "<html>"), "server"),
            ("500 with an oversized body", LoopbackReply(status: 500, body: oversized), "server"),
            ("502 with a truncated body", LoopbackReply(status: 502, body: "{", declaredLength: 100), "server"),
            ("500 for another request", LoopbackReply(status: 500, body: Self.success.replacingOccurrences(of: "refresh:3", with: "refresh:9")), "server"),
            ("connection closed without a response", LoopbackReply(status: nil), "disconnected"),
            ("200 with a malformed body", LoopbackReply(status: 200, body: "{"), "malformed"),
            ("200 with an oversized body", LoopbackReply(status: 200, body: Self.success + oversized), "malformed"),
            ("200 for another request", LoopbackReply(status: 200, body: Self.success.replacingOccurrences(of: "refresh:3", with: "refresh:9")), "wrongCorrelation"),
            ("401 with the rejection envelope", LoopbackReply(status: 401, body: Self.rejection), "rejected"),
            ("401 with an unusable body", LoopbackReply(status: 401, body: "denied"), "malformed"),
            ("401 with an oversized body", LoopbackReply(status: 401, body: Self.rejection + oversized), "malformed"),
            ("200 with a truncated body", LoopbackReply(status: 200, body: "{", declaredLength: 100), "disconnected"),
            ("401 with a truncated body", LoopbackReply(status: 401, body: "{", declaredLength: 100), "disconnected"),
            ("401 that ends early after the whole rejection", LoopbackReply(status: 401, body: Self.rejection, declaredLength: Self.rejection.utf8.count + 50), "disconnected"),
            ("403 that ends early after the whole rejection", LoopbackReply(status: 403, body: Self.rejection, declaredLength: Self.rejection.utf8.count + 50), "disconnected"),
        ]
        for testCase in cases {
            let outcome = try await outcome(of: testCase.reply)
            XCTAssertEqual(outcome, .failure(testCase.expected), testCase.name)
        }
    }

    func testInjectedTimeoutIsReportedUnlessA5xxStatusArrived() async throws {
        let cases: [(name: String, reply: LoopbackReply, expected: String)] = [
            ("no response", LoopbackReply(status: nil, end: .hold), "timeout"),
            ("200 without its whole body", LoopbackReply(status: 200, body: "{", declaredLength: 100, end: .hold), "timeout"),
            ("401 without its whole body", LoopbackReply(status: 401, body: "{", declaredLength: 100, end: .hold), "timeout"),
            ("500 without its whole body", LoopbackReply(status: 500, body: "{", declaredLength: 100, end: .hold), "server"),
        ]
        for testCase in cases {
            let outcome = try await outcome(of: testCase.reply, timeoutMillis: 2_000)
            XCTAssertEqual(outcome, .failure(testCase.expected), testCase.name)
        }
    }

    /// The injected value bounds the whole request; a body that keeps trickling cannot extend it.
    func testTricklingBodyCannotExtendTheInjectedTimeout() async throws {
        let reply = LoopbackReply(status: 200, declaredLength: 1_000, end: .trickle)
        let outcome = try await outcome(of: reply, timeoutMillis: 2_000)
        XCTAssertEqual(outcome, .failure("timeout"))
    }

    func testConnectionLostWithinABodyIsDisconnectedUnlessTheStatusIs5xx() async throws {
        for (status, expected) in [(200, "disconnected"), (401, "disconnected"), (500, "server")] {
            let slot = try await makeSlot(account: .a, requestIdStart: 41)
            URLProtocolStubState.shared.configure(statusCode: status, body: Data("{".utf8), error: .networkConnectionLost)
            let transport = URLSessionRefreshTransport(
                baseURL: URL(string: "http://127.0.0.1:8080")!,
                runId: "task4-run",
                urlProtocolClasses: [URLProtocolStub.self]
            )
            let outcome = try await outcome(of: transport, slot: slot)
            XCTAssertEqual(outcome, .failure(expected), "status \(status)")
        }
    }

    func testURLSessionTransportSendsAndCompletesOneCapturedSlot() async throws {
        let slot = try await makeSlot(account: .a, requestIdStart: 41)
        let body = Data(#"{"version":1,"runId":"task4-run","requestTag":"task4-p1:refresh:3","outcome":"success","credential":{"account":"A","version":1,"accessToken":"demo-A-v1","refreshToken":"demo-A-v1"}}"#.utf8)
        URLProtocolStubState.shared.configure(statusCode: 200, body: body)
        let transport = URLSessionRefreshTransport(
            baseURL: URL(string: "http://127.0.0.1:8080")!,
            runId: "task4-run",
            urlProtocolClasses: [URLProtocolStub.self]
        )
        let completed = expectation(description: "URLSession completion")
        let result = CompletionBox()
        _ = transport.start(slot: slot, credential: .demo(account: .a, version: 0)) { completion in
            result.store(completion)
            completed.fulfill()
        }
        await fulfillment(of: [completed], timeout: 3)

        let completion = try XCTUnwrap(result.value)
        let request = try XCTUnwrap(URLProtocolStubState.shared.request)
        let requestBody = try streamedBody(of: request)
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: requestBody) as? [String: Any])
        XCTAssertEqual(request.url?.path, "/v1/refresh")
        XCTAssertEqual(object["requestTag"] as? String, slot.wireTag)
        XCTAssertEqual(object["requestId"] as? String, "41")
        XCTAssertTrue(completion.slot === slot)
        XCTAssertEqual(completion.outcome, .success(.demo(account: .a, version: 1)))
    }

    func testURLSessionTransportCompletesAgainstRealLoopbackHTTP() async throws {
        let server = try LoopbackRefreshHTTPServer()
        let port = try await server.start()
        defer { server.stop() }

        let slot = try await makeSlot(account: .a, requestIdStart: 41)
        let transport = URLSessionRefreshTransport(
            baseURL: URL(string: "http://127.0.0.1:\(port)")!,
            runId: "task4-loopback"
        )
        let completed = expectation(description: "real loopback URLSession completion")
        let result = CompletionBox()
        _ = transport.start(slot: slot, credential: .demo(account: .a, version: 0)) { completion in
            result.store(completion)
            completed.fulfill()
        }
        await fulfillment(of: [completed], timeout: 5)

        let completion = try XCTUnwrap(result.value)
        XCTAssertTrue(completion.slot === slot)
        XCTAssertEqual(completion.outcome, .success(.demo(account: .a, version: 1)))
        let requestBody = try XCTUnwrap(server.requestBody)
        let request = try XCTUnwrap(JSONSerialization.jsonObject(with: requestBody) as? [String: Any])
        XCTAssertEqual(request["runId"] as? String, "task4-loopback")
        XCTAssertEqual(request["requestTag"] as? String, slot.wireTag)
        XCTAssertEqual(request["requestId"] as? String, "41")
    }

    private static let success = #"{"version":1,"runId":"task4-run","requestTag":"task4-p1:refresh:3","outcome":"success","credential":{"account":"A","version":1,"accessToken":"demo-A-v1","refreshToken":"demo-A-v1"}}"#
    private static let rejection = #"{"version":1,"runId":"task4-run","requestTag":"task4-p1:refresh:3","outcome":"failure","failure":"rejected"}"#
    private static let serverFailure = #"{"version":1,"runId":"task4-run","requestTag":"task4-p1:refresh:3","outcome":"failure","failure":"server"}"#

    private func outcome(
        of reply: LoopbackReply,
        timeoutMillis: Int = URLSessionRefreshTransport.defaultTimeoutMillis
    ) async throws -> RefreshOutcome {
        let server = try LoopbackRefreshHTTPServer(reply: reply)
        let port = try await server.start()
        defer { server.stop() }
        let transport = URLSessionRefreshTransport(
            baseURL: URL(string: "http://127.0.0.1:\(port)")!,
            runId: "task4-run",
            timeoutMillis: timeoutMillis
        )
        return try await outcome(of: transport, slot: try await makeSlot(account: .a, requestIdStart: 41))
    }

    private func outcome(of transport: URLSessionRefreshTransport, slot: RefreshSlot) async throws -> RefreshOutcome {
        let completed = expectation(description: "refresh completion")
        let result = CompletionBox()
        _ = transport.start(slot: slot, credential: .demo(account: .a, version: 0)) { completion in
            result.store(completion)
            completed.fulfill()
        }
        await fulfillment(of: [completed], timeout: 15)
        return try XCTUnwrap(result.value).outcome
    }

    private func makeSlot(account: CredentialAccount, requestIdStart: Int64) async throws -> RefreshSlot {
        let managed = ManagedAsyncSession(nextRequestId: requestIdStart)
        _ = await managed.handle(.loginSucceeded)
        let result = await managed.handle(.tokenExpired)
        guard let request = result.effects.compactMap({ effect -> RefreshRequest? in
            if case let .requestTokenRefresh(value) = effect { return value }
            return nil
        }).first else {
            throw TransportTestError.noRequest
        }
        let processId = "task4-p1"
        let process = ProcessContext(processInstanceId: processId, launchOrdinal: 1, attemptId: "task4", scenarioId: "APP-13")
        return RefreshSlot(
            slotId: "slot-\(account.rawValue)1",
            request: request,
            epoch: SessionEpoch(id: "epoch-task4"),
            issuanceCommandId: 3,
            wireTag: "\(process.processInstanceId):refresh:3",
            account: account,
            seedVersion: 0,
            ownerId: "owner-task4"
        )
    }

    private func streamedBody(of request: URLRequest) throws -> Data {
        if let body = request.httpBody { return body }
        let stream = try XCTUnwrap(request.httpBodyStream)
        stream.open()
        defer { stream.close() }
        var bytes = [UInt8](repeating: 0, count: 2048)
        var result = Data()
        while true {
            let count = stream.read(&bytes, maxLength: bytes.count)
            if count < 0 { throw stream.streamError ?? TransportTestError.noRequest }
            if count == 0 { return result }
            result.append(contentsOf: bytes.prefix(count))
        }
    }
}

private enum TransportTestError: Error {
    case noRequest
}

private final class CompletionBox: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: Completion?

    var value: Completion? { lock.withLock { stored } }
    func store(_ completion: Completion) { lock.withLock { stored = completion } }
}

/// One fixed answer of the loopback server. Without a status nothing is written.
private struct LoopbackReply: Sendable {
    enum End { case close, hold, trickle }

    let status: Int?
    var body = ""
    var declaredLength: Int?
    var end = End.close
}

private final class LoopbackRefreshHTTPServer: @unchecked Sendable {
    private let listener: NWListener
    private let queue = DispatchQueue(label: "native-contract.test.loopback-http")
    private let lock = NSLock()
    private var capturedRequestBody: Data?
    private var heldConnections: [NWConnection] = []
    private let reply: LoopbackReply?

    var requestBody: Data? { lock.withLock { capturedRequestBody } }

    init(reply: LoopbackReply? = nil) throws {
        self.reply = reply
        listener = try NWListener(using: .tcp, on: .any)
    }

    func start() async throws -> UInt16 {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<UInt16, Error>) in
            listener.stateUpdateHandler = { [weak self] state in
                switch state {
                case .ready:
                    guard let port = self?.listener.port?.rawValue else {
                        continuation.resume(throwing: LoopbackHTTPError.noPort)
                        return
                    }
                    continuation.resume(returning: port)
                case let .failed(error):
                    continuation.resume(throwing: error)
                default:
                    break
                }
            }
            listener.newConnectionHandler = { [weak self] connection in
                connection.start(queue: self?.queue ?? .global())
                self?.receive(connection, bytes: Data())
            }
            listener.start(queue: queue)
        }
    }

    func stop() {
        listener.cancel()
        lock.withLock { heldConnections }.forEach { $0.cancel() }
    }

    private func receive(_ connection: NWConnection, bytes: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 4_096) { [weak self] chunk, _, complete, error in
            guard let self else { connection.cancel(); return }
            if let error { connection.cancel(); _ = error; return }
            var received = bytes
            if let chunk { received.append(chunk) }
            if let body = Self.completeRequestBody(received) {
                self.lock.withLock { self.capturedRequestBody = body }
                if let reply = self.reply {
                    self.send(reply, to: connection)
                } else {
                    self.respond(to: connection, requestBody: body)
                }
            } else if complete {
                connection.cancel()
            } else {
                self.receive(connection, bytes: received)
            }
        }
    }

    private func respond(to connection: NWConnection, requestBody: Data) {
        guard let request = try? JSONSerialization.jsonObject(with: requestBody) as? [String: Any],
              let runId = request["runId"] as? String,
              let requestTag = request["requestTag"] as? String,
              let account = request["account"] as? String else {
            connection.cancel()
            return
        }
        let token = "demo-\(account)-v1"
        let response: [String: Any] = [
            "version": 1,
            "runId": runId,
            "requestTag": requestTag,
            "outcome": "success",
            "credential": [
                "account": account,
                "version": 1,
                "accessToken": token,
                "refreshToken": token,
            ],
        ]
        guard let body = try? JSONSerialization.data(withJSONObject: response, options: [.sortedKeys]) else {
            connection.cancel()
            return
        }
        var wire = Data("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: \(body.count)\r\nConnection: close\r\n\r\n".utf8)
        wire.append(body)
        connection.send(content: wire, completion: .contentProcessed { _ in connection.cancel() })
    }

    private func send(_ reply: LoopbackReply, to connection: NWConnection) {
        lock.withLock { heldConnections.append(connection) }
        var wire = Data()
        if let status = reply.status {
            let length = reply.declaredLength ?? reply.body.utf8.count
            wire = Data("HTTP/1.1 \(status) Reply\r\nContent-Type: application/json\r\nContent-Length: \(length)\r\n\r\n\(reply.body)".utf8)
        }
        guard !wire.isEmpty else {
            if reply.end == .close { connection.cancel() }
            return
        }
        connection.send(content: wire, completion: .contentProcessed { [weak self] _ in
            switch reply.end {
            case .close: connection.cancel()
            case .hold: break
            case .trickle: self?.trickle(to: connection)
            }
        })
    }

    private func trickle(to connection: NWConnection) {
        queue.asyncAfter(deadline: .now() + 0.25) {
            connection.send(content: Data(" ".utf8), completion: .contentProcessed { error in
                if error == nil { self.trickle(to: connection) }
            })
        }
    }

    private static func completeRequestBody(_ bytes: Data) -> Data? {
        guard let separator = bytes.range(of: Data("\r\n\r\n".utf8)) else { return nil }
        let headers = String(decoding: bytes[..<separator.lowerBound], as: UTF8.self)
            .components(separatedBy: "\r\n")
        guard let lengthHeader = headers.first(where: { $0.lowercased().hasPrefix("content-length:") }),
              let length = Int(lengthHeader.dropFirst("content-length:".count).trimmingCharacters(in: .whitespaces)),
              length >= 0 else { return nil }
        let bodyStart = separator.upperBound
        guard bytes.distance(from: bodyStart, to: bytes.endIndex) >= length,
              let bodyEnd = bytes.index(bodyStart, offsetBy: length, limitedBy: bytes.endIndex) else { return nil }
        return Data(bytes[bodyStart..<bodyEnd])
    }
}

private enum LoopbackHTTPError: Error {
    case noPort
}

private final class URLProtocolStubState: @unchecked Sendable {
    struct Response {
        let statusCode: Int
        let body: Data
        let error: URLError.Code?
    }

    static let shared = URLProtocolStubState()
    private let lock = NSLock()
    private var configured: Response?
    private var observed: URLRequest?

    var response: Response? { lock.withLock { configured } }
    var request: URLRequest? { lock.withLock { observed } }

    func configure(statusCode: Int, body: Data, error: URLError.Code? = nil) {
        lock.withLock {
            configured = Response(statusCode: statusCode, body: body, error: error)
            observed = nil
        }
    }

    func record(_ request: URLRequest) { lock.withLock { observed = request } }
}

private final class URLProtocolStub: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        URLProtocolStubState.shared.record(request)
        guard let configured = URLProtocolStubState.shared.response,
              let url = request.url,
              let response = HTTPURLResponse(
                  url: url,
                  statusCode: configured.statusCode,
                  httpVersion: "HTTP/1.1",
                  headerFields: ["Content-Type": "application/json"]
              ) else {
            client?.urlProtocol(self, didFailWithError: URLError(.badServerResponse))
            return
        }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: configured.body)
        if let error = configured.error {
            client?.urlProtocol(self, didFailWithError: URLError(error))
            return
        }
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
