import Charts
import SwiftUI
import UIKit

private let ink = Color(red: 0.04, green: 0.07, blue: 0.12)
private let surface = Color(red: 0.075, green: 0.105, blue: 0.16)
private let surfaceRaised = Color(red: 0.095, green: 0.14, blue: 0.21)
private let muted = Color(red: 0.58, green: 0.65, blue: 0.75)
private let mint = Color(red: 0.36, green: 0.86, blue: 0.75)

private struct ChartPoint: Identifiable {
    let day: String
    let count: Int
    var id: String { day }
}

struct RootView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        Group {
            if model.user == nil { SignInView() }
            else { MainTabsView() }
        }
        .background(ink.ignoresSafeArea())
        .alert("OpenScope", isPresented: Binding(get: { model.errorMessage != nil }, set: { if !$0 { model.errorMessage = nil } })) {
            Button("OK", role: .cancel) { model.errorMessage = nil }
        } message: { Text(model.errorMessage ?? "") }
        .onOpenURL { url in
            if url.scheme == "openscope" { Task { await model.loadIntegrations(); await model.loadTelegramStatus() } }
        }
    }
}

struct SignInView: View {
    @EnvironmentObject private var model: AppModel
    @State private var isRegister = false
    @State private var name = ""
    @State private var email = ""
    @State private var password = ""
    @State private var server = UserDefaults.standard.string(forKey: "serverURL") ?? "https://your-server.example"

    var body: some View {
        ZStack {
            LinearGradient(colors: [Color(red: 0.08, green: 0.18, blue: 0.27), ink, ink], startPoint: .topTrailing, endPoint: .bottomLeading).ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    HStack(spacing: 12) {
                        Image(systemName: "scope").font(.system(size: 22, weight: .bold)).foregroundStyle(mint).frame(width: 48, height: 48).background(mint.opacity(0.12), in: RoundedRectangle(cornerRadius: 15))
                        VStack(alignment: .leading, spacing: 3) { Text("OPENSCOPE").font(.caption2.weight(.bold)).tracking(2.2).foregroundStyle(mint); Text("Intelligence workspace").font(.headline) }
                    }.padding(.bottom, 10)
                    Text(isRegister ? "Create your workspace" : "Welcome back").font(.system(size: 30, weight: .bold, design: .rounded))
                    Text("Search public sources. Keep every report in sync.").foregroundStyle(muted)
                    VStack(spacing: 13) {
                        if isRegister { input("Display name", text: $name, icon: "person") }
                        input("Email", text: $email, icon: "envelope", content: .emailAddress)
                        SecureField("Password\(isRegister ? " · 12 characters minimum" : "")", text: $password).textContentType(isRegister ? .newPassword : .password).textInputAutocapitalization(.never).padding(14).background(ink, in: RoundedRectangle(cornerRadius: 12))
                        input("HTTPS server address", text: $server, icon: "server.rack", content: .URL)
                    }.padding(16).background(surface, in: RoundedRectangle(cornerRadius: 20)).overlay(RoundedRectangle(cornerRadius: 20).stroke(.white.opacity(0.06)))
                    Button {
                        Task {
                            do { try model.api.setServer(server) }
                            catch { model.errorMessage = error.localizedDescription; return }
                            if isRegister { await model.register(email: email, password: password, name: name) }
                            else { await model.login(email: email, password: password) }
                        }
                    } label: {
                        HStack { if model.busy { ProgressView().tint(ink) }; Text(isRegister ? "Create account" : "Sign in").fontWeight(.bold) }.frame(maxWidth: .infinity).padding(15).foregroundStyle(ink).background(mint, in: RoundedRectangle(cornerRadius: 12))
                    }.disabled(model.busy || email.isEmpty || password.isEmpty)
                    Button(isRegister ? "Already have an account? Sign in" : "New to OpenScope? Create an account") { withAnimation(.easeInOut(duration: 0.2)) { isRegister.toggle() } }.font(.subheadline).foregroundStyle(muted).frame(maxWidth: .infinity)
                    Text("Public sources only · Secure server sync · No provider secrets in this app").font(.caption).foregroundStyle(muted).multilineTextAlignment(.center).frame(maxWidth: .infinity).padding(.top, 6)
                }.padding(24).frame(maxWidth: 560).frame(maxWidth: .infinity, minHeight: 680)
            }
        }
    }

    private func input(_ title: String, text: Binding<String>, icon: String, content: UITextContentType? = nil) -> some View {
        HStack(spacing: 10) { Image(systemName: icon).foregroundStyle(muted).frame(width: 20); TextField(title, text: text).textContentType(content).textInputAutocapitalization(.never).autocorrectionDisabled() }.padding(14).background(ink, in: RoundedRectangle(cornerRadius: 12))
    }
}

struct MainTabsView: View {
    var body: some View {
        TabView {
            DashboardView().tabItem { Label("Dashboard", systemImage: "square.grid.2x2.fill") }
            SearchView().tabItem { Label("Search", systemImage: "magnifyingglass") }
            HistoryView().tabItem { Label("History", systemImage: "clock.arrow.circlepath") }
            SourcesView().tabItem { Label("Sources", systemImage: "point.3.connected.trianglepath.dotted") }
            MoreView().tabItem { Label("More", systemImage: "ellipsis") }
        }.tint(mint).toolbarBackground(surface, for: .tabBar).toolbarBackground(.visible, for: .tabBar)
    }
}

struct DashboardView: View {
    @EnvironmentObject private var model: AppModel
    private var completed: Int { model.history.filter { $0.status == "completed" || $0.status == "partial" }.count }
    private var active: Int { model.history.filter { $0.status == "queued" || $0.status == "running" }.count }
    private var chartValues: [ChartPoint] {
        let calendar = Calendar.current
        return (0..<7).reversed().map { offset in
            let date = calendar.date(byAdding: .day, value: -offset, to: Date()) ?? Date()
            let count = model.history.filter { record in
                guard let parsed = ISO8601DateFormatter().date(from: record.createdAt) else { return false }
                return calendar.isDate(parsed, inSameDayAs: date)
            }.count
            return ChartPoint(day: date.formatted(.dateTime.weekday(.narrow)), count: count)
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    header("Dashboard", caption: "PUBLIC SOURCE INTELLIGENCE")
                    HStack(spacing: 10) {
                        metric("SEARCHES", "\(model.history.count)", icon: "magnifyingglass")
                        metric("COMPLETED", "\(completed)", icon: "checkmark.circle")
                        metric("ACTIVE", "\(active)", icon: "arrow.trianglehead.2.clockwise")
                    }
                    panel {
                        VStack(alignment: .leading, spacing: 10) {
                            HStack { Text("Activity").font(.headline); Spacer(); Text("LAST 7 DAYS").font(.caption2.weight(.bold)).tracking(1).foregroundStyle(muted) }
                            Chart(chartValues) { row in
                                BarMark(x: .value("Day", row.day), y: .value("Searches", row.count)).foregroundStyle(LinearGradient(colors: [mint, Color.blue.opacity(0.8)], startPoint: .top, endPoint: .bottom)).cornerRadius(5).annotation(position: .top) { if row.count > 0 { Text("\(row.count)").font(.caption2).foregroundStyle(muted) } }
                            }.chartYAxis(.hidden).frame(height: 145)
                        }
                    }
                    HStack { Text("Recent searches").font(.headline); Spacer(); Text("\(model.history.count) total").font(.caption).foregroundStyle(muted) }
                    if model.history.isEmpty { emptyCard("Your research starts here", detail: "Open Search to run a public source check.", icon: "scope") }
                    ForEach(model.history.prefix(5)) { record in SearchCard(record: record) }
                    privacyNote
                }.padding(18)
            }.background(ink).refreshable { await model.refresh() }.task { await model.refresh() }
        }
    }
}

struct SearchView: View {
    @EnvironmentObject private var model: AppModel
    @State private var module: SearchModule = .username
    @State private var target = ""
    @State private var authorized = false
    private var consentRequired: Bool {
        module.requiresConsent || target.contains("@") || target.filter { $0.isNumber }.count >= 7
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    header("Search", caption: "11 MODULAR CHECKS")
                    panel {
                        VStack(alignment: .leading, spacing: 14) {
                            Text("Choose an intelligence module").font(.headline)
                            Picker("Module", selection: $module) { ForEach(SearchModule.allCases) { item in Text(item.title).tag(item) } }.pickerStyle(.menu).tint(mint).frame(maxWidth: .infinity, alignment: .leading).padding(10).background(ink, in: RoundedRectangle(cornerRadius: 10))
                            Text(module.hint).font(.caption).foregroundStyle(muted)
                            TextField("Username, domain, organization, or HTTPS URL", text: $target, axis: .vertical).lineLimit(1...3).textInputAutocapitalization(.never).autocorrectionDisabled().padding(13).background(ink, in: RoundedRectangle(cornerRadius: 11))
                            if consentRequired {
                                Toggle(isOn: $authorized) { Text("This target is mine, or I am authorized to assess it.").font(.caption).foregroundStyle(muted) }.tint(mint)
                            }
                            Button { Task { let previousID = model.activeSearch?.id; await model.submitSearch(module: module, target: target, authorized: authorized); if model.activeSearch?.id != previousID { target = ""; authorized = false } } } label: { HStack { if model.busy { ProgressView().tint(ink) }; Image(systemName: "sparkle.magnifyingglass"); Text("Run public source search").fontWeight(.semibold) }.frame(maxWidth: .infinity).padding(13).foregroundStyle(ink).background(mint, in: RoundedRectangle(cornerRadius: 11)) }.disabled(target.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || (consentRequired && !authorized) || model.busy)
                            if let message = model.message { Text(message).font(.caption).foregroundStyle(mint) }
                        }
                    }
                    if let record = model.activeSearch { SearchDetail(record: record).task(id: record.id) { await poll(record.id) } }
                    privacyNote
                }.padding(18)
            }.background(ink).navigationBarTitleDisplayMode(.inline).onChange(of: target) { _, _ in authorized = false }.onChange(of: module) { _, _ in authorized = false }
        }
    }

    private func poll(_ id: UUID) async {
        while !Task.isCancelled {
            if let current = model.activeSearch, ["completed", "partial", "failed"].contains(current.status) { return }
            try? await Task.sleep(for: .seconds(3))
            if Task.isCancelled { return }
            await model.refreshSearch(id)
        }
    }
}

struct HistoryView: View {
    @EnvironmentObject private var model: AppModel
    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    header("Search history", caption: "SYNCED ACROSS YOUR CLIENTS")
                    if model.history.isEmpty { emptyCard("No searches yet", detail: "Your Telegram and iOS searches will appear here.", icon: "clock") }
                    ForEach(model.history) { record in NavigationLink { SearchDetail(record: record) } label: { SearchCard(record: record) }.buttonStyle(.plain) }
                }.padding(18)
            }.background(ink).refreshable { await model.loadHistory() }.task { await model.loadHistory() }
        }
    }
}

struct SearchDetail: View {
    @EnvironmentObject private var model: AppModel
    let record: SearchRecord
    @State private var shareURL: URL?
    @State private var exportKind: String?
    @State private var showDelete = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack { Text(record.moduleTitle).font(.headline); Spacer(); StatusBadge(status: model.activeSearch?.id == record.id ? model.activeSearch?.status ?? record.status : record.status) }
            Text(record.targetLabel).font(.subheadline.weight(.semibold))
            Text("Started · \(record.createdAt)").font(.caption2).foregroundStyle(muted)
            if let error = record.errorSummary { Text(error).font(.caption).foregroundStyle(.red) }
            let findings = model.activeSearch?.id == record.id ? model.activeSearch?.results ?? record.results : record.results
            ForEach(findings) { finding in FindingCard(finding: finding) }
            HStack {
                Button { Task { shareURL = await model.export(record, format: "pdf"); exportKind = "PDF" } } label: { Label("PDF", systemImage: "doc.richtext") }.buttonStyle(.bordered)
                Button { Task { shareURL = await model.export(record, format: "json"); exportKind = "JSON" } } label: { Label("JSON", systemImage: "curlybraces") }.buttonStyle(.bordered)
                if let shareURL { ShareLink(item: shareURL) { Label("Share \(exportKind ?? "Report")", systemImage: "square.and.arrow.up") }.buttonStyle(.bordered) }
            }.tint(mint)
        }.padding(15).frame(maxWidth: .infinity, alignment: .leading).background(surface, in: RoundedRectangle(cornerRadius: 17)).overlay(RoundedRectangle(cornerRadius: 17).stroke(.white.opacity(0.055)))
    }
}

struct SourcesView: View {
    @EnvironmentObject private var model: AppModel
    @State private var secrets: [String: String] = [:]
    @State private var enabled: [String: Bool] = [:]
    @State private var oauth: [String] = []
    @State private var showSafari = false
    @State private var authorizeURL: URL?
    @Environment(\.openURL) private var openURL

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 15) {
                    header("Sources & Integrations", caption: "OFFICIAL APIS · MODULAR SOURCES")
                    panel {
                        VStack(alignment: .leading, spacing: 12) {
                            Text("Search providers").font(.headline)
                            Text("Provider keys stay encrypted on your server and are never included in the app.").font(.caption).foregroundStyle(muted)
                            ForEach(model.integrations) { item in
                                VStack(alignment: .leading, spacing: 9) {
                                    HStack { Text(item.provider.uppercased()).font(.subheadline.weight(.bold)); Spacer(); StatusBadge(status: item.configured ? "configured" : "setup needed") }
                                    Toggle("Enabled", isOn: Binding(get: { enabled[item.provider] ?? item.enabled }, set: { enabled[item.provider] = $0; save(item.provider) })).font(.caption).tint(mint).disabled(model.user?.role != "admin")
                                    if model.user?.role == "admin" && ["brave", "hibp", "tineye"].contains(item.provider) {
                                        SecureField(item.configured ? "Replace API key" : "Enter API key", text: Binding(get: { secrets[item.provider] ?? "" }, set: { secrets[item.provider] = $0 })).textInputAutocapitalization(.never).autocorrectionDisabled().padding(11).background(ink, in: RoundedRectangle(cornerRadius: 9))
                                        Button("Save provider settings") { save(item.provider) }.buttonStyle(.bordered).tint(mint)
                                    }
                                }.padding(.vertical, 9)
                                if item.id != model.integrations.last?.id { Divider().overlay(.white.opacity(0.08)) }
                            }
                        }
                    }
                    panel {
                        VStack(alignment: .leading, spacing: 10) {
                            Text("Your social accounts").font(.headline)
                            Text("Connect with official OAuth. OpenScope never asks for social passwords.").font(.caption).foregroundStyle(muted)
                            Button { Task { authorizeURL = await model.startGitHubOAuth(); if let authorizeURL { openURL(authorizeURL) } } } label: { Label("Connect GitHub via OAuth", systemImage: "person.crop.circle.badge.checkmark") }.buttonStyle(.borderedProminent).tint(Color(red: 0.2, green: 0.32, blue: 0.45))
                            if oauth.isEmpty { Text("No connected accounts").font(.caption).foregroundStyle(muted) }
                            ForEach(oauth, id: \.self) { provider in HStack { Label(provider.capitalized, systemImage: "checkmark.seal.fill").foregroundStyle(mint); Spacer(); Button("Disconnect") { Task { await model.disconnect(provider); await loadOAuth() } }.font(.caption).tint(.red) } }
                        }
                    }
                    panel {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("Browser runtime").font(.headline)
                            Label("Playwright browser automation", systemImage: "globe.americas.fill").foregroundStyle(mint)
                            Text("The backend can run Chromium, Firefox, or WebKit. Branded Chrome and Edge channels are supported when installed. Safari itself is not available in the Linux server image.").font(.caption).foregroundStyle(muted)
                        }
                    }
                }.padding(18)
            }.background(ink).task { await model.loadIntegrations(); await loadOAuth() }.refreshable { await model.loadIntegrations(); await loadOAuth() }
        }
    }

    private func save(_ provider: String) {
        let secret = secrets[provider].flatMap { $0.isEmpty ? nil : $0 }
        Task { await model.saveIntegration(provider, enabled: enabled[provider] ?? model.integrations.first(where: { $0.provider == provider })?.enabled ?? true, secret: secret); secrets[provider] = "" }
    }
    private func loadOAuth() async {
        do { let rows: [OAuthRow] = try await model.api.request("/api/v1/oauth/connections"); oauth = rows.map(\.provider) }
        catch { model.errorMessage = error.localizedDescription }
    }
}

struct OAuthRow: Decodable { let provider: String }

struct MoreView: View {
    @EnvironmentObject private var model: AppModel
    @State private var showDelete = false
    @State private var server = UserDefaults.standard.string(forKey: "serverURL") ?? "https://your-server.example"

    var body: some View {
        NavigationStack {
            List {
                Section("Account") {
                    LabeledContent("Signed in as", value: model.user?.displayName ?? model.user?.email ?? "Telegram user")
                    LabeledContent("Access", value: model.user?.role.capitalized ?? "User")
                    if model.user?.role == "admin" { NavigationLink { AdminView() } label: { Label("Admin Panel", systemImage: "rectangle.3.group") } }
                }
                Section("Telegram sync") {
                    Label(model.telegramLinked ? "Telegram account linked" : "Telegram account not linked", systemImage: model.telegramLinked ? "checkmark.circle.fill" : "link")
                        .foregroundStyle(model.telegramLinked ? mint : muted)
                    if let code = model.telegramLinkCode {
                        Text("/link \(code)").font(.system(.body, design: .monospaced, weight: .bold)).textSelection(.enabled)
                        Text("Send this command to your bot in a private chat within 10 minutes. Existing Telegram history will merge into this account.").font(.caption).foregroundStyle(muted)
                    }
                    Button(model.telegramLinked ? "Refresh connection status" : "Generate one-time link code") {
                        Task {
                            if model.telegramLinked { await model.loadTelegramStatus() }
                            else { await model.createTelegramLinkCode() }
                        }
                    }.disabled(model.busy)
                }
                Section("Server") {
                    TextField("HTTPS API base URL", text: $server).textInputAutocapitalization(.never).autocorrectionDisabled()
                    Button("Save server and sign out") { model.setServer(server) }.foregroundStyle(mint)
                }
                Section("Privacy") {
                    Text("Search history is synchronized on the server. Email and phone identifiers are encrypted while queued and masked in history.").font(.caption).foregroundStyle(muted)
                    Button("Sign out") { model.logout() }
                    Button("Delete account and all history", role: .destructive) { showDelete = true }
                }
                if let message = model.message { Section { Text(message).foregroundStyle(mint) } }
            }.scrollContentBackground(.hidden).background(ink).navigationTitle("Settings")
                .confirmationDialog("Delete your account and all server-side data?", isPresented: $showDelete, titleVisibility: .visible) {
                    Button("Delete account", role: .destructive) { Task { await model.deleteAccount() } }
                    Button("Cancel", role: .cancel) {}
                } message: { Text("This action cannot be undone.") }
        }
    }
}

struct AdminView: View {
    @EnvironmentObject private var model: AppModel
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                header("Admin Panel", caption: "SYSTEM OVERVIEW")
                if let overview = model.adminOverview {
                    HStack(spacing: 8) { metric("USERS", "\(overview.users)", icon: "person.2"); metric("SEARCHES", "\(overview.searches)", icon: "magnifyingglass") }
                    HStack(spacing: 8) { metric("QUEUED", "\(overview.queued)", icon: "hourglass"); metric("FAILED", "\(overview.failed)", icon: "exclamationmark.triangle") }
                }
                panel { VStack(alignment: .leading, spacing: 10) { Text("Users").font(.headline); ForEach(model.adminUsers) { user in HStack { VStack(alignment: .leading) { Text(user.email ?? user.displayName ?? user.id).font(.subheadline); Text("\(user.role) · \(user.isActive ? "active" : "disabled")").font(.caption).foregroundStyle(muted) }; Spacer(); Text(String(user.id.prefix(8))).font(.caption2.monospaced()).foregroundStyle(muted) }; Divider().overlay(.white.opacity(0.08)) } } }
            }.padding(18)
        }.background(ink).navigationTitle("Admin Panel").task { await model.loadAdmin() }.refreshable { await model.loadAdmin() }
    }
}

struct SearchCard: View {
    let record: SearchRecord
    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: iconFor(record.module)).font(.system(size: 17, weight: .semibold)).foregroundStyle(mint).frame(width: 41, height: 41).background(mint.opacity(0.1), in: RoundedRectangle(cornerRadius: 12))
            VStack(alignment: .leading, spacing: 4) {
                Text(record.moduleTitle).font(.subheadline.weight(.semibold)).foregroundStyle(.white)
                Text(record.targetLabel).font(.caption).foregroundStyle(muted)
                Text(record.createdAt).font(.caption2).foregroundStyle(muted.opacity(0.8))
            }
            Spacer(minLength: 6)
            StatusBadge(status: record.status)
        }.padding(13).background(surface, in: RoundedRectangle(cornerRadius: 15)).overlay(RoundedRectangle(cornerRadius: 15).stroke(.white.opacity(0.055)))
    }
}

struct FindingCard: View {
    let finding: Finding
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top) { Text(finding.displayTitle).font(.subheadline.weight(.semibold)); Spacer(); if let confidence = finding.confidence { Text("\(Int(confidence * 100))% confidence").font(.caption2.weight(.bold)).foregroundStyle(mint) } else if let status = finding.status { StatusBadge(status: status) } }
            if let source = finding.source { Label(source, systemImage: "link").font(.caption).foregroundStyle(muted) }
            if let url = finding.url, let parsed = URL(string: url), parsed.scheme == "https" { Link(url, destination: parsed).font(.caption).lineLimit(2) }
            if let evidence = finding.evidence, !evidence.isEmpty {
                DisclosureGroup("Evidence") { VStack(alignment: .leading, spacing: 4) { ForEach(evidence.keys.sorted(), id: \.self) { key in HStack(alignment: .top) { Text(key.replacingOccurrences(of: "_", with: " ").capitalized).foregroundStyle(muted); Spacer(minLength: 6); Text(evidence[key]?.display ?? "—").multilineTextAlignment(.trailing) } }.font(.caption2) }.padding(.top, 6) }.font(.caption).tint(muted)
            }
            if let observed = finding.observedAt { Text("Observed · \(observed)").font(.caption2).foregroundStyle(muted.opacity(0.8)) }
        }.padding(12).background(ink, in: RoundedRectangle(cornerRadius: 12))
    }
}

struct StatusBadge: View {
    let status: String
    var body: some View { Text(status.uppercased()).font(.system(size: 9, weight: .bold)).tracking(0.5).foregroundStyle(status == "failed" ? Color.red : (status == "queued" || status == "running" ? Color.orange : mint)).padding(.horizontal, 8).padding(.vertical, 5).background((status == "failed" ? Color.red : mint).opacity(0.1), in: Capsule()) }
}

private func panel<Content: View>(@ViewBuilder content: () -> Content) -> some View {
    content().padding(15).frame(maxWidth: .infinity, alignment: .leading).background(surface, in: RoundedRectangle(cornerRadius: 17)).overlay(RoundedRectangle(cornerRadius: 17).stroke(.white.opacity(0.055)))
}

private func metric(_ title: String, _ value: String, icon: String) -> some View {
    VStack(alignment: .leading, spacing: 9) { Image(systemName: icon).foregroundStyle(mint); Text(value).font(.system(size: 24, weight: .bold, design: .rounded)); Text(title).font(.system(size: 9, weight: .bold)).tracking(1).foregroundStyle(muted) }.frame(maxWidth: .infinity, minHeight: 94, alignment: .leading).padding(12).background(surface, in: RoundedRectangle(cornerRadius: 15)).overlay(RoundedRectangle(cornerRadius: 15).stroke(.white.opacity(0.05)))
}

private func header(_ title: String, caption: String) -> some View {
    VStack(alignment: .leading, spacing: 5) { Text(caption).font(.system(size: 9, weight: .bold)).tracking(2).foregroundStyle(mint); Text(title).font(.system(size: 27, weight: .bold, design: .rounded)) }.padding(.bottom, 3)
}

private func emptyCard(_ title: String, detail: String, icon: String) -> some View {
    VStack(alignment: .leading, spacing: 9) { Image(systemName: icon).font(.title2).foregroundStyle(mint); Text(title).font(.headline); Text(detail).font(.caption).foregroundStyle(muted) }.frame(maxWidth: .infinity, alignment: .leading).padding(17).background(surface, in: RoundedRectangle(cornerRadius: 15))
}

private var privacyNote: some View {
    HStack(alignment: .top, spacing: 10) { Image(systemName: "checkmark.shield.fill").foregroundStyle(mint); Text("Public sources only. Findings include provenance and confidence; review evidence before treating a result as confirmed. Sensitive targets are masked in shared history.").font(.caption).foregroundStyle(muted) }.padding(13).background(surfaceRaised.opacity(0.7), in: RoundedRectangle(cornerRadius: 12))
}

private func iconFor(_ module: String) -> String {
    switch module {
    case "username": "person.crop.circle"
    case "social": "person.2"
    case "domain": "network"
    case "website": "globe"
    case "email_exposure", "breach_notification": "envelope.badge.shield.half.filled"
    case "phone_directory": "phone"
    case "company": "building.2"
    case "web_mentions": "text.magnifyingglass"
    case "metadata": "tag"
    default: "photo"
    }
}

