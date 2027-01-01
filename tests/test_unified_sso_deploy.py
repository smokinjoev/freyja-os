from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def _compose(name: str) -> dict:
    path = ROOT / "deploy" / "compose" / name / "compose.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _env_example(name: str) -> str:
    path = ROOT / "deploy" / "compose" / name / ".env.example"
    return path.read_text(encoding="utf-8")


def test_authentik_is_private_pinned_and_persistent():
    compose = _compose("authentik")
    services = compose["services"]
    assert services["server"]["image"].endswith("${AUTHENTIK_VERSION:?pin AUTHENTIK_VERSION}")
    assert services["worker"]["image"] == services["server"]["image"]
    assert services["server"]["ports"][0].startswith("${AUTHENTIK_BIND_IP:-127.0.0.1}:")
    assert "/var/run/docker.sock" not in services["worker"].get("volumes", [])
    proxy = services["internal-oidc-proxy"]
    assert proxy["image"].startswith("nginx@sha256:")
    assert "atlas.tail3995b4.ts.net" in proxy["networks"]["open-webui"]["aliases"]
    assert "authentik-postgresql:/var/lib/postgresql/data" in services["postgresql"]["volumes"]
    assert "latest" not in _env_example("authentik")


def test_librechat_oidc_is_wired_but_disabled_by_default():
    env = _compose("librechat")["services"]["api"]["environment"]
    config = yaml.safe_load(
        (ROOT / "deploy/compose/librechat/librechat.yaml").read_text(encoding="utf-8")
    )
    assert config["registration"]["socialLogins"] == ["openid"]
    assert env["ALLOW_SOCIAL_LOGIN"] == "${ALLOW_SOCIAL_LOGIN:-false}"
    assert env["ALLOW_SOCIAL_REGISTRATION"] == "${ALLOW_SOCIAL_REGISTRATION:-false}"
    assert env["OPENID_ISSUER"] == "${OPENID_ISSUER:-}"
    assert env["OPENID_CALLBACK_URL"].endswith("/oauth/openid/callback}")
    assert env["OPENID_AUTO_REDIRECT"] == "${OPENID_AUTO_REDIRECT:-false}"
    assert _compose("librechat")["services"]["api"]["ports"][0].startswith(
        "${LIBRECHAT_BIND_IP:-127.0.0.1}:"
    )


def test_open_webui_oidc_preserves_recovery_login_by_default():
    env = _compose("open-webui")["services"]["open-webui"]["environment"]
    assert env["ENABLE_OAUTH"] == "${ENABLE_OAUTH:-false}"
    assert env["ENABLE_LOGIN_FORM"] == "${ENABLE_LOGIN_FORM:-true}"
    assert env["OAUTH_AUTO_REDIRECT"] == "${OAUTH_AUTO_REDIRECT:-false}"
    assert env["OAUTH_MERGE_ACCOUNTS_BY_EMAIL"] == "${OAUTH_MERGE_ACCOUNTS_BY_EMAIL:-false}"
    assert env["ENABLE_OAUTH_ID_TOKEN_COOKIE"] == "${ENABLE_OAUTH_ID_TOKEN_COOKIE:-false}"
    assert _compose("open-webui")["services"]["open-webui"]["ports"][0].startswith(
        "${OPEN_WEBUI_BIND_IP:-127.0.0.1}:"
    )


def test_family_gateway_is_loopback_only_and_uses_authorization_code():
    compose = yaml.safe_load(
        (ROOT / "deploy/compose/authentik/family-gateway.compose.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert compose["services"]["portal"]["environment"][
        "OAUTH2_PROXY_HTTP_ADDRESS"
    ] == "127.0.0.1:9092"
    assert compose["services"]["quick-code"]["environment"][
        "OAUTH2_PROXY_HTTP_ADDRESS"
    ] == "127.0.0.1:4098"
    script = (
        ROOT / "deploy/compose/authentik/configure_family_gateway.py"
    ).read_text(encoding="utf-8")
    assert '"grant_types": ["authorization_code"]' in script
    assert '"Verant Family"' in script


def test_runbook_keeps_home_assistant_and_recovery_accounts_outside_cutover():
    runbook = (ROOT / "deploy/compose/authentik/README.md").read_text(encoding="utf-8")
    assert "Home Assistant is intentionally excluded" in runbook
    assert "recovery administrator" in runbook
    assert "OAUTH_MERGE_ACCOUNTS_BY_EMAIL=true" in runbook
    assert "/auth?form=true" in runbook


def test_family_dashboard_uses_the_authenticated_front_door():
    page = (ROOT / "deploy/family-dashboard/index.html").read_text(encoding="utf-8")
    assert "https://atlas.tail3995b4.ts.net:9445/" in page
    assert "https://atlas.tail3995b4.ts.net:9446/" in page
    assert "http://100.119.235.114:9091/" not in page
    assert "Weather Radar" not in page
    assert "RainViewer" not in page
