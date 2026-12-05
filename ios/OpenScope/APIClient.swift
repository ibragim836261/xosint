import Foundation

enum APIError: LocalizedError {
    case invalidURL, message(String), unauthorized
    var errorDescription: String? {
        switch self {
        case .invalidURL: "Enter a valid HTTPS server URL."
        case .message(let message): message
        case .unauthorized: "Your session expired. Sign in again."
        }
    }
}

final class APIClient {
    var baseURL: URL
    var token: String?
    private let session: URLSession
    private let decoder = JSONDecoder()

    init(baseURL: String = UserDefaults.standard.string(forKey: "serverURL") ?? "https://your-server.example") {
        let cleaned = baseURL.trimmingCharacters(in: CharacterSet(charactersIn: "/ "))
        self.baseURL = URL(string: cleaned.hasSuffix("/") ? String(cleaned.dropLast()) : cleaned) ?? URL(string: "https://your-server.example")!
        let configuration = URLSessionConfiguration.ephemeral
        configuration.waitsForConnectivity = true
        configuration.timeoutIntervalForRequest = 25
        configuration.timeoutIntervalForResource = 45
        self.session = URLSession(configuration: configuration)
    }

    func setServer(_ value: String) throws {
        guard let url = URL(string: value.trimmingCharacters(in: CharacterSet(charactersIn: "/ "))),
              url.scheme == "https", url.host != nil else { throw APIError.invalidURL }
        baseURL = url
        UserDefaults.standard.set(url.absoluteString, forKey: "serverURL")
    }

    func request<T: Decodable>(_ path: String, method: String = "GET", body: Encodable? = nil, as: T.Type = T.self) async throws -> T {
        let (data, response) = try await send(path, method: method, body: body)
        guard let http = response as? HTTPURLResponse else { throw APIError.message("The server returned an invalid response.") }
        if http.statusCode == 401 { throw APIError.unauthorized }
        guard (200..<300).contains(http.statusCode) else { throw parseError(data, status: http.statusCode) }
        return try decoder.decode(T.self, from: data)
    }

    func download(_ path: String) async throws -> (Data, String) {
        let (data, response) = try await send(path, method: "GET", body: nil)
        guard let http = response as? HTTPURLResponse else { throw APIError.message("The server returned an invalid response.") }
        guard (200..<300).contains(http.statusCode) else { throw parseError(data, status: http.statusCode) }
        let filename = http.value(forHTTPHeaderField: "Content-Disposition")?.components(separatedBy: "filename=").last?.trimmingCharacters(in: CharacterSet(charactersIn: "\"")) ?? "openscope-report"
        return (data, filename)
    }

    private func send(_ path: String, method: String, body: Encodable?) async throws -> (Data, URLResponse) {
        guard let url = URL(string: path, relativeTo: baseURL)?.absoluteURL else { throw APIError.invalidURL }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONEncoder().encode(AnyEncodable(body))
        }
        return try await session.data(for: request)
    }

    private func parseError(_ data: Data, status: Int) -> APIError {
        if let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let detail = object["detail"] as? String {
            return .message(detail)
        }
        return .message("Request failed (\(status)).")
    }
}

private struct AnyEncodable: Encodable {
    private let encodeValue: (Encoder) throws -> Void
    init(_ value: Encodable) { encodeValue = value.encode }
    func encode(to encoder: Encoder) throws { try encodeValue(encoder) }
}

struct LoginPayload: Encodable { let email: String; let password: String }
struct RegisterPayload: Encodable { let email: String; let password: String; let displayName: String; enum CodingKeys: String, CodingKey { case email, password, displayName = "display_name" } }
struct SearchPayload: Encodable { let module: String; let target: String; let authorizedAsset: Bool; enum CodingKeys: String, CodingKey { case module, target, authorizedAsset = "authorized_asset" } }
struct IntegrationPayload: Encodable { let enabled: Bool; let secret: String? }

