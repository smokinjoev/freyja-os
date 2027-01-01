import os
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_state_dir() -> Path:
    """Return a user-scoped external state directory outside the repository."""
    home = Path.home()
    xdg_state = os.environ.get("XDG_STATE_HOME")
    if xdg_state:
        base = Path(xdg_state)
    else:
        base = home / ".local" / "state"
    return base / "freyja"


def _repo_root() -> Path:
    """Return the repository root for repo-scoped default files."""
    return Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    freyja_env: str = "development"
    freyja_host: str = "127.0.0.1"
    freyja_port: int = 8000
    freyja_connector_token: str = ""
    freyja3_canonical_enabled: bool = Field(default=False, alias="FREYJA3_CANONICAL_ENABLED")
    freyja3_canonical_channels: str = Field(default="", alias="FREYJA3_CANONICAL_CHANNELS")
    freyja3_inference_enabled: bool = Field(default=False, alias="FREYJA3_INFERENCE_ENABLED")
    freyja5_openai_live_inference_enabled: bool = Field(default=False, alias="FREYJA5_OPENAI_LIVE_INFERENCE_ENABLED")
    freyja3_event_database_path: str = Field(default="data/freyja3_events.db", alias="FREYJA3_EVENT_DATABASE_PATH")
    freyja3_memory_database_path: str = Field(default="data/freyja3_memory.db", alias="FREYJA3_MEMORY_DATABASE_PATH")
    freyja3_scheduler_database_path: str = Field(default="data/freyja3_scheduler.db", alias="FREYJA3_SCHEDULER_DATABASE_PATH")
    freyja3_machine_database_path: str = Field(default="data/freyja3_machines.db", alias="FREYJA3_MACHINE_DATABASE_PATH")
    freyja3_worker_database_path: str = Field(default="data/freyja3_workers.db", alias="FREYJA3_WORKER_DATABASE_PATH")
    freyja3_audit_database_path: str = Field(default="data/freyja3_audit.db", alias="FREYJA3_AUDIT_DATABASE_PATH")
    freyja3_inference_endpoints_json: str = Field(default="", alias="FREYJA3_INFERENCE_ENDPOINTS")
    litellm_base_url: str = Field(default="http://litellm:4000", alias="LITELLM_BASE_URL")
    litellm_master_key: str = Field(default="sk-freyja-litellm-local", alias="LITELLM_MASTER_KEY")
    nexus_base_url: str = Field(default="", alias="NEXUS_BASE_URL")
    nexus_api_key: str = Field(default="", alias="NEXUS_API_KEY")
    nexus_api_key_file: str = Field(default="", alias="NEXUS_API_KEY_FILE")

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_reasoning_base_url: str = ""
    ollama_model: str = "qwen2.5:7b"
    ollama_chat_model: str = "qwen2.5:7b"
    ollama_classification_model: str = "qwen2.5:1.5b"
    ollama_reasoning_model: str = "gpt-oss:20b"
    ollama_coding_model: str = "qwen2.5-coder:14b-q3"
    ollama_min_output_tokens: int = 160
    ollama_default_output_tokens: int = 512
    ollama_retry_output_tokens: int = 1024
    ollama_min_chat_parameters_b: int = 3

    # Rev 2: Iris is the always-hot routing/reflex node. These settings are
    # intentionally separate from the legacy Ollama provider so Iris can be
    # introduced in shadow mode without changing production routing behavior.
    iris_router_enabled: bool = False
    iris_router_advisory_enabled: bool = False
    iris_router_shadow_enabled: bool = False
    iris_ollama_base_url: str = "http://100.115.228.56:11434"
    iris_router_model: str = "qwen2.5:7b"
    voice_chat_base_url: str = Field(default="http://100.115.228.56:11434", alias="VOICE_CHAT_BASE_URL")
    voice_chat_model: str = Field(default="qwen2.5:7b", alias="VOICE_CHAT_MODEL")
    voice_chat_output_tokens: int = Field(default=96, alias="VOICE_CHAT_OUTPUT_TOKENS")
    iris_router_timeout_seconds: float = 4.0
    iris_router_confidence_threshold: float = 0.80
    iris_router_keep_alive: str = "-1"
    iris_router_max_prompt_chars: int = 12000
    iris_router_warm_enabled: bool = True
    iris_router_warm_interval_seconds: int = 600
    iris_router_min_available_memory_mb: int = 8192

    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "openai/gpt-4o-mini"
    ollama_vision_model: str = "moondream"

    cloud_enabled: bool = True
    openrouter_monthly_soft_limit: float = 20.0
    openrouter_monthly_hard_limit: float = 30.0
    openrouter_per_request_limit: float = 1.0
    local_max_prompt_chars: int = 8000
    openrouter_allowlist: str = Field(default="", alias="OPENROUTER_ALLOWLIST")
    inference_provider_profiles_json: str = Field(default="", alias="FREYJA_INFERENCE_PROVIDER_PROFILES")

    # Current Freyja/Vulcan architecture: application code should depend on
    # logical model profiles, not physical model names. The legacy Ollama names
    # below remain as compatibility defaults for existing deployments.
    vulcan_base_url: str = Field(default="", alias="VULCAN_BASE_URL")
    model_fast: str = Field(default="", alias="MODEL_FAST")
    model_reason: str = Field(default="", alias="MODEL_REASON")
    model_code: str = Field(default="", alias="MODEL_CODE")
    model_vision: str = Field(default="", alias="MODEL_VISION")

    memory_enabled: bool = True
    memory_database_path: str = str(_repo_root() / "data" / "freyja.db")
    memory_max_messages_per_conversation: int = 1000
    memory_retention_days: int = 90
    memory_shared_enabled: bool = True
    memory_shared_max_items_per_principal: int = 200
    memory_shared_max_global_items: int = 10000
    memory_shared_max_item_chars: int = 2000
    memory_recall_max_items: int = 12
    memory_recall_max_item_chars: int = 500
    memory_recall_max_total_chars: int = 3000
    memory_recall_include_in_cloud: bool = False

    identity_provider: str = "seeded"
    road_mode_enabled: bool = False
    road_mode_token_path: str = str(_default_state_dir() / "road-mode.token")
    road_mode_tailscale_only: bool = True
    road_mode_database_path: str = str(_default_state_dir() / "road-mode.sqlite3")
    road_mode_max_queued_jobs: int = 100
    road_mode_batch_enabled: bool = False
    road_mode_allowed_origins: str = ""

    identity_database_path: str = str(_default_state_dir() / "identity.sqlite3")
    identity_seed_fallback: bool = True

    tools_enabled: bool = True
    tools_default_timeout_seconds: int = 30
    tools_audit_log_enabled: bool = True
    codex_bin: str = Field(default="codex", alias="CODEX_BIN")
    codex_home: str = Field(default="", alias="CODEX_HOME")
    opencode_base_url: str = Field(default="http://100.115.228.56:4097", alias="OPENCODE_BASE_URL")
    opencode_auth_enabled: bool = Field(default=True, alias="OPENCODE_AUTH_ENABLED")
    opencode_username: str = Field(default="joe", alias="OPENCODE_USERNAME")
    opencode_password_file: str = Field(
        default=str(_default_state_dir() / "opencode" / "server-password"),
        alias="OPENCODE_PASSWORD_FILE",
    )
    opencode_session_registry_path: str = Field(
        default=str(_default_state_dir() / "opencode" / "controller-sessions.json"),
        alias="OPENCODE_SESSION_REGISTRY_PATH",
    )
    cloyd_core_mcp_url: str = Field(default="http://100.115.228.56:8766/mcp/cloyd-gibbler", alias="CLOYD_CORE_MCP_URL")
    cloyd_core_mcp_token_file: str = Field(default=str(_default_state_dir() / "core-mcp" / "cloyd-token"), alias="CLOYD_CORE_MCP_TOKEN_FILE")
    cloyd_smith_loop_database_path: str = Field(
        default=str(_default_state_dir() / "cloyd-smith-loop.db"),
        alias="CLOYD_SMITH_LOOP_DATABASE_PATH",
    )
    repository_root: str = str(_repo_root())

    calendar_default_provider: str = "memory"
    apple_calendar_enabled: bool = False
    apple_calendar_backend: str = "swift"
    apple_calendar_default_calendar_name: str = "iCloud::Family"
    apple_calendar_calendar_aliases: str = "joe=iCloud::Family,beth=iCloud::Family,family=iCloud::Family"
    apple_calendar_timeout_seconds: float = 10.0

    macagent_enabled: bool = False
    macagent_base_url: str = "http://iris:8765"
    macagent_token: str = ""
    macagent_timeout_seconds: float = 5.0

    agent_smith_enabled: bool = False
    agent_smith_dry_run_enabled: bool = False
    agent_smith_read_only_enabled: bool = False
    agent_smith_write_pilot_enabled: bool = False
    agent_smith_policy_path: str = "config/agent-smith-policy.yaml"
    agent_smith_max_retries: int = 3
    agent_smith_dry_run_max_retries: int = 2
    agent_smith_max_steps: int = 20
    agent_smith_audit_enabled: bool = True
    agent_smith_audit_log_path: str = str(_repo_root() / "logs" / "agent-smith-audit.jsonl")
    agent_smith_approval_ttl_seconds: int = 900
    agent_smith_approval_db_path: str = str(_default_state_dir() / "smith-approvals.sqlite3")
    agent_smith_approval_loopback_only: bool = True

    chat_max_tool_iterations: int = 3
    chat_max_tool_output_chars: int = 4000

    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_allowed_user_ids: str = ""
    telegram_direct_messages_only: bool = True
    telegram_smith_read_only_enabled: bool = False
    telegram_max_message_chars: int = 4000
    telegram_request_timeout_seconds: float = 30.0
    telegram_poll_interval_seconds: float = 5.0
    telegram_state_dir: str = str(_default_state_dir() / "telegram")

    weather_tool_enabled: bool = False
    home_assistant_base_url: str = ""
    home_assistant_access_token: str = Field(
        default="",
        validation_alias=AliasChoices("HOME_ASSISTANT_ACCESS_TOKEN", "HOME_ASSISTANT_TOKEN"),
    )
    home_assistant_location_name: str = "Atlanta"
    home_assistant_allowed_control_domains: str = "light"
    # When the Director does not hold HA credentials, it may use the Core's
    # read-only endpoint.  Core remains the single live HA authority.
    home_assistant_core_base_url: str = ""
    home_assistant_state_fixture: str = '{"light.downstairs":"on"}'
    home_assistant_focus_config_path: str = "config/home-assistant-focuses.yaml"
    home_assistant_inventory_snapshot_path: str = str(_default_state_dir() / "home-assistant-inventory.json")
    home_assistant_inventory_poll_enabled: bool = True
    home_assistant_inventory_poll_interval_seconds: int = 600

    ollama_keep_alive: str = "30m"
    ollama_warmup_enabled: bool = False
    ollama_warmup_models: str = Field(default="", alias="OLLAMA_WARMUP_MODELS")
    ollama_warmup_interval_seconds: float = 1200.0
    inference_gateway_enabled: bool = False
    inference_gateway_monthly_hard_limit: float = 20.0
    inference_gateway_per_request_limit: float = 1.0
    inference_gateway_default_tier: str = "LOCAL"
    inference_gateway_local_model: str = "qwen3:14b"
    inference_gateway_free_model: str = ""
    inference_gateway_fast_model: str = "qwen/qwen3.5-flash-02-23"
    inference_gateway_reasoning_model: str = "moonshotai/kimi-k2.5"
    inference_gateway_deep_model: str = "z-ai/glm-5"
    inference_gateway_frontier_model: str = "openai/gpt-5.4"
    inference_gateway_ollama_cloud_model: str = ""
    inference_gateway_ollama_cloud_base_url: str = ""
    inference_gateway_ollama_cloud_api_key: str = ""
    inference_gateway_openrouter_allowlist: str = Field(default="", alias="INFERENCE_GATEWAY_OPENROUTER_ALLOWLIST")
    inference_gateway_fast_input_per_m: float = 0.065
    inference_gateway_fast_output_per_m: float = 0.26
    inference_gateway_reasoning_input_per_m: float = 0.375
    inference_gateway_reasoning_output_per_m: float = 2.025
    inference_gateway_deep_input_per_m: float = 0.60
    inference_gateway_deep_output_per_m: float = 1.92
    inference_gateway_frontier_input_per_m: float = 2.50
    inference_gateway_frontier_output_per_m: float = 15.0
    apple_reminders_bridge_url: str = ""
    apple_reminders_bridge_token: str = ""
    apple_reminders_bridge_timeout_seconds: float = 15.0
    vulcan_default_output_tokens: int = 512

    @property
    def approved_inference_gateway_models(self) -> list[str]:
        if not self.inference_gateway_openrouter_allowlist:
            return []
        return [model.strip() for model in self.inference_gateway_openrouter_allowlist.split(",") if model.strip()]

    @property
    def ollama_warmup_model_names(self) -> list[str]:
        configured = [model.strip() for model in self.ollama_warmup_models.split(",") if model.strip()]
        candidates = configured or [
            self.ollama_chat_model,
            self.inference_gateway_local_model,
        ]
        models: list[str] = []
        for model in candidates:
            if model and model not in models:
                models.append(model)
        return models


    @property
    def approved_openrouter_models(self) -> list[str]:
        if not self.openrouter_allowlist:
            return []
        return [model.strip() for model in self.openrouter_allowlist.split(",") if model.strip()]


settings = Settings()
