import Foundation
import SwiftUI

@MainActor
final class AppModel: ObservableObject {
    let api = APIClient()
    @Published var user: UserProfile?
    @Published var history: [SearchRecord] = []
    @Published var integrations: [IntegrationStatus] = []
    @Published var adminOverview: AdminOverview?
    @Published var adminUsers: [AdminUser] = []
    @Published var activeSearch: SearchRecord?
    @Published var telegramLinked = false
    @Published var telegramLinkCode: String?
    @Published var busy = false
    @Published var errorMessage: String?
    @Published var message: String?

    func restoreSession() async {
        api.token = KeychainStore.read()
        guard api.token != nil else { return }
        do {
            user = try await api.request("/api/v1/users/me")
            await refresh()
        } catch {
            logout()
        }
    }

    func login(email: String, password: String) async {
        busy = true; errorMessage = nil
        defer { busy = false }
        do {
            let result: AuthResponse = try await api.request("/api/v1/auth/login", method: "POST", body: LoginPayload(email: email, password: password))
            setSession(result)
            await refresh()
        } catch { errorMessage = error.localizedDescription }
    }

    func register(email: String, password: String, name: String) async {
        busy = true; errorMessage = nil
        defer { busy = false }
        do {
            let result: AuthResponse = try await api.request("/api/v1/auth/register", method: "POST", body: RegisterPayload(email: email, password: password, displayName: name))
            setSession(result)
            await refresh()
        } catch { errorMessage = error.localizedDescription }
    }

    func setSession(_ response: AuthResponse) {
        api.token = response.accessToken
        KeychainStore.save(response.accessToken)
        user = response.user
    }

    func logout() {
        KeychainStore.clear()
        api.token = nil
        user = nil
        history = []
        integrations = []
        activeSearch = nil
    }

    func refresh() async {
        await loadHistory()
        await loadIntegrations()
        await loadTelegramStatus()
    }

    func loadHistory() async {
        do { history = try await api.request("/api/v1/searches?limit=100") }
        catch { errorMessage = error.localizedDescription }
    }

    func loadIntegrations() async {
        do { integrations = try await api.request("/api/v1/integrations") }
        catch { errorMessage = error.localizedDescription }
    }

    func loadTelegramStatus() async {
        do {
            let status: TelegramLinkStatus = try await api.request("/api/v1/users/me/telegram")
            telegramLinked = status.linked
        } catch { errorMessage = error.localizedDescription }
    }

    func createTelegramLinkCode() async {
        do {
            let response: TelegramLinkCode = try await api.request("/api/v1/users/me/telegram/link-code", method: "POST")
            telegramLinkCode = response.code
        } catch { errorMessage = error.localizedDescription }
    }

    func submitSearch(module: SearchModule, target: String, authorized: Bool) async {
        busy = true; errorMessage = nil; message = nil
        defer { busy = false }
        do {
            let record: SearchRecord = try await api.request("/api/v1/searches", method: "POST", body: SearchPayload(module: module.rawValue, target: target, authorizedAsset: authorized))
            activeSearch = record
            message = "Search queued. Results will sync to your Telegram bot and dashboard."
            await loadHistory()
        } catch { errorMessage = error.localizedDescription }
    }

    func refreshSearch(_ id: UUID) async {
        do {
            let record: SearchRecord = try await api.request("/api/v1/searches/\(id)")
            activeSearch = record
            await loadHistory()
        } catch { errorMessage = error.localizedDescription }
    }

    func deleteSearch(_ id: UUID) async {
        do {
            let _: DeletedResponse = try await api.request("/api/v1/searches/\(id)", method: "DELETE")
            history.removeAll { $0.id == id }
            if activeSearch?.id == id { activeSearch = nil }
        } catch { errorMessage = error.localizedDescription }
    }

    func export(_ record: SearchRecord, format: String) async -> URL? {
        do {
            let (data, filename) = try await api.download("/api/v1/searches/\(record.id)/report.\(format)")
            let safeName = filename.replacingOccurrences(of: "..", with: "")
            let destination = FileManager.default.temporaryDirectory.appendingPathComponent(safeName)
            try data.write(to: destination, options: .atomic)
            return destination
        } catch { errorMessage = error.localizedDescription; return nil }
    }

    func saveIntegration(_ provider: String, enabled: Bool, secret: String?) async {
        busy = true; errorMessage = nil
        defer { busy = false }
        do {
            let _: IntegrationStatus = try await api.request("/api/v1/admin/integrations/\(provider)", method: "PUT", body: IntegrationPayload(enabled: enabled, secret: secret))
            message = "Integration settings saved."
            await loadIntegrations()
        } catch { errorMessage = error.localizedDescription }
    }

    func startGitHubOAuth() async -> URL? {
        do {
            let response: OAuthStart = try await api.request("/api/v1/oauth/github/start", method: "POST")
            return URL(string: response.authorizeURL)
        } catch { errorMessage = error.localizedDescription; return nil }
    }

    func disconnect(_ provider: String) async {
        do {
            let _: DeletedResponse = try await api.request("/api/v1/oauth/connections/\(provider)", method: "DELETE")
            message = "\(provider) disconnected."
            await loadIntegrations()
        } catch { errorMessage = error.localizedDescription }
    }

    func loadAdmin() async {
        do {
            adminOverview = try await api.request("/api/v1/admin/overview")
            adminUsers = try await api.request("/api/v1/admin/users")
        } catch { errorMessage = error.localizedDescription }
    }

    func deleteAccount() async {
        do {
            let _: DeletedResponse = try await api.request("/api/v1/users/me?confirm=true", method: "DELETE")
            logout()
        } catch { errorMessage = error.localizedDescription }
    }

    func setServer(_ value: String) {
        do { try api.setServer(value); message = "Server address saved. Sign in to this server."; logout() }
        catch { errorMessage = error.localizedDescription }
    }
}

struct DeletedResponse: Decodable { let deleted: Bool? }
struct OAuthStart: Decodable { let authorizeURL: String; enum CodingKeys: String, CodingKey { case authorizeURL = "authorize_url" } }
struct TelegramLinkStatus: Decodable { let linked: Bool }
struct TelegramLinkCode: Decodable { let code: String; let expiresInSeconds: Int; enum CodingKeys: String, CodingKey { case code, expiresInSeconds = "expires_in_seconds" } }

