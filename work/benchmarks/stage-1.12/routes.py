"""Reviewed routes and their proof gates.

Route conditions describe the mechanism, with current guidance qualified in the
supporting evidence. Satisfying the isolation objective is a separate finding.
"""

PROVEN = "PROVEN"
PARTIAL = "PARTIAL"
UNKNOWN = "UNKNOWN"
DISPROVEN = "DISPROVEN"

FIELDS = (
    "existing_subscription_compatibility",
    "token_acquisition_source",
    "windows_credential_store_untouched",
    "persistent_credential_storage_untouched",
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
    "shared_windows_user_credential_set",
    "provider_session_or_device_registration",
    "new_account_or_billing_relationship",
)
YES = "REQUIRED"
NO = "NOT_REQUIRED_BY_MECHANISM"
MAY = "CONDITIONAL"
UNK = "UNKNOWN"

STORE = (UNKNOWN, "The pinned route's effective credential reads, writes and deletion paths are unverified.")
PERSIST = (UNKNOWN, "Pinned ordinary or alternate credential persistence, migration and fallback are unresolved.")
OWNER = (UNKNOWN, "The authorized owner and process responsible for renewal of this grant are unverified.")
DEST = (UNKNOWN, "No version-matched proof of where replacement credentials persist.")
SERVER = (UNKNOWN, "No applicable promise of unchanged provider-side account, device, session or ordinary-client state.")
TOOLS = (UNKNOWN, "Full policy, trust, settings, MCP and effective tool boundaries are unverified.")
WORKERS = (UNKNOWN, "Worker, leader and MCP ownership, security contexts and shutdown are unverified.")
SUPPORT = (UNKNOWN, "No version-matched contract demonstrates this complete route in the pinned build.")
OTHER = (DISPROVEN, "The route uses an authorization distinct from the ordinary personal subscription grant.")
NEW = (DISPROVEN, "Obtains a new authorization through the described sign-in method.")
CACHED = (PARTIAL, "The current guide documents reuse. The pinned credential acquisition path is unverified.")
HISTORIC = (PARTIAL, "Historically exercised in this release. Safe pinned isolation and the auth contract remain unverified.")

# Each record has a label, source claim IDs, route conditions, and ten findings.
ROUTES = {
    "fresh_data_directory": (
        "Fresh CLI process with new application-data directory",
        ("binary_cli", "historic_selectors", "win_process", "directory_boundary", "namespace",
         "token_producer", "refresh", "state_and_updates", "effective_tools", "workers", "vendor_effects"),
        (UNK, UNK, UNK, UNK, MAY, UNK, NO),
        ((UNKNOWN, "No proof the existing subscription can be loaded independently from the directory."),
         (UNKNOWN, "The selector is not a credential producer."),
         (UNKNOWN, "A changed directory does not select an independent Windows credential set."),
         PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, HISTORIC),
    ),
    "windows_keyring_reuse": (
        "Existing Windows Credential Manager profile",
        ("silent_keyring", "binary_wincred", "wincred_read", "wincred_record", "namespace",
         "refresh", "effective_tools", "workers", "vendor_effects"),
        (YES, NO, MAY, UNK, YES, UNK, NO),
        (CACHED, (PARTIAL, "The route reads the ordinary saved profile if available. Target and lookup are unknown for 1.5.18."),
         (DISPROVEN, "Reusing this profile requires reading its existing Windows credential entry."),
         (DISPROVEN, "The route depends on a persisted credential profile."),
         OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "app_ide_shared": (
        "Existing App or IDE sign-in shared with a separate CLI",
        ("unified_auth", "silent_keyring", "namespace", "token_producer", "refresh",
         "effective_tools", "workers", "vendor_effects"),
        (UNK, NO, MAY, UNK, MAY, UNK, NO),
        (CACHED, (UNKNOWN, "Current sharing behavior does not identify an isolated token producer for this version."),
         STORE, PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "cli_browser_oauth": (
        "Interactive personal CLI OAuth",
        ("personal_login", "unified_auth", "silent_keyring", "logout", "refresh",
         "google_oauth", "vendor_effects", "effective_tools", "workers"),
        (UNK, YES, YES, MAY, MAY, UNK, NO),
        ((PARTIAL, "The same Google account can have the same plan. The described explicit login is a fresh authorization flow."),
         NEW, STORE, PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "acp_cached_cli": (
        "Archived stdio ACP with existing cached CLI credentials",
        ("historic_spawn", "historic_session", "historic_shutdown", "binary_cli", "acp_cache",
         "acp_workers", "namespace", "token_producer", "refresh", "effective_tools", "workers", "vendor_effects"),
        (UNK, NO, MAY, UNK, MAY, UNK, NO),
        ((PARTIAL, "Archived ACP recorded existing Google sign-in. Current docs describe cached CLI reuse."),
         (UNKNOWN, "Archive does not identify the credential producer, named entry or profile resolution."),
         STORE, PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, HISTORIC),
    ),
    "acp_new_login": (
        "Explicit ACP sign-in",
        ("acp_cache", "acp_workers", "personal_login", "refresh", "effective_tools", "workers", "vendor_effects"),
        (UNK, YES, YES, MAY, MAY, UNK, NO),
        ((PARTIAL, "Personal sign-in may select the same plan through a fresh authorization."),
         NEW, STORE, PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "remote_ssh_authorization": (
        "Remote SSH or terminal-code OAuth",
        ("personal_login", "acp_workers", "google_oauth", "refresh", "effective_tools", "workers", "vendor_effects"),
        (UNK, YES, YES, MAY, MAY, UNK, NO),
        ((PARTIAL, "The same plan is possible through new authorization on a separate host or terminal."),
         NEW, STORE, PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "gemini_api_key": (
        "Gemini API-key mode",
        ("api_key", "binary_auth_inputs", "different_billing", "effective_tools", "workers", "vendor_effects"),
        (NO, NO, NO, NO, NO, NO, MAY),
        (OTHER, (DISPROVEN, "A Gemini API key authorizes the API rather than sourcing the existing personal session."),
         STORE, PERSIST,
         (DISPROVEN, "The API-key mechanism does not renew the ordinary Google OAuth grant."),
         (DISPROVEN, "The mechanism has no ordinary personal subscription refresh destination."),
         SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "cloud_adc": (
        "Google Cloud Application Default Credentials",
        ("adc", "adc_precedence", "binary_auth_inputs", "different_billing",
         "refresh", "effective_tools", "workers", "vendor_effects"),
        (NO, MAY, MAY, MAY, UNK, UNK, MAY),
        (OTHER, (DISPROVEN, "A configured credential file, Cloud user grant or attached service identity is a Cloud credential."),
         STORE, PERSIST,
         (PARTIAL, "Renewal depends on the Cloud credential provider selected, outside the subscription objective."),
         DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "enterprise_cloud": (
        "Gemini Enterprise or Google Cloud business sign-in",
        ("enterprise", "adc", "different_billing", "refresh", "effective_tools", "workers", "vendor_effects"),
        (UNK, MAY, MAY, MAY, MAY, UNK, MAY),
        (OTHER, (DISPROVEN, "Enterprise OAuth, SSO or Cloud identity supplies project authorization and enterprise entitlement."),
         STORE, PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "host_supplied_memory": (
        "Host-provided or process-local existing personal grant",
        ("unified_auth", "token_producer", "adc", "official_tag_tree", "refresh",
         "namespace", "vendor_effects", "effective_tools", "workers"),
        (UNK, UNK, UNK, UNK, UNK, UNK, NO),
        ((UNKNOWN, "No supported existing personal subscription handoff to this release was found."),
         (UNKNOWN, "No proven authorized token producer that stays outside ordinary persistent storage."),
         STORE, PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "distinct_windows_principal": (
        "Personal subscription inside a genuinely distinct Windows logon",
        ("win_process", "wincred_read", "wincred_record", "directory_boundary", "personal_login",
         "token_producer", "refresh", "effective_tools", "workers", "vendor_effects"),
        (UNK, MAY, MAY, UNK, NO, UNK, NO),
        ((UNKNOWN, "Distinct OS state does not transfer a Google subscription grant."),
         (UNKNOWN, "An independent account would still need a supported token source or new authorization."),
         (PARTIAL, "Windows selects the current logon credential set. End-to-end isolation of this provider is unproven."),
         PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "sdk_local": (
        "Current SDK local-model alternative",
        ("adc", "different_billing", "effective_tools", "workers", "vendor_effects"),
        (NO, NO, NO, NO, NO, NO, NO),
        (OTHER, (DISPROVEN, "A local model has no existing Google subscription grant to reuse."),
         STORE, PERSIST,
         (DISPROVEN, "This is local execution outside the personal subscription renewal path."),
         (DISPROVEN, "No personal-subscription writeback exists in this mechanism."),
         SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "remote_control": (
        "Browser Remote Control of an existing local instance",
        ("remote_surfaces", "unified_auth", "token_producer", "workers", "effective_tools", "vendor_effects"),
        (UNK, UNK, UNK, UNK, MAY, UNK, NO),
        ((PARTIAL, "An already signed-in instance may use its ordinary entitlement."),
         (DISPROVEN, "Remote Control attaches to the existing instance. It supplies no grant to a new local process."),
         STORE, PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
    "remote_agent": (
        "Google-managed Remote Agent",
        ("remote_surfaces", "unified_auth", "token_producer", "effective_tools", "workers", "vendor_effects"),
        (UNK, UNK, UNK, UNK, NO, UNK, MAY),
        ((PARTIAL, "Current personal plan and product eligibility can affect access."),
         (DISPROVEN, "A separately hosted execution surface does not supply the ordinary grant to a new local CLI."),
         STORE, PERSIST, OWNER, DEST, SERVER, TOOLS, WORKERS, SUPPORT),
    ),
}
