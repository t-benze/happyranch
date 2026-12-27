import Foundation

// MARK: - SurfaceAllowList

/// Enforces the remote-surface deny gate — **method-aware and route-aware**.
///
/// Remote sessions expose the **normal Web SPA surface only**.
/// All agent-callback, management, memory-write, thread-mutating, CLI secret-read, and
/// auth-bootstrap/registration-token routes are DENIED on BOTH prefixed
/// (`/api/v1/...`) and unprefixed forms.
///
/// The mirror follows ``tests/contract/route-classification.json``; the drift
/// guard checks included and excluded routes against that existing contract.
///
/// Policy: **deny-by-default for sensitive routes, allow for normal SPA routes.**
/// The deny gate is method-aware — a route may be denied for POST but allowed
/// for GET.
public struct SurfaceAllowList: Sendable {

    /// Method-aware deny entries.
    /// Key format: `"<METHOD> <path>"`.
    /// The path is the UNPREFIXED, CONCRETE daemon route path with `*`
    /// wildcards replacing template segments (`{task_id}`, `{agent_name}`, etc.).
    ///
    /// Example: `"POST /tasks/*/completion"` matches `POST /tasks/TASK-123/completion`.
    private let deniedMethods: Set<String>

    /// Path prefixes that are **denied** remotely (all methods, prefix-match).
    private let deniedPrefixes: [String]

    /// Denied path patterns for routes with template placeholders.
    /// Each tuple is `(method, segment, suffix)` meaning:
    /// "deny if path contains `segment` AND contains `suffix`".
    /// This handles routes like `/agents/{agent_name}/memory` where the
    /// method matters but the agent name varies.
    ///
    /// For the memory-write routes where `contains` would over-match
    /// the browser-facing `POST .../memory/entries/search`, use
    /// ``deniedSegmentEndsWithSuffixes`` instead.
    private let deniedSegmentPatterns: [(method: String, segment: String, suffix: String)]

    /// Denied path patterns where the suffix must appear at the **end** of
    /// the path (``hasSuffix``), not just anywhere in it.
    ///
    /// Used for memory-write patterns like `POST /agents/*/memory` which
    /// would otherwise over-match the browser-facing
    /// `POST /agents/*/memory/entries/search` via plain `contains`.
    private let deniedSegmentEndsWithSuffixes: [(method: String, segment: String, suffix: String)]

    private static let localMemory: [(String, String)] = [
        ("GET", "/settings/memory/status"),
        ("POST", "/settings/memory/test"),
        ("POST", "/settings/memory/confirm"),
        ("POST", "/settings/memory/change"),
        ("POST", "/settings/memory/remove"),
        ("POST", "/settings/memory/disable"),
        ("POST", "/settings/memory/preview"),
        ("POST", "/settings/memory/cancel"),
        ("POST", "/settings/memory/start"),
        ("POST", "/settings/memory/progress"),
        ("POST", "/settings/memory/stop"),
        ("POST", "/settings/memory/retry"),
    ]

    // MARK: - Default policy

    /// The authoritative v2 remote-surface deny gate.
    ///
    /// Routes from the former EXCLUDED_PATHS in openapi-coverage.test.ts
    /// (retired under THR-343) are denied on
    /// BOTH prefixed and unprefixed forms, plus auth bootstrap,
    /// registration-token, and --as-founder surfaces.
    public static let `default`: SurfaceAllowList = {
        var denied: [String] = []
        var segmentPatterns: [(String, String, String)] = []

        // ── Auth bootstrap & registration-token (FINDING 1+2) ──────────────
        // Both methods, both prefixed and unprefixed forms.
        for p in DaemonPathNormalizer.bothForms("/auth/bootstrap") {
            denied.append("GET \(p)")
            denied.append("POST \(p)")
        }
        for p in DaemonPathNormalizer.bothForms("/auth/registration-token") {
            denied.append("GET \(p)")
            denied.append("POST \(p)")
        }

        // ── Exact-match routes (no template placeholders) ──────────────────
        // These are denied for specific methods only.
        let exactDenies: [(String, String)] = localMemory + [
            // CLI-only live-agent secret reads (route classification, THR-400 seq65).
            ("POST", "/secrets/get"),
            ("POST", "/secrets/list"),
            // Agent self-service
            ("POST", "/agents/manage"),
            // Thread agent callback
            ("POST", "/threads/compose-as-agent"),
            // Jobs agent callback
            ("POST", "/jobs/submit"),
            // Dreams agent callback
            ("POST", "/dreams/{dream_id}/complete"),
            // Work-hours wake spawn
            ("POST", "/work-hours/{work_hour_id}/spawn"),
            // Executor conformance + registration
            ("POST", "/executors/conformance-checkin"),
            ("POST", "/executors/register"),
            ("POST", "/executors/runtime/conformance-checkin"),
            ("POST", "/executors/runtime/register"),
            ("POST", "/executors/runtime/register-binary"),
            ("POST", "/auth/registration-token/runtime"),
            // Founder set-executor (CLI-only)
            ("PUT", "/agents/{agent_name}/executor"),
            // Artifacts — agent-facing v1 (upload, list)
            ("POST", "/artifacts"),
            ("GET", "/artifacts"),
            // Metrics — agent/CLI facing (operational metrics)
            ("GET", "/metrics"),
            ("GET", "/metrics/history"),
            // Adapter administration (agent-only; browser list/status are included)
            ("POST", "/runtime/adapters/register"),
            ("POST", "/runtime/custom-cli/connect"),
            ("POST", "/schedules"),
            ("POST", "/skills/agent"),
            ("POST", "/skills/recover"),
            ("POST", "/custom-skills/agent-create"),
            // Adapter submission (CLI-only scoped-token; not in browser)
            ("POST", "/runtime/adapters/submit"),
            // Org-portability (CLI-only / founder-only — no browser consumer)
            ("GET", "/portability-preflight"),
            ("POST", "/reconcile-portability"),
            // Fixed release import is CLI-only; no remote/browser grant.
            ("POST", "/workflows/release-templates/coding/1/import"),
            ("GET", "/workflows/release-templates/coding/1/import"),
            // Agent-read role defaults/selection remain CLI-only.
            ("POST", "/workflows/coding/mappings"),
            ("GET", "/workflows/coding/mappings"),
            ("POST", "/workflows/coding/role-selections"),
            ("GET", "/workflows/coding/runs/*"),
            ("GET", "/workflows/coding/runs/*/final-manager"),
            // Sequential selections belong only to their own live task-session CLI.
            ("GET", "/workflows/sequential/repository-preflight"),
            ("POST", "/workflows/sequential/repository-resolve"),
            ("POST", "/workflows/sequential/repository-bind"),
            ("GET", "/workflows/sequential/final-manager"),
            ("GET", "/workflows/sequential/start-context"),
            ("GET", "/workflows/sequential/start-context/v2"),
            ("GET", "/workflows/sequential/source-runs"),
            // Human-only operator close/receipt; neither has a browser consumer.
            ("POST", "/workflows/sequential/cancel-close-never-launched"),
            ("GET", "/workflows/sequential/runs/*/cancel-close-never-launched"),
            // Guest MCP and setup are loopback-only, never remote SPA routes.
            ("POST", "/guests/mcp"),
            ("POST", "/guests/setup/*"),
            // Original-current author staging is a native-sensitive mutation.
            ("POST", "/workflows/submissions/handoffs"),
            // Current agent reviewer staging is not a remote human surface.
            ("POST", "/workflows/reviews/stages"),
            ("POST", "/workflows/revisions/*/submissions"),
        ]
        for (method, path) in exactDenies {
            denied.append("\(method) \(path)")
        }

        // ── Segment-pattern routes (template placeholders in middle of path) ──
        // Format: (method, segment-to-contain, suffix-to-end-with)
        let segmentDenies: [(String, String, String)] = [
            // Task agent callbacks
            ("POST", "/tasks/", "/completion"),
            ("POST", "/tasks/", "/progress"),
            // Agent-only failed-continuation writer; advisory GET stays available.
            ("POST", "/tasks/", "/reconcile-failed-continuation"),
            // Agent self-service & management
            ("POST", "/agents/", "/repos"),
            ("PUT", "/agents/", "/executor"),
            // Memory writes — non-POST methods are safe for `contains`
            // because the browser-facing search route is POST-only.
            ("PUT", "/agents/", "/memory"),
            ("PATCH", "/agents/", "/memory"),
            // Thread agent callbacks (reply, decline, dispatch,
            // post-as-agent, attachments)
            ("POST", "/threads/", "/reply"),
            ("POST", "/threads/", "/decline"),
            ("POST", "/threads/", "/dispatch"),
            ("POST", "/threads/", "/post-as-agent"),
            ("POST", "/threads/", "/resolve-escalation"),
            ("POST", "/threads/", "/abort-predecessors/"),
            ("GET", "/jobs/", "/receipt"),
            ("POST", "/jobs/", "/run"),
            ("POST", "/schedules/", "/spawn"),
            ("POST", "/artifacts/", "/renew"),
            ("POST", "/artifacts/", "/restore"),
            // Attachments: POST uses contains (no single-attachment upload route),
            // GET uses ends-with to avoid over-matching /attachments/{id} download.
            ("POST", "/threads/", "/attachments"),
            // Dreams agent callback
            ("POST", "/dreams/", "/complete"),
            // Work-hours wake spawn
            ("POST", "/work-hours/", "/spawn"),
            // Artifacts — agent-facing download (GET /artifacts/{name})
            ("GET", "/artifacts/", ""),
            // Adapter operator actions (browser list/status remain included)
            ("POST", "/adapters/", "/approve"),
            ("POST", "/runtime/adapters/", "/reject"),
            ("POST", "/runtime/adapters/", "/bind-profile"),
        ]
        let memoryEndsWithDenies: [(String, String, String)] = [
            // CLI-only timing evidence for the owning live task session.
            ("GET", "/tasks/", "/session-deadline"),
            // Memory writes where suffix must be path-end to avoid
            // over-matching the browser-facing POST .../memory/entries/search.
            ("POST", "/agents/", "/memory"),
            ("POST", "/agents/", "/memory/entries/"),
            ("POST", "/agents/", "/promote"),
            ("POST", "/agents/", "/reindex"),
            ("POST", "/agents/", "/compact"),
            ("PATCH", "/agents/", "/lifecycle"),
            // GET /threads/{id}/attachments (list) uses ends-with to avoid
            // over-matching the browser-facing GET .../attachments/{id} (download).
            ("GET", "/threads/", "/attachments"),
        ]
        segmentPatterns = segmentDenies

        // ── Legacy unprefixed deny list (defense-in-depth) ──────────────────
        // Agent-callback endpoints
        for p in ["/report-completion", "/dispatch"] {
            denied.append("GET \(p)")
            denied.append("POST \(p)")
        }
        // Thread mutating endpoints
        for p in ["/reply", "/decline", "/close-out"] {
            denied.append("GET \(p)")
            denied.append("POST \(p)")
        }
        // Management endpoints
        for p in ["/manage-agent", "/manage-repo"] {
            denied.append("GET \(p)")
            denied.append("POST \(p)")
        }

        let deniedPrefixes: [String] = [
            "/as-founder",
            "/api/v1/as-founder",
            // Defense-in-depth prefix denies (no "/threads/" — browser-facing
            // thread routes must stay ALLOWED; per-method+path denies below).
            "/memory/",
            "/learning/",
        ]

        return SurfaceAllowList(
            deniedMethods: Set(denied),
            deniedPrefixes: deniedPrefixes,
            deniedSegmentPatterns: segmentPatterns,
            deniedSegmentEndsWithSuffixes: memoryEndsWithDenies
        )
    }()

    // MARK: - Init

    public init(
        deniedMethods: Set<String> = [],
        deniedPrefixes: [String] = [],
        deniedSegmentPatterns: [(method: String, segment: String, suffix: String)] = [],
        deniedSegmentEndsWithSuffixes: [(method: String, segment: String, suffix: String)] = []
    ) {
        self.deniedMethods = deniedMethods
        self.deniedPrefixes = deniedPrefixes
        self.deniedSegmentPatterns = deniedSegmentPatterns
        self.deniedSegmentEndsWithSuffixes = deniedSegmentEndsWithSuffixes
    }

    // Only this denial comparison decodes a path. The forwarded target and
    // shared normalizer are unchanged. Invalid escaped UTF8 uses replacement.
    private static func stageDenialCandidate(_ target: String) -> String {
        let path = target.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false)[0]
        let bytes = Array(path.utf8)
        var decoded: [UInt8] = []
        var index = 0
        func hex(_ byte: UInt8) -> UInt8? {
            switch byte {
            case 48...57: return byte - 48
            case 65...70: return byte - 65 + 10
            case 97...102: return byte - 97 + 10
            default: return nil
            }
        }
        while index < bytes.count {
            if bytes[index] == 37, index + 2 < bytes.count,
               let high = hex(bytes[index + 1]), let low = hex(bytes[index + 2]) {
                decoded.append(high * 16 + low)
                index += 3
            } else {
                decoded.append(bytes[index]) // Malformed triplets and '+' stay literal.
                index += 1
            }
        }
        var candidate = String(decoding: decoded, as: UTF8.self)
        if candidate.hasSuffix("/") { candidate.removeLast() }
        return DaemonPathNormalizer.stripApiPrefix(candidate)
    }

    // MARK: - Gate

    /// Check whether a request (method, path) is **allowed** for remote access.
    ///
    /// - Parameters:
    ///   - method: The HTTP method (e.g. "GET", "POST").
    ///   - path: The normalized (unprefixed) path without api/orgs prefixes.
    ///   - rawPath: The original request target; only origin-form without a literal fragment is allowed.
    /// - Returns: `true` if the request is allowed, `false` if it is denied.
    public func isAllowed(method: String, path: String, rawPath: String) -> Bool {
        // Legitimate clients send origin-form targets. Reject alternate forms
        // and literal fragments before credential injection: the daemon parser
        // can discard their authority/fragment and route them to a denied path.
        guard rawPath.hasPrefix("/"), !rawPath.hasPrefix("//"), !rawPath.contains("#") else {
            return false
        }
        // Compare local-only actions and route families with one-pass
        // denial normalization. Wildcards match one ID only; no extra allows.
        for candidate in [rawPath, path].map(Self.stageDenialCandidate) {
            if Self.localMemory.contains(where: { $0.0 == method && $0.1 == candidate }),
               deniedMethods.contains("\(method) \(candidate)") {
                return false
            }
            if method == "POST",
               ["/secrets/get", "/secrets/list", "/guests/mcp",
                "/workflows/sequential/cancel-close-never-launched"].contains(candidate),
               deniedMethods.contains("POST \(candidate)") {
                return false
            }
            let parts = candidate.split(separator: "/", omittingEmptySubsequences: false)
            if ["POST", "PUT"].contains(method),
               deniedMethods.contains("POST /threads/compose-as-agent"),
               parts.count >= 6, parts[0].isEmpty, parts[1] == "naming-delivery", parts[2] == "v1",
               !parts[3].isEmpty, parts[4] == "threads", parts[5] == "compose-as-agent" {
                if method == "POST",
                   parts.count == 6 || (parts.count == 7 && parts[6] == "preflight")
                       || (parts.count == 8 && parts[6] == "status" && !parts[7].isEmpty) {
                    return false
                }
                if parts.count >= 8, parts[6] == "thread-file-operations", !parts[7].isEmpty {
                    let suffix = Array(parts.dropFirst(8))
                    if (method == "PUT" && (suffix.isEmpty
                            || (suffix.count == 2 && ["check", "store"].contains(suffix[0]) && !suffix[1].isEmpty)))
                        || (method == "POST" && suffix.count == 1
                            && ["checked", "finalize", "status", "cancel"].contains(suffix[0])) {
                        return false
                    }
                }
            }
            if method == "GET", candidate == "/workflows/sequential/source-runs",
               deniedMethods.contains("GET \(candidate)") {
                return false
            }
            if method == "GET", deniedSegmentEndsWithSuffixes.contains(where: {
                $0.method == "GET" && $0.segment == "/tasks/" && $0.suffix == "/session-deadline"
            }), parts.count == 4, parts[0].isEmpty, parts[1] == "tasks",
               !parts[2].isEmpty, parts[3] == "session-deadline" {
                return false
            }
            if method == "POST", deniedMethods.contains("POST /guests/setup/*"),
               parts.count == 4, parts[0].isEmpty, parts[1] == "guests",
               parts[2] == "setup", !parts[3].isEmpty {
                return false
            }
            if method == "GET", deniedMethods.contains("GET /workflows/sequential/runs/*/cancel-close-never-launched"),
               parts.count == 6, parts[0].isEmpty, parts[1] == "workflows", parts[2] == "sequential",
               parts[3] == "runs", !parts[4].isEmpty, parts[5] == "cancel-close-never-launched" {
                return false
            }
        }
        if ["POST", "GET"].contains(method),
           deniedMethods.contains("\(method) /workflows/release-templates/coding/1/import"),
           [rawPath, path].contains(where: {
               Self.stageDenialCandidate($0) == "/workflows/release-templates/coding/1/import"
           }) {
            return false
        }
        for family in ["/workflows/coding/mappings", "/workflows/coding/role-selections"] {
            if deniedMethods.contains("\(method) \(family)"),
               [rawPath, path].contains(where: { Self.stageDenialCandidate($0) == family }) {
                return false
            }
        }
        if method == "GET", deniedMethods.contains("GET /workflows/coding/runs/*"),
           [rawPath, path].contains(where: {
               let parts = Self.stageDenialCandidate($0).split(separator: "/", omittingEmptySubsequences: false)
               return parts.count == 5 && parts[0].isEmpty && parts[1] == "workflows"
                   && parts[2] == "coding" && parts[3] == "runs" && !parts[4].isEmpty
           }) {
            return false
        }
        if method == "GET", deniedMethods.contains("GET /workflows/coding/runs/*/final-manager"),
           [rawPath, path].contains(where: {
               let parts = Self.stageDenialCandidate($0).split(separator: "/", omittingEmptySubsequences: false)
               return parts.count == 6 && parts[0].isEmpty && parts[1] == "workflows"
                   && parts[2] == "coding" && parts[3] == "runs" && !parts[4].isEmpty
                   && parts[5] == "final-manager"
           }) {
            return false
        }
        if method == "POST", deniedMethods.contains("POST /workflows/reviews/stages"),
           [rawPath, path].contains(where: { Self.stageDenialCandidate($0) == "/workflows/reviews/stages" }) {
            return false
        }
        if method == "POST", deniedMethods.contains("POST /workflows/revisions/*/submissions"),
           [rawPath, path].contains(where: {
               let parts = Self.stageDenialCandidate($0).split(separator: "/", omittingEmptySubsequences: false)
               return parts.count == 5 && parts[0].isEmpty && parts[1] == "workflows"
                   && parts[2] == "revisions" && !parts[3].isEmpty && parts[4] == "submissions"
           }) {
            return false
        }
        // This exact newly admitted family also checks the original prefixed
        // form; it does not grant reachability to any GET or adjacent route.
        if method == "POST",
           DaemonPathNormalizer.stripApiPrefix(rawPath) == "/workflows/submissions/handoffs",
           deniedMethods.contains("POST /workflows/submissions/handoffs") {
            return false
        }
        // Build the set of paths to check: the normalized path plus its
        // /api/v1-prefixed form (for defense-in-depth with unprefixed client requests).
        let pathsToCheck = [path, "/api/v1\(path)"]

        for checkPath in pathsToCheck {
            // 1. Method+path exact deny
            let key = "\(method) \(checkPath)"
            // This CLI-only GET was evaluated against normalized route paths above.
            if key != "GET /workflows/sequential/source-runs", deniedMethods.contains(key) {
                return false
            }

            // 2. Segment-pattern deny (for template routes like /agents/*/memory)
            for pattern in deniedSegmentPatterns {
                guard method == pattern.method else { continue }
                let segmentMatch = checkPath.contains(pattern.segment)
                let suffixMatch = pattern.suffix.isEmpty || checkPath.contains(pattern.suffix)
                if segmentMatch && suffixMatch {
                    return false
                }
            }

            // 2b. Segment-pattern deny where suffix must end the path
            // (hasSuffix, not contains — prevents over-matching sub-paths).
            for pattern in deniedSegmentEndsWithSuffixes {
                guard method == pattern.method else { continue }
                // The deadline rule is owned by the normalized route check above;
                // never interpret a query value as its route suffix here.
                if pattern.method == "GET", pattern.segment == "/tasks/",
                   pattern.suffix == "/session-deadline" { continue }
                let segmentMatch = checkPath.contains(pattern.segment)
                let endsWithSuffix = pattern.suffix.isEmpty || checkPath.hasSuffix(pattern.suffix)
                if segmentMatch && endsWithSuffix {
                    return false
                }
            }

            // 3. Prefix-match deny (all methods)
            for prefix in deniedPrefixes {
                if checkPath.hasPrefix(prefix) {
                    return false
                }
            }
        }

        // Also check the raw path against prefixes
        for prefix in deniedPrefixes {
            if rawPath.hasPrefix(prefix) {
                return false
            }
        }

        return true
    }

    /// Legacy compatibility signature.
    @available(*, deprecated, message: "Use isAllowed(method:path:rawPath:) instead")
    public func isAllowed(path: String) -> Bool {
        let normalizedPath = path.hasSuffix("/") && path.count > 1
            ? String(path.dropLast())
            : path
        if !isAllowed(method: "GET", path: normalizedPath, rawPath: normalizedPath) { return false }
        if !isAllowed(method: "POST", path: normalizedPath, rawPath: normalizedPath) { return false }
        return true
    }
}
