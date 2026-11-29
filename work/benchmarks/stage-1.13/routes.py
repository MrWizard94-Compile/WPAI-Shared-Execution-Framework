"""Reviewed Grok mechanisms, conditions and evidence gates."""

PROVEN = "PROVEN"
PARTIAL = "PARTIAL"
UNKNOWN = "UNKNOWN"
DISPROVEN = "DISPROVEN"

FIELDS = (
    "existing_subscription_compatibility",
    "token_acquisition_source",
    "ordinary_credentials_untouched",
    "persistent_credential_storage_untouched",
    "windows_credential_store_untouched",
    "refresh_ownership",
    "refresh_persistence_destination",
    "provider_side_session_device_effects",
    "configuration_and_tool_isolation",
    "worker_and_process_isolation",
    "pinned_release_support",
)
CONDITIONS = (
    "ordinary_credential_store_access",
    "new_oauth_authorization_or_consent",
    "refresh_or_token_exchange",
    "persistent_token_writeback",
    "shared_windows_credential_set",
    "provider_session_or_device_registration",
    "new_account_or_billing_relationship",
)
YES = "REQUIRED"
NO = "NOT_REQUIRED_BY_MECHANISM"
MAY = "CONDITIONAL"
UNK = UNKNOWN

ORDINARY = (UNKNOWN, "The pinned application's ordinary credential access and side effects are unverified.")
PERSISTENT = (UNKNOWN, "No proven exclusion of file, keyring, migration, fallback or replacement.")
WIN = (UNKNOWN, "The build's Windows credential access, identity and target selection are unverified.")
OWNER = (UNKNOWN, "The process and authority responsible for renewing this grant are unverified.")
DEST = (UNKNOWN, "The location and behavior of pinned refresh writeback are unverified.")
REMOTE = (UNKNOWN, "No applicable vendor assurance of unchanged account, device, session or ordinary clients.")
TOOLS = (UNKNOWN, "Effective policy, configuration sources, MCP OAuth and all built-in or inherited tools are unverified.")
WORKERS = (UNKNOWN, "No complete pinned child, worker, job, leader or shared MCP lifecycle evidence.")
SUPPORT = (UNKNOWN, "No version-matched contract establishes the complete route.")
OTHER = (DISPROVEN, "The route uses an authorization distinct from the existing personal xAI OAuth grant.")
NEW = (DISPROVEN, "The described sign-in requests a new authorization or token exchange.")
PARTIAL_LOGIN = (PARTIAL, "The same account can have the same plan through a new authorization flow.")
NO_RENEW = (DISPROVEN, "This mechanism does not renew the ordinary personal OAuth grant.")
SHARED_FILE = (DISPROVEN, "The route depends on opening or transferring ordinary persisted credentials.")
NO_PRODUCER = (UNKNOWN, "No supported isolated producer for the already-held grant was established.")

# Label, ledger IDs, mechanism conditions, then exactly one finding per gate.
ROUTES = {
    "fresh_grok_home": (
        "Fresh GROK_HOME with no ordinary auth reference",
        ("archived_symlink", "binary_state", "separation", "credential_storage", "memory_producer",
         "refresh", "remote_effects", "policy_tools", "workers"),
        (UNK, UNK, UNK, UNK, MAY, UNK, NO),
        ((UNKNOWN, "A new directory does not contain a grant or establish which fallback would run."),
         NO_PRODUCER, ORDINARY, PERSISTENT,
         (UNKNOWN, "A new GROK_HOME does not select a distinct Windows logon or credential set."),
         OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "ordinary_auth_file": (
        "Ordinary auth.json reuse through a scratch symbolic link",
        ("archived_symlink", "archived_controls", "archived_shutdown", "archived_treatment",
         "archived_control_search", "credential_storage", "refresh", "remote_effects", "workers"),
        (YES, NO, MAY, UNK, UNK, UNK, NO),
        ((PARTIAL, "The archived headless route used the existing subscription with a linked ordinary file."),
         (DISPROVEN, "The runner read the ordinary file and referenced the same target by a symbolic link."),
         SHARED_FILE, SHARED_FILE, WIN, OWNER, DEST, REMOTE,
         (DISPROVEN, "The archived control recorded an unapproved search-tool event under the requested scope."),
         WORKERS, (PARTIAL, "Historically exercised in headless mode. The independent route is unproven.")),
    ),
    "separate_auth_profile": (
        "Separate auth file or profile",
        ("archived_symlink", "binary_auth", "mirror_auth_store", "credential_storage", "memory_producer",
         "refresh", "remote_effects", "policy_tools", "workers"),
        (MAY, MAY, MAY, UNK, UNK, UNK, NO),
        ((UNKNOWN, "A separate file or profile does not itself carry the subscription grant."),
         (UNKNOWN, "Copying, linking or migrating ordinary auth would touch it; no supported isolated source was found."),
         ORDINARY, (DISPROVEN, "This mechanism relies on a persistent file or profile."),
         WIN, OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "windows_store_or_dpapi": (
        "Windows Credential Manager or DPAPI-backed auth",
        ("binary_credentials", "wincred", "dpapi", "credential_storage", "separation",
         "refresh", "remote_effects", "policy_tools", "workers"),
        (MAY, UNK, MAY, MAY, MAY, UNK, NO),
        ((UNKNOWN, "No version-matched evidence of a Grok Windows credential provider for this grant."),
         NO_PRODUCER, ORDINARY, PERSISTENT,
         (UNKNOWN, "Target naming, protection scope and API participation are unresolved."),
         OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "shared_tui_headless": (
        "Existing OAuth session shared across TUI and headless",
        ("archived_treatment", "archived_symlink", "auth_priority", "sessions", "credential_storage",
         "refresh", "remote_effects", "policy_tools", "workers"),
        (MAY, NO, MAY, UNK, MAY, UNK, NO),
        ((PARTIAL, "Existing subscription auth was exercised headlessly with a linked ordinary file."),
         (UNKNOWN, "No proven transfer from a running TUI or distinct headless token producer."),
         ORDINARY, PERSISTENT, WIN, OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "shared_acp_editor": (
        "Existing OAuth session shared with ACP or editor",
        ("native_lifecycle", "headless", "sessions", "auth_priority", "credential_storage",
         "refresh", "remote_effects", "policy_tools", "workers"),
        (MAY, NO, MAY, UNK, MAY, UNK, NO),
        ((PARTIAL, "Stage 0C documents cached OAuth in ACP. The target route uses headless streaming instead."),
         NO_PRODUCER, ORDINARY, PERSISTENT, WIN, OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "host_memory": (
        "Process-local or host-supplied existing OAuth grant",
        ("binary_auth", "mirror_profile_slot", "external_provider", "memory_producer", "credential_storage",
         "refresh", "remote_effects", "policy_tools", "workers"),
        (UNK, UNK, UNK, UNK, UNK, UNK, NO),
        ((UNKNOWN, "No supported pinned memory-only existing-grant handoff was found."),
         NO_PRODUCER, ORDINARY,
         (UNKNOWN, "Literal ephemeral and unmatched process-local caches do not prove a memory-only backend."),
         WIN, OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "browser_oauth": (
        "Interactive browser OIDC",
        ("login_device", "auth_priority", "enterprise_login", "refresh", "remote_effects", "policy_tools", "workers"),
        (UNK, YES, YES, MAY, UNK, UNK, NO),
        (PARTIAL_LOGIN, NEW, ORDINARY, PERSISTENT, WIN, OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "device_code": (
        "Device-code OAuth",
        ("login_device", "auth_priority", "binary_auth", "refresh", "remote_effects", "policy_tools", "workers"),
        (UNK, YES, YES, MAY, UNK, UNK, NO),
        (PARTIAL_LOGIN, NEW, ORDINARY, PERSISTENT, WIN, OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "api_key": (
        "Model-specific or environment xAI API-key authentication",
        ("auth_priority", "binary_auth", "enterprise_login", "credential_storage", "remote_effects",
         "policy_tools", "workers"),
        (NO, NO, NO, MAY, NO, NO, MAY),
        (OTHER, (DISPROVEN, "A configured or environment API key independently authorizes API use."),
         ORDINARY, PERSISTENT, WIN, NO_RENEW, NO_RENEW, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "external_provider": (
        "Configured external auth command",
        ("external_provider", "mirror_external", "mirror_profile_slot", "memory_producer", "refresh",
         "remote_effects", "policy_tools", "workers"),
        (UNK, MAY, MAY, UNK, MAY, UNK, MAY),
        ((UNKNOWN, "No verified source of the ordinary xAI subscription grant for an external command."),
         NO_PRODUCER, ORDINARY, PERSISTENT, WIN,
         (PARTIAL, "The current guide describes a helper for sign-in or refresh. Pinned delegation is unverified."),
         DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "mcp_oauth": (
        "MCP server OAuth",
        ("mcp_oauth", "binary_state", "credential_storage", "refresh", "remote_effects", "policy_tools", "workers"),
        (NO, MAY, MAY, MAY, UNK, UNK, MAY),
        (OTHER, (DISPROVEN, "MCP OAuth authorizes a tool service and does not supply the ordinary Grok grant."),
         ORDINARY, PERSISTENT, WIN, NO_RENEW, NO_RENEW, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "distinct_windows_logon": (
        "Genuinely distinct Windows logon principal",
        ("wincred", "dpapi", "windows_process", "separation", "memory_producer", "credential_storage",
         "refresh", "remote_effects", "policy_tools", "workers"),
        (UNK, MAY, MAY, UNK, NO, UNK, NO),
        ((UNKNOWN, "An independent Windows account has no established source for the existing xAI grant."),
         NO_PRODUCER, ORDINARY, PERSISTENT,
         (PARTIAL, "A distinct current logon can select a distinct Win32 credential set. Provider-wide isolation is unverified."),
         OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "linked_subscription": (
        "Official subscription account linking or unification",
        ("subscription_links", "login_device", "auth_priority", "memory_producer", "refresh",
         "remote_effects", "policy_tools", "workers"),
        (UNK, MAY, MAY, UNK, UNK, UNK, MAY),
        ((PARTIAL, "Linked accounts may share entitlements under the current subscription program."),
         (DISPROVEN, "Account linking does not provide an isolated handoff of the ordinary Windows CLI grant."),
         ORDINARY, PERSISTENT, WIN, OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
    "enterprise_or_workload": (
        "Enterprise OIDC, managed workload or cloud auth",
        ("enterprise_login", "auth_priority", "external_provider", "config_precedence",
         "credential_storage", "refresh", "remote_effects", "policy_tools", "workers"),
        (UNK, MAY, MAY, UNK, UNK, UNK, MAY),
        (OTHER, (DISPROVEN, "Enterprise identity, broker or workload credential cannot stand in for the existing personal grant."),
         ORDINARY, PERSISTENT, WIN, OWNER, DEST, REMOTE, TOOLS, WORKERS, SUPPORT),
    ),
}
