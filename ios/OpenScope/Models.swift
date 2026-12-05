import Foundation

enum SearchModule: String, CaseIterable, Identifiable {
    case username, social, domain, website, emailExposure = "email_exposure"
    case phoneDirectory = "phone_directory", company, breachNotification = "breach_notification"
    case webMentions = "web_mentions", metadata, imageReverse = "image_reverse"

    var id: String { rawValue }
    var title: String {
        switch self {
        case .username: "Username Intelligence"
        case .social: "Public Social Media"
        case .domain: "Domain Intelligence"
        case .website: "Website Intelligence"
        case .emailExposure: "Email Exposure Checker"
        case .phoneDirectory: "Phone Directory Checker"
        case .company: "Company Intelligence"
        case .breachNotification: "Breach Notifications"
        case .webMentions: "Public Web Mentions"
        case .metadata: "Metadata Analysis"
        case .imageReverse: "Image Reverse Search"
        }
    }
    var hint: String {
        switch self {
        case .username, .social: "Check public profile pages on supported services."
        case .domain: "Public DNS, TLS certificate, and registration records."
        case .website: "Inspect public HTTPS security headers and metadata."
        case .emailExposure, .breachNotification: "Official breach notifications. Use only for your own email or an authorized asset."
        case .phoneDirectory: "Search public organization contact pages. Use only your own or authorized number."
        case .company: "Public organization and domain information."
        case .webMentions: "Find public web pages through the configured search API."
        case .metadata: "Inspect public website metadata and security headers."
        case .imageReverse: "Search a public image URL using the configured licensed API."
        }
    }
    var requiresConsent: Bool { [.emailExposure, .phoneDirectory, .breachNotification, .imageReverse].contains(self) }
}

struct AuthResponse: Decodable {
    let accessToken: String
    let user: UserProfile
    enum CodingKeys: String, CodingKey { case accessToken = "access_token", user }
}

struct UserProfile: Decodable, Identifiable {
    let id: UUID
    let email: String?
    let displayName: String?
    let role: String
    let createdAt: String
    enum CodingKeys: String, CodingKey { case id, email, role, displayName = "display_name", createdAt = "created_at" }
}

struct SearchRecord: Decodable, Identifiable {
    let id: UUID
    let module: String
    let targetLabel: String
    let status: String
    let results: [Finding]
    let errorSummary: String?
    let createdAt: String
    let completedAt: String?
    enum CodingKeys: String, CodingKey {
        case id, module, status, results
        case targetLabel = "target_label", errorSummary = "error_summary", createdAt = "created_at", completedAt = "completed_at"
    }
    var moduleTitle: String { SearchModule(rawValue: module)?.title ?? module }
}

struct Finding: Decodable, Identifiable {
    let id = UUID()
    let kind: String?
    let module: String?
    let status: String?
    let message: String?
    let source: String?
    let title: String?
    let url: String?
    let confidence: Double?
    let observedAt: String?
    let evidence: [String: JSONValue]?
    enum CodingKeys: String, CodingKey { case kind, module, status, message, source, title, url, confidence, evidence, observedAt = "observed_at" }
    var displayTitle: String { title ?? message ?? "Finding" }
}

enum JSONValue: Decodable {
    case string(String), number(Double), bool(Bool), object([String: JSONValue]), array([JSONValue]), null
    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() { self = .null }
        else if let v = try? container.decode(Bool.self) { self = .bool(v) }
        else if let v = try? container.decode(Double.self) { self = .number(v) }
        else if let v = try? container.decode(String.self) { self = .string(v) }
        else if let v = try? container.decode([String: JSONValue].self) { self = .object(v) }
        else if let v = try? container.decode([JSONValue].self) { self = .array(v) }
        else { self = .null }
    }
    var display: String {
        switch self {
        case .string(let value): value
        case .number(let value): String(value)
        case .bool(let value): String(value)
        case .object, .array: "Structured evidence"
        case .null: "—"
        }
    }
}

struct IntegrationStatus: Decodable, Identifiable {
    let provider: String
    let enabled: Bool
    let configured: Bool
    let updatedAt: String?
    var id: String { provider }
    enum CodingKeys: String, CodingKey { case provider, enabled, configured, updatedAt = "updated_at" }
}

struct AdminOverview: Decodable {
    let users: Int
    let searches: Int
    let queued: Int
    let failed: Int
}

struct AdminUser: Decodable, Identifiable {
    let id: String
    let email: String?
    let displayName: String?
    let role: String
    let isActive: Bool
    let createdAt: String
    enum CodingKeys: String, CodingKey { case id, email, role, displayName = "display_name", isActive = "is_active", createdAt = "created_at" }
}

