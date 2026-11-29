"""Reviewed route findings. A positive finding is relative to the isolation objective."""

FIELDS = (
    "existing_subscription_compatibility",
    "token_acquisition_source",
    "ordinary_credentials_untouched",
    "persistent_credential_storage_untouched",
    "refresh_ownership",
    "refresh_persistence_destination",
    "provider_side_session_device_effects",
    "configuration_and_tool_isolation",
)

PROVEN = "PROVEN"
PARTIAL = "PARTIAL"
UNKNOWN = "UNKNOWN"
DISPROVEN = "DISPROVEN"
PINNED_EXTERNAL_AUTH_DESIGNATION = "[UNSTABLE] FOR OPENAI INTERNAL USE ONLY - DO NOT USE."
HOST_OWNED_APP_SERVER = "host_owned_app_server"

NO_SESSION = (DISPROVEN, "This mechanism cannot acquire and use the existing grant.")
LOCAL_MEMORY = (PROVEN, "Receiver credential state is confined to process memory for this path.")
POLICY = (UNKNOWN, "Effective managed policy, startup behavior and secondary stores are not attested.")
REMOTE = (UNKNOWN, "No applicable release-specific vendor guarantee of unchanged session or device state.")
NO_REFRESH = (DISPROVEN, "This path does not provide isolated refresh of the existing subscription.")
UNKNOWN_REFRESH = (UNKNOWN, "A supported independent refresh owner has not been established.")
UNKNOWN_WRITE = (UNKNOWN, "The external owner's storage and refresh writeback are not established.")
SHARED = (DISPROVEN, "Reuse depends on access to the ordinary persisted credential record.")
PERSISTENT = (DISPROVEN, "The selected credential backend is persistent.")
MANAGED = (PARTIAL, "The Codex AuthManager owns managed refresh. Separation from the existing session is unproven.")

# Each row contains its mechanism, source IDs, and exactly one finding per field above.
ROUTES = {
    "fresh_ephemeral": (
        "Fresh effective ephemeral credential store",
        ("memory_store", "resolve", "refresh_write", "managed_policy", "effective_policy", "vendor_effects"),
        (NO_SESSION,
         (DISPROVEN, "Initial process-local map is empty. No supported existing-session loader seeds it."),
         LOCAL_MEMORY, LOCAL_MEMORY, NO_REFRESH,
         (PROVEN, "If already seeded with valid managed auth, refresh writes to the selected in-memory store."),
         REMOTE, POLICY),
    ),
    HOST_OWNED_APP_SERVER: (
        "Standalone app-server with externally supplied ChatGPT tokens",
        ("app_protocol", "app_startup", "app_construct", "app_login", "app_transport",
         "app_refresh", "app_write", "app_resolution",
         "host_source", "host_refresh", "effective_policy", "vendor_effects", "app_current"),
        ((PARTIAL, "The pinned internal-only receiver can accept ChatGPT token auth from a host "
          "that already owns a compatible grant."),
         (UNKNOWN, "No supported producer of ephemeral tokens from the existing first-party session is established."),
         (UNKNOWN, "The host's acquisition and the receiver's pre-login lookup are not proven storage-free."),
         (PARTIAL, "The bridge writes only to memory. Receiver startup and host IO remain unproven."),
         (PARTIAL, "The receiver delegates refresh by RPC. The authorized owner of the existing grant is unknown."),
         UNKNOWN_WRITE, REMOTE, POLICY),
    ),
    "embedded_exec": (
        "Noninteractive exec and its embedded app-server",
        ("exec_start", "exec_args", "exec_in_process", "exec_callbacks", "thread_ephemeral",
         "resolve", "host_source", "effective_policy", "vendor_effects"),
        ((PARTIAL, "Ordinary managed ChatGPT auth is available. This path has no host handoff."),
         (DISPROVEN, "Exec starts the embedded server and has no external-token input in that execution path."),
         (UNKNOWN, "Typical auth resolution can consult the selected store. Effective policy is unknown."),
         (UNKNOWN, "Thread ephemerality does not select credential storage."),
         (DISPROVEN, "Exec explicitly rejects app-server external refresh requests."),
         UNKNOWN_WRITE, REMOTE, POLICY),
    ),
    "existing_first_party_session": (
        "Supported direct handoff from a running first-party application",
        ("first_party", "host_source", "host_refresh", "app_account", "legacy_rpc", "auth_current",
         "effective_policy", "vendor_effects"),
        ((PARTIAL, "The source application may already have a subscription grant."),
         (UNKNOWN, "No supported cross-process handoff from an ordinary signed-in instance is established."),
         (UNKNOWN, "No supported producer whose storage behavior can be audited was identified."),
         (UNKNOWN, "No supported receiver and holder lifecycle was established for this proposal."),
         UNKNOWN_REFRESH, UNKNOWN_WRITE, REMOTE, POLICY),
    ),
    "deprecated_status_token": (
        "Deprecated app-server bearer-token status response",
        ("legacy_rpc", "legacy_export", "legacy_memory", "legacy_cache", "legacy_tui", "refresh_auto",
         "refresh_owner", "refresh_write", "app_login", "host_refresh", "effective_policy", "vendor_effects"),
        ((PARTIAL, "Eligible managed ChatGPT auth can supply a cached bearer at a reachable app-server."),
         (PARTIAL, "Optional bearer response is proven. Ordinary instance reachability and safe lifetime are unproven."),
         (PARTIAL, "Bearer getter reads in-memory state, but the status handler can reload or refresh managed auth."),
         (PARTIAL, "Managed refresh can write to the existing server's selected credential backend."),
         (PARTIAL, "Managed refresh remains with the source AuthManager. The response carries no refresh grant."),
         (UNKNOWN, "Persistence follows the source server's backend, whose effective policy is unknown."),
         REMOTE, POLICY),
    ),
    "ordinary_file_reuse": (
        "Ordinary file reuse by selecting, linking or copying",
        ("file_store", "file_io", "resolve", "refresh_write", "prior_trial", "effective_policy", "vendor_effects"),
        ((PARTIAL, "Persisted managed auth can carry the grant, if valid."),
         (DISPROVEN, "Reading, linking or copying the ordinary record is outside the boundary."),
         SHARED, PERSISTENT, MANAGED,
         (DISPROVEN, "Ordinary or alternate file chosen by the backend. A link can still target ordinary storage."),
         REMOTE, POLICY),
    ),
    "native_windows_keyring": (
        "Direct native Windows credential entry",
        ("direct_keyring", "windows_backend", "refresh_write", "encrypted_gate",
         "effective_policy", "vendor_effects"),
        ((PARTIAL, "A saved current managed grant can retain plan authentication."),
         (DISPROVEN, "Acquisition opens a persisted entry for the selected home in the Windows user credential store."),
         SHARED, PERSISTENT, MANAGED,
         (DISPROVEN, "Writes go to the selected native credential entry. File cleanup is also possible."),
         REMOTE, POLICY),
    ),
    "encrypted_windows_keyring": (
        "Encrypted local Codex auth with a Windows keyring master key",
        ("encrypted_store", "encrypted_master", "encrypted_gate", "windows_feature",
         "refresh_write", "effective_policy", "vendor_effects"),
        ((PARTIAL, "A saved current managed grant can retain plan authentication."),
         (DISPROVEN, "Reuse requires the existing encrypted record and its keyring-backed key."),
         SHARED, PERSISTENT, MANAGED,
         (DISPROVEN, "Writes go to the selected encrypted file and may update or clean up persistent entries."),
         REMOTE, POLICY),
    ),
    "auto_backend": (
        "Automatic keyring-to-file selection",
        ("auto_fallback", "direct_keyring", "encrypted_store", "file_io", "refresh_write",
         "effective_policy", "vendor_effects"),
        ((PARTIAL, "Either backend can hold an existing managed grant."),
         (DISPROVEN, "The only candidates are a persisted keyring-backed record and the auth file."),
         SHARED, PERSISTENT, MANAGED,
         (DISPROVEN, "May write to the keyring-backed store or fall back to the selected file."),
         REMOTE, POLICY),
    ),
    "new_browser_or_device_grant": (
        "Managed browser or device authorization",
        ("browser_grant", "device_grant", "plan_current", "refresh_write", "memory_store",
         "effective_policy", "vendor_effects"),
        ((PARTIAL, "The same ChatGPT account plan can authorize a new grant."),
         (DISPROVEN, "A new authorization-code exchange is required, even if the browser is already signed in."),
         (UNKNOWN, "Browser or device sign-in may rely on existing session state outside Codex."),
         (PARTIAL, "The newly issued grant is written via the selected credential backend."),
         (DISPROVEN, "The CLI owns a new managed grant that is outside this authorization."),
         (PARTIAL, "Selected backend can be memory only if effectively ephemeral."),
         REMOTE, POLICY),
    ),
    "alternate_environment_credentials": (
        "API keys, personal access tokens or agent identity from the environment",
        ("alternate_env", "alternate_kind", "resolve", "refresh_owner", "auth_current",
         "effective_policy", "vendor_effects"),
        (NO_SESSION,
         (DISPROVEN, "Environment inputs supply a different credential or authorization scope."),
         (UNKNOWN, "A launcher could source an environment credential from anywhere."),
         (PARTIAL, "The environment path itself does not prove all startup storage stays untouched."),
         NO_REFRESH, NO_REFRESH, REMOTE, POLICY),
    ),
    "other_provider_or_workload_auth": (
        "Workload identity, provider command, gateway or other provider credentials",
        ("workload_exec", "other_providers", "exec_start", "effective_policy", "vendor_effects"),
        (NO_SESSION,
         (DISPROVEN, "Separate identity, helper or provider authentication is outside the subscription handoff."),
         (UNKNOWN, "Policy and configured helpers can introduce independent storage."),
         (UNKNOWN, "The selected helper or provider defines its own state."),
         NO_REFRESH, UNKNOWN_WRITE, REMOTE, POLICY),
    ),
    "managed_mcp_grant": (
        "Managed ChatGPT OAuth grant lease and enterprise MCP exchange",
        ("account_grant", "mcp_exchange", "mcp_storage", "refresh_owner", "effective_policy", "vendor_effects"),
        (NO_SESSION,
         (DISPROVEN, "The exchange consumes an existing managed grant from the active backend for MCP access."),
         (DISPROVEN, "This does not avoid managed grant storage when used with the ordinary account."),
         (PARTIAL, "Managed auth and MCP OAuth have separate store selection."),
         MANAGED, UNKNOWN_WRITE, REMOTE, POLICY),
    ),
    "sign_in_with_chatgpt_preview": (
        "Current Sign in with ChatGPT plan usage preview for registered applications",
        ("siwc_current", "siwc_app", "siwc_limits", "host_source", "host_refresh",
         "effective_policy", "vendor_effects"),
        ((PARTIAL, "The preview can share plan usage through a separately authorized integration."),
         (DISPROVEN, "The guide uses a new app grant, not a handoff from already-held first-party auth."),
         (UNKNOWN, "No statement guarantees independence from existing session state during consent."),
         (DISPROVEN, "The documented host example has its own persistent credential store."),
         (PARTIAL, "The new app owns refresh for its grant. The guide is rolling."),
         (DISPROVEN, "The documented example writes app-owned session state."),
         REMOTE, POLICY),
    ),
    "managed_workspace_switch": (
        "Workspace token exchange within managed ChatGPT auth",
        ("workspace_switch", "refresh_owner", "file_io", "effective_policy", "vendor_effects"),
        ((PARTIAL, "This operates on an existing managed grant already held by the manager."),
         (DISPROVEN, "The exchange requires the current managed auth snapshot. It cannot seed an empty process."),
         (DISPROVEN, "Using ordinary managed auth can read and change the ordinary selected record."),
         (PARTIAL, "The workspace state is saved through the active credential backend."),
         MANAGED, UNKNOWN_WRITE, REMOTE, POLICY),
    ),
}
