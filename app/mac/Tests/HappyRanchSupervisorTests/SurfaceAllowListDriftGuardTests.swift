import Foundation
import Testing
@testable import HappyRanchSupervisor

/// Check SurfaceAllowList.default against the browser classification and
/// explicit local-only exceptions.
///
/// This is the SINGLE SOURCE OF TRUTH for route surface classification.
/// When a daemon route is added or reclassified, update the JSON fixture —
/// this test will then catch any Swift deny-gate drift.
///
/// Reads BOTH:
///   - tests/contract/route-classification.json (included vs excluded split)
///   - tests/contract/openapi.json (the route universe)
///
/// via repo-relative paths from the package directory (app/mac/).
/// Uses Foundation-only (JSONSerialization + FileManager); no Package.swift
/// dependency changes required.
@Suite("SurfaceAllowList drift-guard against route-classification.json")
struct SurfaceAllowListDriftGuardTests {

    // MARK: - Path helpers

    /// The package directory (app/mac/) relative to the repo root is two levels deep.
    private static let repoRoot = "../../"

    private static let classificationPath = "\(repoRoot)tests/contract/route-classification.json"
    private static let openapiPath = "\(repoRoot)tests/contract/openapi.json"

    // MARK: - Replacement map for template placeholders -> concrete values

    private static let placeholderReplacements: [(String, String)] = [
        ("{slug}", "happyranch"),
        ("{task_id}", "TASK-123"),
        ("{agent_name}", "dev_agent"),
        ("{thread_id}", "thr-abc"),
        ("{dream_id}", "dream-1"),
        ("{work_hour_id}", "wh-1"),
        ("{job_id}", "job-1"),
        ("{id}", "entry-1"),
        ("{id_or_slug}", "my-entry"),
        ("{name}", "report.pdf"),
        ("{entry_slug}", "my-kb-entry"),
        ("{conv_id}", "conv-1"),
        ("{candidate_id}", "cand-1"),
        ("{attachment_id}", "att-1"),
        ("{adapter_id}", "adapter-1"),
        ("{activation_id}", "activation-1"),
        ("{handoff_id}", "handoff-1"),
        ("{instance_id}", "instance-1"),
        ("{revision_operation_id}", "revision-1"),
        ("{request_id}", "request-1"),
    ]

    /// Replace template placeholders in a path with concrete values.
    private static func concretize(_ templatePath: String) -> String {
        var result = templatePath
        for (placeholder, replacement) in placeholderReplacements {
            result = result.replacingOccurrences(of: placeholder, with: replacement)
        }
        return result
    }

    // MARK: - JSON loading

    private static func loadJSON(path: String) throws -> Any {
        let url = URL(fileURLWithPath: path)
        let data = try Data(contentsOf: url)
        return try JSONSerialization.jsonObject(with: data)
    }

    /// Load and parse the route classification JSON.
    /// Returns (included: Set<String>, excluded: Set<String>).
    private static func loadClassification() throws -> (included: Set<String>, excluded: Set<String>) {
        let json = try loadJSON(path: classificationPath) as! [String: Any]
        let included = Set((json["included"] as! [String]).map { $0.trimmingCharacters(in: .whitespaces) })
        let excluded = Set((json["excluded"] as! [String: String]).keys.map { $0.trimmingCharacters(in: .whitespaces) })
        return (included, excluded)
    }

    /// Load and parse the OpenAPI snapshot to get all daemon routes.
    /// Returns a Set of "METHOD /path" strings.
    private static func loadOpenAPIRoutes() throws -> Set<String> {
        let json = try loadJSON(path: openapiPath) as! [String: Any]
        let paths = json["paths"] as! [String: [String: Any]]
        var routes = Set<String>()
        for (path, methods) in paths {
            for method in methods.keys {
                routes.insert("\(method.uppercased()) \(path)")
            }
        }
        return routes
    }

    // MARK: - Locally-intercepted routes
    /// Routes that are browser-facing (INCLUDED) but MUST be denied at the
    /// connector level because ClientBridge intercepts them locally (auth
    /// bootstrap is a token-bearing endpoint that must never be proxied).
    private static let locallyIntercepted: Set<String> = [
        "GET /api/v1/auth/bootstrap",
    ]

    private static let memoryOperations = [
        ("GET", "status"), ("POST", "test"), ("POST", "confirm"),
        ("POST", "change"), ("POST", "remove"), ("POST", "disable"),
        ("POST", "preview"),
        ("POST", "cancel"),
        ("POST", "start"),
        ("POST", "progress"),
        ("POST", "stop"),
        ("POST", "retry"),
    ]

    private static let localMemory = Set(memoryOperations.map {
        "\($0.0) /api/v1/orgs/{slug}/settings/memory/\($0.1)"
    })

    // MARK: - Tests

    @Test("Memory settings are browser-included and local-only across equivalent targets")
    func memoryConnectionIsLocalOnly() throws {
        let (included, excluded) = try Self.loadClassification()
        let routes = try Self.loadOpenAPIRoutes()
        for route in Self.localMemory {
            #expect(routes.contains(route))
            #expect(included.contains(route))
            #expect(!excluded.contains(route))
        }

        let policy = SurfaceAllowList.default
        for prefix in ["/api/v1/orgs/alpha", "/orgs/alpha", "/api/v1", ""] {
            for (method, action) in Self.memoryOperations {
                let encoded = String(format: "%%%02X", action.utf8.first!) + String(action.dropFirst())
                for target in ["/settings/memory/" + action, "/settings/memory/" + encoded,
                               "/settings%2Fmemory%2f" + action] {
                    for suffix in ["", "/", "?probe=1", "/?probe=1", "%2F?probe=1"] {
                        let raw = prefix + target + suffix
                        let path = DaemonPathNormalizer.stripApiPrefix(
                            raw.hasSuffix("/") ? String(raw.dropLast()) : raw)
                        #expect(!policy.isAllowed(method: method, path: path, rawPath: raw),
                                "\(method) \(raw) should be DENIED")
                    }
                }
            }
            let settings = prefix + "/settings?next=/settings/memory/test"
            #expect(policy.isAllowed(method: "GET", path: DaemonPathNormalizer.stripApiPrefix(settings),
                                     rawPath: settings))
        }
    }

    @Test("retired review transports including selected-request GET are absent")
    func ownerReviewSelectionClassification() throws {
        let (included, excluded) = try Self.loadClassification()
        let routes = try Self.loadOpenAPIRoutes()
        for route in [
            "GET /api/v1/orgs/{slug}/workflows/activations/{activation_id}/review-selection",
            "POST /api/v1/orgs/{slug}/workflows/reviews/human-receipts",
            "POST /api/v1/orgs/{slug}/workflows/reviews/stages",
            "GET /api/v1/orgs/{slug}/workflows/reviews/requests/{request_id}",
        ] {
            #expect(!included.contains(route))
            #expect(!excluded.contains(route))
            #expect(!routes.contains(route))
        }
    }

    @Test("CLI secret reads deny equivalent and alternate-form targets while org-secret routes remain allowed")
    func cliSecretReadClassification() throws {
        let (included, excluded) = try Self.loadClassification()
        let policy = SurfaceAllowList.default
        let denied = [
            ("POST", "/api/v1/secrets/get"),
            ("POST", "/api/v1/secrets/list"),
        ]
        let allowed = [
            ("GET", "/api/v1/orgs/{slug}/secrets"),
            ("POST", "/api/v1/orgs/{slug}/secrets"),
            ("PUT", "/api/v1/orgs/{slug}/secrets/{name}"),
            ("DELETE", "/api/v1/orgs/{slug}/secrets/{name}"),
            ("POST", "/api/v1/orgs/{slug}/secrets/key-status"),
            ("GET", "/api/v1/orgs/{slug}/secrets/operations/{operation_id}"),
        ]
        for (entries, expected) in [(denied, false), (allowed, true)] {
            for (method, template) in entries {
                let route = "\(method) \(template)"
                #expect(included.contains(route) == expected)
                #expect(excluded.contains(route) == !expected)
                // Names matching CLI operations must remain safe for org CRUD methods.
                for name in ["get", "list"] {
                    let concrete = Self.concretize(template
                        .replacingOccurrences(of: "{name}", with: name)
                        .replacingOccurrences(of: "{operation_id}", with: "operation-1"))
                    for target in [concrete, DaemonPathNormalizer.stripApiPrefix(concrete)] {
                        let variants = Set([
                            target,
                            target.replacingOccurrences(of: "/get", with: "/%67et")
                                .replacingOccurrences(of: "/list", with: "/%6cist"),
                            target.replacingOccurrences(of: "/list", with: "/%6Cist"),
                            target.replacingOccurrences(of: "/secrets/", with: "/secrets%2f"),
                            target.replacingOccurrences(of: "/secrets/", with: "/secrets%2F"),
                        ])
                        for variant in variants {
                            for suffix in ["", "/", "?probe=1", "/?probe=1"] {
                                let raw = variant + suffix
                                // Match HomeConnector's input: queries and escapes remain in path.
                                let path = DaemonPathNormalizer.stripApiPrefix(
                                    raw.hasSuffix("/") ? String(raw.dropLast()) : raw)
                                #expect(policy.isAllowed(method: method, path: path, rawPath: raw) == expected,
                                        "\(method) \(raw) should be \(expected ? "ALLOWED" : "DENIED")")
                            }
                        }
                    }
                }
            }
        }

        // The daemon's HTTP parser drops authority and literal fragments.
        // Deny the whole alternate-target class, in prefixed and normalized forms.
        for (method, target) in denied {
            for form in [target, DaemonPathNormalizer.stripApiPrefix(target)] {
                for raw in [
                    "http://localhost\(form)", "https://localhost\(form)",
                    "http://localhost:28443\(form)", "https://localhost:28443\(form)",
                    "http://fixture@localhost\(form)", "https://fixture@localhost\(form)",
                    "http://localhost\(form)?probe=1", "https://localhost\(form)?probe=1",
                    "\(form)#probe", "\(form)?probe=1#probe", "\(form)#probe?query=1",
                    "/\(form)",
                ] {
                    let path = DaemonPathNormalizer.stripApiPrefix(
                        raw.hasSuffix("/") ? String(raw.dropLast()) : raw)
                    #expect(!policy.isAllowed(method: method, path: path, rawPath: raw),
                            "\(method) \(raw) should be DENIED")
                }
            }
        }
        // Admission is method-independent, including paths otherwise allowed.
        for raw in ["", "*", "localhost:28443", "api/v1/health", "//localhost/api/v1/health",
                    "/api/v1/health#probe", "/api/v1/health?probe=1#fragment"] {
            for method in ["GET", "POST", "PUT", "DELETE"] {
                #expect(!policy.isAllowed(method: method, path: DaemonPathNormalizer.stripApiPrefix(raw), rawPath: raw),
                        "\(method) \(raw) should be DENIED")
            }
        }
    }

    @Test("THR299 agent-only writer and advisory reader mirror classification in both forms")
    func failedContinuationClassification() throws {
        let (included, excluded) = try Self.loadClassification()
        let post = "/api/v1/orgs/{slug}/tasks/{task_id}/reconcile-failed-continuation"
        let get = "/api/v1/orgs/{slug}/tasks/{task_id}/retry-verification"
        #expect(excluded.contains("POST \(post)"))
        #expect(included.contains("GET \(get)"))
        let policy = SurfaceAllowList.default
        for (method, template, expected) in [("POST", post, false), ("GET", get, true)] {
            let concrete = Self.concretize(template)
            let normalized = DaemonPathNormalizer.stripApiPrefix(concrete)
            for raw in [concrete, normalized] {
                #expect(policy.isAllowed(method: method, path: normalized, rawPath: raw) == expected)
            }
        }
    }

    @Test("auth bootstrap is locally intercepted (included but denied)")
    func authBootstrapIsLocallyIntercepted() throws {
        let policy = SurfaceAllowList.default
        // The browser-facing auth bootstrap must be denied at the connector
        // because ClientBridge intercepts it locally.
        #expect(!policy.isAllowed(method: "GET", path: "/auth/bootstrap", rawPath: "/api/v1/auth/bootstrap"))
    }
    func classificationJSONIsLoadable() throws {
        let (included, excluded) = try Self.loadClassification()
        #expect(!included.isEmpty, "included set should not be empty")
        #expect(!excluded.isEmpty, "excluded set should not be empty")
    }

    @Test("openapi.json is loadable and has routes")
    func openAPIJSONIsLoadable() throws {
        let routes = try Self.loadOpenAPIRoutes()
        #expect(!routes.isEmpty, "openapi routes should not be empty")
    }

    @Test("all EXCLUDED routes are DENIED by SurfaceAllowList.default (concrete paths, prefixed)")
    func allExcludedRoutesDenied() throws {
        let (_, excluded) = try Self.loadClassification()
        let policy = SurfaceAllowList.default
        let queryParameters = [
            "GET /api/v1/orgs/{slug}/tasks/{task_id}/session-deadline": "?agent=dev_agent&session_id=sess-1",
            "GET /api/v1/orgs/{slug}/workflows/sequential/source-runs": "?session_id=sess-1&cursor=next-page",
        ]

        for route in excluded.sorted() {
            let parts = route.split(separator: " ", maxSplits: 1)
            guard parts.count == 2 else {
                Issue.record("Invalid route format: \(route)")
                continue
            }
            let method = String(parts[0])
            let templatePath = String(parts[1])
            let concretePath = Self.concretize(templatePath)
            let normalizedPath = DaemonPathNormalizer.stripApiPrefix(concretePath)

            let allowed = policy.isAllowed(method: method, path: normalizedPath, rawPath: concretePath)
            #expect(!allowed, "\(route) (concrete: \(concretePath)) should be DENIED but was ALLOWED")
            if let query = queryParameters[route] {
                for form in [concretePath, normalizedPath] {
                    for suffix in [query, "/" + query] {
                        let raw = form + suffix
                        // HomeConnector retains the query in both policy inputs.
                        let path = DaemonPathNormalizer.stripApiPrefix(raw)
                        #expect(!policy.isAllowed(method: method, path: path, rawPath: raw),
                                "\(method) \(raw) should be DENIED")
                    }
                }
            }
        }
    }

    @Test("INCLUDED routes follow the remote policy (concrete paths, prefixed)")
    func includedRoutesFollowRemotePolicy() throws {
        let (included, _) = try Self.loadClassification()
        let policy = SurfaceAllowList.default

        for route in included.sorted() {
            // Skip locally-intercepted routes (e.g. auth/bootstrap is
            // browser-facing but intercepted by ClientBridge, not proxied).
            if Self.locallyIntercepted.contains(route) { continue }

            let parts = route.split(separator: " ", maxSplits: 1)
            guard parts.count == 2 else {
                Issue.record("Invalid route format: \(route)")
                continue
            }
            let method = String(parts[0])
            let templatePath = String(parts[1])
            let concretePath = Self.concretize(templatePath)
            let normalizedPath = DaemonPathNormalizer.stripApiPrefix(concretePath)

            let allowed = policy.isAllowed(method: method, path: normalizedPath, rawPath: concretePath)
            if Self.localMemory.contains(route) {
                #expect(!allowed, "\(route) must be DENIED even for a paired device")
            } else {
                #expect(allowed, "\(route) (concrete: \(concretePath), normalized: \(normalizedPath)) should be ALLOWED but was DENIED")
            }
            if method == "GET", ["/tasks", "/workflows/sequential/runs"].contains(normalizedPath) {
                for form in [concretePath, normalizedPath] {
                    for query in [
                        "?next=/tasks/TASK-123/session-deadline&source=/workflows/sequential/source-runs",
                        "?source=/workflows/sequential/source-runs&next=/tasks/TASK-123/session-deadline",
                        "?before=/tasks/TASK-123/session-deadline",
                        "?before=/workflows/sequential/source-runs",
                    ] {
                        let raw = form + query
                        #expect(policy.isAllowed(method: method, path: DaemonPathNormalizer.stripApiPrefix(raw), rawPath: raw),
                                "\(method) \(raw) should remain ALLOWED")
                    }
                }
            }
        }
    }

    @Test("every OpenAPI route is classified (no unclassified routes)")
    func noUnclassifiedRoutes() throws {
        let (included, excluded) = try Self.loadClassification()
        let allRoutes = try Self.loadOpenAPIRoutes()

        let classified = included.union(excluded)
        let unclassified = allRoutes.subtracting(classified)

        if !unclassified.isEmpty {
            let sorted = unclassified.sorted().joined(separator: "\n  ")
            Issue.record("Unclassified OpenAPI routes (add to route-classification.json):\n  \(sorted)")
        }
        #expect(unclassified.isEmpty, "All OpenAPI routes must be classified in route-classification.json")
    }

    @Test("browser adapter list/status are allowed and operator-only bind-profile is denied")
    func browserAdapterRoutesAllowed() throws {
        let policy = SurfaceAllowList.default

        #expect(policy.isAllowed(method: "GET", path: "/runtime/adapters", rawPath: "/api/v1/runtime/adapters"),
                "Browser adapter list remains included in the route contract")

        // Browser Settings/onboarding polls adapter status:
        //   web/src/shared/connect/useRuntimeConnect.ts → adapters.getAdapter(id)
        let statusAllowed = policy.isAllowed(
            method: "GET",
            path: "/runtime/adapters/adapter-1",
            rawPath: "/api/v1/runtime/adapters/adapter-1"
        )
        #expect(statusAllowed, "GET /runtime/adapters/{adapter_id} must be ALLOWED for browser status poll")

        // THR-107 slice 3 retired manual browser binding. The existing contract
        // retains this route only as operator disposition/recovery tooling.
        let bindAllowed = policy.isAllowed(
            method: "POST",
            path: "/runtime/adapters/adapter-1/bind-profile",
            rawPath: "/api/v1/runtime/adapters/adapter-1/bind-profile"
        )
        #expect(!bindAllowed, "POST /runtime/adapters/{adapter_id}/bind-profile must be DENIED per the route contract")
    }

    @Test("CLI-only adapter submit is DENIED remotely")
    func adapterSubmitDenied() throws {
        let policy = SurfaceAllowList.default
        // POST /runtime/adapters/submit uses scoped hrreg_ token; browser never calls it
        let submitAllowed = policy.isAllowed(
            method: "POST",
            path: "/runtime/adapters/submit",
            rawPath: "/api/v1/runtime/adapters/submit"
        )
        #expect(!submitAllowed, "POST /runtime/adapters/submit must be DENIED for remote (CLI-only scoped token)")
    }

    @Test("no stale classification entries (no route in JSON that doesn't exist in OpenAPI)")
    func noStaleClassificationEntries() throws {
        let (included, excluded) = try Self.loadClassification()
        let allRoutes = try Self.loadOpenAPIRoutes()
        let classified = included.union(excluded)

        let stale = classified.subtracting(allRoutes)
        if !stale.isEmpty {
            let sorted = stale.sorted().joined(separator: "\n  ")
            Issue.record("Stale classification entries (route not in openapi.json):\n  \(sorted)")
        }
        #expect(stale.isEmpty, "Classification entries must match existing OpenAPI routes")
    }
}
