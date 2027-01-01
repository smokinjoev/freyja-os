#!/usr/bin/env python3
"""Create the single Authentik OIDC client used by Freyja's front-door proxies."""

import base64
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


BASE = os.environ.get("AUTHENTIK_API", "http://127.0.0.1:9002/api/v3")
TOKEN = Path(os.environ.get("AUTHENTIK_TOKEN_FILE", ".deploy-token")).read_text().strip()
OUTPUT = Path(os.environ.get("FAMILY_GATEWAY_ENV", ".family-gateway.env"))
SLUG = "family-gateway"
PROVIDER_NAME = "Verant Family Front Door OIDC"
APP_NAME = "Verant Family Front Door"
REDIRECTS = [
    "https://atlas.tail3995b4.ts.net:9445/oauth2/callback",
    "https://atlas.tail3995b4.ts.net:9446/oauth2/callback",
    "https://atlas.tail3995b4.ts.net:9451/oauth2/callback",
    "https://atlas.tail3995b4.ts.net:9452/oauth2/callback",
    "https://atlas.tail3995b4.ts.net:9453/oauth2/callback",
]


def request(method, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{method} {path}: HTTP {exc.code}: {exc.read().decode()}") from exc


def list_all(path, **params):
    query = urllib.parse.urlencode({"page_size": 100, **params})
    return request("GET", f"{path}?{query}")["results"]


def one(items, key, value):
    return next((item for item in items if item.get(key) == value), None)


existing = {}
if OUTPUT.exists():
    for line in OUTPUT.read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            existing[key] = value

family = one(list_all("/core/groups/"), "name", "Verant Family")
if family is None:
    raise RuntimeError("Verant Family group does not exist")

flows = list_all("/flows/instances/")
authorization_flow = one(flows, "slug", "default-provider-authorization-implicit-consent")["pk"]
invalidation_flow = one(flows, "slug", "default-provider-invalidation-flow")["pk"]
mapping_names = {
    "authentik default OAuth Mapping: OpenID 'openid'",
    "authentik default OAuth Mapping: OpenID 'email'",
    "authentik default OAuth Mapping: OpenID 'profile'",
}
mapping_ids = [
    item["pk"] for item in list_all("/propertymappings/all/") if item["name"] in mapping_names
]
signing_key = one(
    list_all("/crypto/certificatekeypairs/"), "name", "authentik Self-signed Certificate"
)["pk"]

provider = one(list_all("/providers/oauth2/"), "name", PROVIDER_NAME)
client_secret = existing.get("FAMILY_GATEWAY_CLIENT_SECRET")
created = []
redirect_payload = [{"matching_mode": "strict", "url": url} for url in REDIRECTS]
if provider is None:
    client_secret = secrets.token_urlsafe(48)
    provider = request(
        "POST",
        "/providers/oauth2/",
        {
            "name": PROVIDER_NAME,
            "authorization_flow": authorization_flow,
            "invalidation_flow": invalidation_flow,
            "property_mappings": mapping_ids,
            "client_type": "confidential",
            "grant_types": ["authorization_code"],
            "client_id": "freyja-family-gateway",
            "client_secret": client_secret,
            "redirect_uris": redirect_payload,
            "signing_key": signing_key,
            "sub_mode": "user_uuid",
            "issuer_mode": "per_provider",
        },
    )
    created.append("provider")
else:
    if not client_secret:
        raise RuntimeError("Existing gateway client secret is missing from the protected env file")
    request(
        "PATCH",
        f"/providers/oauth2/{provider['pk']}/",
        {"redirect_uris": redirect_payload, "grant_types": ["authorization_code"]},
    )

app = one(list_all("/core/applications/"), "slug", SLUG)
if app is None:
    app = request(
        "POST",
        "/core/applications/",
        {
            "name": APP_NAME,
            "slug": SLUG,
            "provider": provider["pk"],
            "policy_engine_mode": "all",
            "meta_launch_url": REDIRECTS[0].removesuffix("/oauth2/callback"),
        },
    )
    created.append("application")

bindings = list_all("/policies/bindings/")
if not any(
    item.get("target") == app["pk"] and item.get("group") == family["pk"]
    for item in bindings
):
    request(
        "POST",
        "/policies/bindings/",
        {
            "target": app["pk"],
            "group": family["pk"],
            "order": 0,
            "enabled": True,
            "negate": False,
            "timeout": 30,
            "failure_result": False,
        },
    )
    created.append("family-binding")

cookie_secret = existing.get("FAMILY_GATEWAY_COOKIE_SECRET")
if not cookie_secret:
    cookie_secret = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()

OUTPUT.write_text(
    "\n".join(
        [
            f"FAMILY_GATEWAY_CLIENT_ID={provider['client_id']}",
            f"FAMILY_GATEWAY_CLIENT_SECRET={client_secret}",
            f"FAMILY_GATEWAY_COOKIE_SECRET={cookie_secret}",
        ]
    )
    + "\n"
)
OUTPUT.chmod(0o600)
print("family_gateway=ready")
print("created=" + (",".join(created) if created else "none"))
