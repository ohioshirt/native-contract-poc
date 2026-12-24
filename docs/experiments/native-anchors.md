# Frozen native mutation anchors

These low-level snippets are evaluator inputs for contract v5. Native workers must implement these exact snippets, including comments and whitespace. The snippets contain no allocator reset in Logout: exhaustion (`nil`/`null`) stays exhausted. Response guards remain exact and continue to reject stale IDs.

## LOW LEVEL — Swift

### Refreshing Logout (Swift associated value)

Replacing the phase drops its associated ID. The retained-ID mutant injects a faulty observation at this boundary.

<!-- fixture:ios/Sources/AsyncNativeContract/AsyncSession.swift -->
```swift
        case .logout where state == .refreshing:
            phase = .unauthenticated // PATCH_SITE_REFRESHING_LOGOUT_STATE
            // PATCH_SITE_REFRESHING_LOGOUT_COUNTER_PRESERVED
            return result(effects: [.clearCredentials]) // PATCH_SITE_REFRESHING_LOGOUT_EFFECT
```

### INSERT the RefreshUnavailable branch

Insert it in the response branch, after the response guard.

<!-- fixture:ios/Sources/AsyncNativeContract/AsyncSession.swift -->
```swift
            if case .refreshUnavailable = event {
                phase = .authenticated // PATCH_SITE_REFRESH_UNAVAILABLE_STATE
                return result(effects: []) // PATCH_SITE_REFRESH_UNAVAILABLE_EFFECT
            }
```

### PRESERVE existing anchor line (do not insert)

Keep this guard in its existing response branch.

<!-- fixture:ios/Sources/AsyncNativeContract/AsyncSession.swift -->
```swift
            guard state == .refreshing, pendingRequestId == requestId else {
```

## LOW LEVEL — Kotlin

### INSERT this complete branch

Insert the Logout branch in `AsyncState.Refreshing`; keep the existing accepted-Logout counter-reset comment.

<!-- fixture:android/async-library/src/main/kotlin/nativecontract/async/AsyncSession.kt -->
```kotlin
                AsyncEvent.Logout -> {
                    state = AsyncState.Unauthenticated // PATCH_SITE_REFRESHING_LOGOUT_STATE
                    pendingRequestId = null // PATCH_SITE_REFRESHING_LOGOUT_PENDING
                    effects = listOf(AsyncEffect.ClearCredentials) // PATCH_SITE_REFRESHING_LOGOUT_EFFECT
                    // PATCH_SITE_REFRESHING_LOGOUT_COUNTER_PRESERVED
                }
```

### INSERT the RefreshUnavailable branch

Insert it in `AsyncState.Refreshing`.

<!-- fixture:android/async-library/src/main/kotlin/nativecontract/async/AsyncSession.kt -->
```kotlin
                is AsyncEvent.RefreshUnavailable -> {
                    state = AsyncState.Authenticated // PATCH_SITE_REFRESH_UNAVAILABLE_STATE
                    pendingRequestId = null
                    effects = emptyList() // PATCH_SITE_REFRESH_UNAVAILABLE_EFFECT
                }
```

### PRESERVE existing anchor lines (do not insert)

Keep the response guard and counter-reset marker at their existing locations. The two lines below are independent matching fragments, not a code block to insert.

<!-- fixture:android/async-library/src/main/kotlin/nativecontract/async/AsyncSession.kt -->
```kotlin
        if (isResponse && (state != AsyncState.Refreshing || pendingRequestId != responseId)) {
                    // PATCH_SITE_ACCEPTED_LOGOUT_COUNTER_RESET
```

## Synchronous reducers

`verification/mutation-matrix.json` patches these branches of the synchronous reducers.

```swift
        case (.refreshing, .refreshUnavailable):
            result = TransitionResult(state: .authenticated, effects: [])
```

```kotlin
                SessionEvent.RefreshRejected -> Transition(SessionState.Unauthenticated, listOf(Effect.ClearCredentials))
                SessionEvent.RefreshUnavailable -> Transition(SessionState.Authenticated) // PATCH_SITE_REFRESHING_UNAVAILABLE
```

## Matrix semantics

`verification/async-mutation-matrix.json` retains stale-response and accepted-Logout reset controls and adds each language's ignored Refreshing Logout, omitted ClearCredentials, retained pending ID and allocator-reset controls. The `*-unavailable-clears-credentials` cases restore the v4 behavior, where an unknown outcome cleared the credentials, on one side and on both; the two-sided case must keep Differential PASS while both contract checks FAIL. Each mutant must build successfully, then fail the fixed semantic comparator. Build failure is INFRA_FAILURE. The existing driver applies exactly one textual match in isolated copies and cannot edit the evaluator.

`AsyncMutationFixtureTests` checks every low-level patch against the frozen snippets before native work. `AsyncNativeMutationAnchorTests` checks every patch against real sources and is deferred until the native workers have implemented the snippets; the latter test must then run without skips. Fixture matching demonstrates executable patch formation, not a native mutation kill.

Managed owner-guard anchors and their dedicated history mutation matrix are documented in the separate managed runner guide owned by Task 5/6.
