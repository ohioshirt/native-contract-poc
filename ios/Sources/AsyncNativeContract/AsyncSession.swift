import NativeContract

/// Response IDs must be positive signed 64-bit IDs issued by the same logical session.
/// Nonpositive response IDs are outside the valid native event domain.
public enum AsyncAuthEvent: Equatable {
    case loginSucceeded
    case logout
    case tokenExpired
    case refreshSucceeded(requestId: Int64)
    case refreshRejected(requestId: Int64)
    case refreshUnavailable(requestId: Int64)
}

public enum AsyncAuthEffect: Equatable {
    case requestTokenRefresh(requestId: Int64)
    case clearCredentials
}

public enum AsyncAuthRejection: String, Equatable {
    case requestIdExhausted = "RequestIdExhausted"
}

public struct AsyncTransitionResult: Equatable {
    public let state: AuthState
    public let pendingRequestId: Int64?
    public let effects: [AsyncAuthEffect]
    public let rejection: AsyncAuthRejection?

    public init(state: AuthState, pendingRequestId: Int64?, effects: [AsyncAuthEffect], rejection: AsyncAuthRejection?) {
        self.state = state
        self.pendingRequestId = pendingRequestId
        self.effects = effects
        self.rejection = rejection
    }
}

/// A mutable value representing one logical async session.
///
/// Callers must serialize calls and retain one authoritative value per logical session.
/// Copying or restoring an `AsyncSession` snapshot creates an independent logical session
/// with its own history; route each response to the authoritative value that issued it.
/// Request IDs are unique only within that value's history. They are not globally unique
/// and do not prove authenticity or identify which session should receive a response.
public struct AsyncSession {
    private enum Phase {
        case unauthenticated
        case authenticated
        case refreshing(requestId: Int64)
    }

    private var phase: Phase = .unauthenticated

    public var state: AuthState {
        switch phase {
        case .unauthenticated: .unauthenticated
        case .authenticated: .authenticated
        case .refreshing: .refreshing
        }
    }

    public var pendingRequestId: Int64? {
        guard case .refreshing(let id) = phase else { return nil }
        return id
    }

    public private(set) var nextRequestId: Int64?

    public init(nextRequestId: Int64 = 1) {
        precondition(nextRequestId > 0, "nextRequestId must be a positive signed 64-bit integer")
        self.nextRequestId = nextRequestId
    }

    @discardableResult
    public mutating func handle(_ event: AsyncAuthEvent) -> AsyncTransitionResult {
        switch event {
        case .refreshSucceeded(let requestId), .refreshRejected(let requestId), .refreshUnavailable(let requestId):
            // Mutation-test anchor: removing this guard accepts stale/duplicate replies.
            guard state == .refreshing, pendingRequestId == requestId else {
                return result(effects: [])
            }
            if case .refreshSucceeded = event {
                phase = .authenticated
                return result(effects: [])
            }
            if case .refreshUnavailable = event {
                phase = .authenticated // PATCH_SITE_REFRESH_UNAVAILABLE_STATE
                return result(effects: []) // PATCH_SITE_REFRESH_UNAVAILABLE_EFFECT
            }
            phase = .unauthenticated
            return result(effects: [.clearCredentials])
        case .tokenExpired where state == .authenticated:
            guard let requestId = nextRequestId else {
                return result(effects: [], rejection: .requestIdExhausted)
            }
            phase = .refreshing(requestId: requestId)
            nextRequestId = requestId == Int64.max ? nil : requestId + 1
            return result(effects: [.requestTokenRefresh(requestId: requestId)])
        case .logout where state == .refreshing:
            phase = .unauthenticated // PATCH_SITE_REFRESHING_LOGOUT_STATE
            // PATCH_SITE_REFRESHING_LOGOUT_COUNTER_PRESERVED
            return result(effects: [.clearCredentials]) // PATCH_SITE_REFRESHING_LOGOUT_EFFECT
        case .logout where state == .authenticated:
            phase = .unauthenticated
            return result(effects: [.clearCredentials])
        case .loginSucceeded where state == .unauthenticated:
            phase = .authenticated
            return result(effects: [])
        case .loginSucceeded where state == .authenticated:
            return result(effects: [.clearCredentials])
        case .loginSucceeded, .logout, .tokenExpired:
            return result(effects: [])
        }
    }

    private func result(effects: [AsyncAuthEffect], rejection: AsyncAuthRejection? = nil) -> AsyncTransitionResult {
        AsyncTransitionResult(state: state, pendingRequestId: pendingRequestId, effects: effects, rejection: rejection)
    }
}
