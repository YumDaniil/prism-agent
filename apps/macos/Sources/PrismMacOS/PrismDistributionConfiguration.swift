import Foundation

#if PRISM_PRIVATE_BETA
enum PrismPrivateBetaProviderAuthentication: String, Equatable, Sendable {
    case keyless
    case apiKey
}

struct PrismPrivateBetaProviderCardDescriptor: Equatable, Sendable, Identifiable {
    let id: String
    let title: String
    let routeProviderID: String
    let modelID: String?
    let authentication: PrismPrivateBetaProviderAuthentication

    static let opencodeGo = PrismPrivateBetaProviderCardDescriptor(
        id: "opencode-go", title: "OpenCode Go", routeProviderID: "opencode-go", modelID: nil, authentication: .apiKey
    )
    static let opencodeZen = PrismPrivateBetaProviderCardDescriptor(
        id: "opencode-zen", title: "OpenCode Zen", routeProviderID: "opencode-zen", modelID: nil, authentication: .apiKey
    )
    static let minimax = PrismPrivateBetaProviderCardDescriptor(
        id: "minimax", title: "MiniMax", routeProviderID: "minimax", modelID: nil, authentication: .apiKey
    )
    static let deepseek = PrismPrivateBetaProviderCardDescriptor(
        id: "deepseek", title: "DeepSeek API", routeProviderID: "deepseek", modelID: nil, authentication: .apiKey
    )
    static let ollamaCloud = PrismPrivateBetaProviderCardDescriptor(
        id: "ollama-cloud", title: "Ollama Cloud", routeProviderID: "ollama-cloud", modelID: nil, authentication: .apiKey
    )
    static let openrouter = PrismPrivateBetaProviderCardDescriptor(
        id: "openrouter", title: "OpenRouter", routeProviderID: "openrouter", modelID: nil, authentication: .apiKey
    )
    static let anthropic = PrismPrivateBetaProviderCardDescriptor(
        id: "anthropic", title: "Anthropic", routeProviderID: "anthropic", modelID: nil, authentication: .apiKey
    )
    static let xai = PrismPrivateBetaProviderCardDescriptor(
        id: "xai", title: "xAI", routeProviderID: "xai", modelID: nil, authentication: .apiKey
    )
    static let nvidia = PrismPrivateBetaProviderCardDescriptor(
        id: "nvidia", title: "NVIDIA NIM", routeProviderID: "nvidia", modelID: nil, authentication: .apiKey
    )
    static let xiaomi = PrismPrivateBetaProviderCardDescriptor(
        id: "xiaomi", title: "Xiaomi MiMo", routeProviderID: "xiaomi", modelID: nil, authentication: .apiKey
    )
    static let arcee = PrismPrivateBetaProviderCardDescriptor(
        id: "arcee", title: "Arcee AI", routeProviderID: "arcee", modelID: nil, authentication: .apiKey
    )
    static let gmi = PrismPrivateBetaProviderCardDescriptor(
        id: "gmi", title: "GMI Cloud", routeProviderID: "gmi", modelID: nil, authentication: .apiKey
    )
    static let azureFoundry = PrismPrivateBetaProviderCardDescriptor(
        id: "azure-foundry", title: "Azure Foundry", routeProviderID: "azure-foundry", modelID: nil, authentication: .apiKey
    )
    static let alibabaCodingPlanCN = PrismPrivateBetaProviderCardDescriptor(
        id: "alibaba-coding-plan-cn", title: "Alibaba Cloud (Coding Plan, China)",
        routeProviderID: "alibaba-coding-plan-cn", modelID: nil, authentication: .apiKey
    )
    static let alibabaCodingPlan = PrismPrivateBetaProviderCardDescriptor(
        id: "alibaba-coding-plan", title: "Alibaba Cloud (Coding Plan)",
        routeProviderID: "alibaba-coding-plan", modelID: nil, authentication: .apiKey
    )
    static let alibabaTokenPlanCN = PrismPrivateBetaProviderCardDescriptor(
        id: "alibaba-token-plan-cn", title: "Alibaba Cloud (Token Plan, China)",
        routeProviderID: "alibaba-token-plan-cn", modelID: nil, authentication: .apiKey
    )
    static let alibabaTokenPlan = PrismPrivateBetaProviderCardDescriptor(
        id: "alibaba-token-plan", title: "Alibaba Cloud (Token Plan)",
        routeProviderID: "alibaba-token-plan", modelID: nil, authentication: .apiKey
    )
    static let alibabaDashScopeCN = PrismPrivateBetaProviderCardDescriptor(
        id: "alibaba-cn", title: "Alibaba Cloud DashScope (China)",
        routeProviderID: "alibaba-cn", modelID: nil, authentication: .apiKey
    )
    static let commandCode = PrismPrivateBetaProviderCardDescriptor(
        id: "commandcode", title: "CommandCode", routeProviderID: "commandcode", modelID: nil, authentication: .apiKey
    )
    static let commandCodeAnthropic = PrismPrivateBetaProviderCardDescriptor(
        id: "commandcode-anthropic", title: "CommandCode (Anthropic)",
        routeProviderID: "commandcode-anthropic", modelID: nil, authentication: .apiKey
    )
    static let deepInfra = PrismPrivateBetaProviderCardDescriptor(
        id: "deepinfra", title: "DeepInfra", routeProviderID: "deepinfra", modelID: nil, authentication: .apiKey
    )
    static let copilot = PrismPrivateBetaProviderCardDescriptor(
        id: "copilot", title: "GitHub Copilot", routeProviderID: "copilot", modelID: nil, authentication: .apiKey
    )
    static let all = [
        opencodeGo, opencodeZen, minimax, deepseek, ollamaCloud,
        openrouter, anthropic, xai, nvidia, xiaomi, arcee, gmi, azureFoundry,
        alibabaCodingPlanCN, alibabaCodingPlan, alibabaTokenPlanCN, alibabaTokenPlan,
        alibabaDashScopeCN, commandCode, commandCodeAnthropic, deepInfra, copilot
    ]
}
#endif

struct PrismDistributionConfiguration: Equatable, Sendable {
    let channel: String
    let enabledPrivateBetaProviderIDs: [String]

    var isPrivateBeta: Bool { channel == "private-beta" && !enabledPrivateBetaProviderIDs.isEmpty }

    init(channel: String, enabledPrivateBetaProviderIDs: [String] = []) {
        let normalizedChannel = channel.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        self.channel = normalizedChannel == "private-beta" ? normalizedChannel : "public"
        #if PRISM_PRIVATE_BETA
        let supported = Self.supportedPrivateBetaProviderIDs
        let requested = enabledPrivateBetaProviderIDs
        let activeRequested = requested
        if self.channel == "private-beta",
           Set(activeRequested).count == activeRequested.count,
           Set(activeRequested).isSubset(of: supported) {
            self.enabledPrivateBetaProviderIDs = Self.providerOrder.filter(activeRequested.contains)
        } else {
            self.enabledPrivateBetaProviderIDs = []
        }
        #else
        self.enabledPrivateBetaProviderIDs = []
        #endif
    }

    static var current: PrismDistributionConfiguration {
        #if PRISM_PRIVATE_BETA
        guard let channel = Bundle.main.object(forInfoDictionaryKey: "PrismDistributionChannel") as? String,
              channel == "private-beta" else {
            return PrismDistributionConfiguration(channel: "public")
        }
        let providers = Bundle.main.object(forInfoDictionaryKey: "PrismEnabledPrivateBetaProviders") as? [String] ?? []
        return PrismDistributionConfiguration(channel: channel, enabledPrivateBetaProviderIDs: providers)
        #else
        return PrismDistributionConfiguration(channel: "public")
        #endif
    }

    static var applicationPreferences: UserDefaults {
        applicationPreferences(
            distribution: current,
            isUIPreview: PrismGatewayRuntime.usesIsolatedPreviewStores(
                arguments: ProcessInfo.processInfo.arguments
            ),
            bundleIdentifier: Bundle.main.bundleIdentifier,
            processIdentifier: Int(ProcessInfo.processInfo.processIdentifier)
        )
    }

    static func applicationPreferences(
        distribution: PrismDistributionConfiguration,
        isUIPreview: Bool,
        bundleIdentifier: String?,
        processIdentifier: Int
    ) -> UserDefaults {
        #if PRISM_PRIVATE_BETA
        if distribution.isPrivateBeta {
            let bundleID = bundleIdentifier?.trimmingCharacters(in: .whitespacesAndNewlines)
            let identity = (bundleID?.isEmpty == false ? bundleID! : "dev.prism.agent")
            let suiteName = isUIPreview
                ? "\(identity).private-beta-preview.preferences.\(processIdentifier)"
                : "\(identity).private-beta.preferences"
            if let isolated = UserDefaults(suiteName: suiteName) {
                return isolated
            }
        }
        #endif
        return .standard
    }

    #if PRISM_PRIVATE_BETA
    static let supportedPrivateBetaProviderIDs: Set<String> = [
        "opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud",
        "openrouter", "anthropic", "xai", "nvidia", "xiaomi", "arcee", "gmi", "azure-foundry",
        "alibaba-coding-plan-cn", "alibaba-coding-plan", "alibaba-token-plan-cn", "alibaba-token-plan",
        "alibaba-cn", "commandcode", "commandcode-anthropic", "deepinfra", "copilot"
    ]
    static let providerOrder = [
        "opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud",
        "openrouter", "anthropic", "xai", "nvidia", "xiaomi", "arcee", "gmi", "azure-foundry",
        "alibaba-coding-plan-cn", "alibaba-coding-plan", "alibaba-token-plan-cn", "alibaba-token-plan",
        "alibaba-cn", "commandcode", "commandcode-anthropic", "deepinfra", "copilot"
    ]

    static let supportedProviderAPIModes: Set<String> = ["chat_completions", "codex_responses", "anthropic_messages"]

    /// Every environment variable that can carry a provider credential or endpoint.
    ///
    /// Prism Core fails closed when the child environment exposes any provider other
    /// than the selected one, so the launcher strips this entire set before it writes
    /// the selected provider back. The catalog is deliberately independent of
    /// `enabledPrivateBetaProviderIDs`: a value left over from an earlier launch or
    /// from the parent process must be removed even when that provider is not
    /// configurable in this bundle.
    static let providerAPIKeyEnvironmentNamesByProviderID: [String: String] = [
        "alpha-ai": "PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY",
        "opencode-go": "OPENCODE_GO_API_KEY",
        "opencode-zen": "OPENCODE_ZEN_API_KEY",
        "minimax": "MINIMAX_API_KEY",
        "deepseek": "DEEPSEEK_API_KEY",
        "ollama-cloud": "OLLAMA_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "xai": "XAI_API_KEY",
        "nvidia": "NVIDIA_API_KEY",
        "xiaomi": "XIAOMI_API_KEY",
        "arcee": "ARCEEAI_API_KEY",
        "gmi": "GMI_API_KEY",
        "azure-foundry": "AZURE_FOUNDRY_API_KEY",
        "alibaba-coding-plan-cn": "ALIBABA_CODING_PLAN_CN_API_KEY",
        "alibaba-coding-plan": "ALIBABA_CODING_PLAN_API_KEY",
        "alibaba-token-plan-cn": "ALIBABA_TOKEN_PLAN_CN_API_KEY",
        "alibaba-token-plan": "ALIBABA_TOKEN_PLAN_API_KEY",
        "alibaba-cn": "DASHSCOPE_API_KEY",
        "commandcode": "COMMANDCODE_API_KEY",
        "commandcode-anthropic": "COMMANDCODE_API_KEY",
        "deepinfra": "DEEPINFRA_API_KEY",
        "copilot": "COPILOT_GITHUB_TOKEN"
    ]
    static let providerBaseURLEnvironmentNamesByProviderID: [String: String] = [
        "azure-foundry": "AZURE_FOUNDRY_BASE_URL"
    ]

    static var providerCredentialEnvironmentNames: Set<String> {
        Set(providerAPIKeyEnvironmentNamesByProviderID.values)
            .union(providerBaseURLEnvironmentNamesByProviderID.values)
    }

    var visiblePrivateBetaProviderCards: [PrismPrivateBetaProviderCardDescriptor] {
        guard isPrivateBeta else { return [] }
        return PrismPrivateBetaProviderCardDescriptor.all.filter {
            enabledPrivateBetaProviderIDs.contains($0.id)
        }
    }

    var configurablePrivateBetaProviderIDs: [String] {
        enabledPrivateBetaProviderIDs.filter { apiKeyEnvironmentName(for: $0) != nil }
    }

    static func normalizedProviderBaseURL(_ value: String) -> String? {
        let raw = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var components = URLComponents(string: raw),
              let scheme = components.scheme?.lowercased(),
              let host = components.host?.lowercased(),
              !host.isEmpty,
              components.user == nil, components.password == nil,
              components.query == nil, components.fragment == nil else { return nil }
        if scheme == "http" {
            guard ["localhost", "127.0.0.1", "::1"].contains(host) else { return nil }
        } else if scheme != "https" {
            return nil
        }
        components.scheme = scheme
        components.host = host
        let trimmedPath = components.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        components.path = trimmedPath.isEmpty ? "" : "/" + trimmedPath
        return components.string
    }

    func privateBetaProviderID(forRouteProviderID routeProviderID: String) -> String? {
        guard isPrivateBeta else { return nil }
        if let descriptor = PrismPrivateBetaProviderCardDescriptor.all.first(where: {
            $0.routeProviderID == routeProviderID && enabledPrivateBetaProviderIDs.contains($0.id)
        }) {
            return descriptor.id
        }
        guard routeProviderID.hasPrefix("custom:") else { return nil }
        let providerID = String(routeProviderID.dropFirst("custom:".count))
        return enabledPrivateBetaProviderIDs.contains(providerID) ? providerID : nil
    }

    func apiKeyEnvironmentName(for providerID: String) -> String? {
        guard isPrivateBeta, enabledPrivateBetaProviderIDs.contains(providerID) else { return nil }
        return Self.providerAPIKeyEnvironmentNamesByProviderID[providerID]
    }

    func providerBaseURLEnvironmentName(for providerID: String) -> String? {
        guard isPrivateBeta, enabledPrivateBetaProviderIDs.contains(providerID) else { return nil }
        return Self.providerBaseURLEnvironmentNamesByProviderID[providerID]
    }

    func validatedProviderBaseURL(for providerID: String, value: String?) -> String? {
        guard providerBaseURLEnvironmentName(for: providerID) != nil,
              let value,
              let normalized = Self.normalizedProviderBaseURL(value),
              URLComponents(string: normalized)?.scheme?.lowercased() == "https" else { return nil }
        return normalized
    }

    func allowedModels(for providerID: String, discovered: [String]) -> [String] {
        guard isPrivateBeta, enabledPrivateBetaProviderIDs.contains(providerID) else { return [] }
        return discovered
    }
    #endif
}
