"""S1 — APIConfig.validate refuses remotely exploitable configurations.

Issue: a fresh install with no FILTERMATE_API_KEY and a non-loopback bind
shipped a remotely-driveable QGIS session. validate() now refuses such
configs unless the operator opts in via FILTERMATE_API_ALLOW_INSECURE=1.
"""
from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from filtermate_api.accessors import InMemoryAccessor  # noqa: E402
from filtermate_api.config import APIConfig, APIConfigError  # noqa: E402
from filtermate_api.server import create_app  # noqa: E402


class TestValidateAllowsLoopback:
    def test_loopback_127_no_auth_passes(self):
        APIConfig(host="127.0.0.1", api_key=None).validate()

    def test_loopback_localhost_no_auth_passes(self):
        APIConfig(host="localhost", api_key=None).validate()

    def test_loopback_ipv6_no_auth_passes(self):
        APIConfig(host="::1", api_key=None).validate()

    def test_loopback_with_wildcard_cors_and_key_passes(self):
        # On loopback, wildcard CORS is acceptable with a key — create_app
        # forces allow_credentials=False and a hostile page cannot know the key.
        APIConfig(host="127.0.0.1", cors_origins=["*"], api_key="secret-123").validate()

    def test_loopback_with_wildcard_cors_and_no_key_raises(self):
        # Audit 2026-10 (FilterMate 5): any web page the user visits could
        # read the layers and apply raw SQL subsets through the browser.
        cfg = APIConfig(host="127.0.0.1", cors_origins=["*"], api_key=None)
        with pytest.raises(APIConfigError, match="wildcard but api_key is unset"):
            cfg.validate()

    def test_loopback_with_explicit_origin_and_no_key_passes(self):
        APIConfig(host="127.0.0.1", cors_origins=["http://localhost:3000"], api_key=None).validate()


class TestValidateRejectsRemoteExposure:
    def test_zero_zero_zero_zero_no_auth_raises(self):
        cfg = APIConfig(host="0.0.0.0", api_key=None)
        with pytest.raises(APIConfigError, match="non-loopback"):
            cfg.validate()

    def test_lan_ip_no_auth_raises(self):
        cfg = APIConfig(host="192.168.1.10", api_key=None)
        with pytest.raises(APIConfigError, match="api_key is unset"):
            cfg.validate()

    def test_public_host_no_auth_raises(self):
        cfg = APIConfig(host="api.example.com", api_key=None)
        with pytest.raises(APIConfigError):
            cfg.validate()

    def test_non_loopback_with_auth_but_wildcard_cors_raises(self):
        cfg = APIConfig(
            host="0.0.0.0",
            api_key="secret-123",
            cors_origins=["*"],
        )
        with pytest.raises(APIConfigError, match="wildcard"):
            cfg.validate()

    def test_non_loopback_with_auth_and_explicit_origins_passes(self):
        APIConfig(
            host="0.0.0.0",
            api_key="secret-123",
            cors_origins=["https://app.example.com"],
        ).validate()


class TestInsecureOverride:
    def test_allow_insecure_true_bypasses_validation(self):
        cfg = APIConfig(host="0.0.0.0", api_key=None, cors_origins=["*"])
        # Should not raise.
        cfg.validate(allow_insecure=True)

    def test_env_var_bypasses_validation(self, monkeypatch):
        monkeypatch.setenv("FILTERMATE_API_ALLOW_INSECURE", "1")
        cfg = APIConfig(host="0.0.0.0", api_key=None)
        cfg.validate()

    def test_env_var_false_does_not_bypass(self, monkeypatch):
        monkeypatch.setenv("FILTERMATE_API_ALLOW_INSECURE", "false")
        cfg = APIConfig(host="0.0.0.0", api_key=None)
        with pytest.raises(APIConfigError):
            cfg.validate()

    def test_explicit_false_overrides_env(self, monkeypatch):
        monkeypatch.setenv("FILTERMATE_API_ALLOW_INSECURE", "1")
        cfg = APIConfig(host="0.0.0.0", api_key=None)
        with pytest.raises(APIConfigError):
            cfg.validate(allow_insecure=False)


class TestCreateAppPropagatesValidation:
    def test_create_app_refuses_insecure_config(self):
        cfg = APIConfig(host="0.0.0.0", api_key=None)
        with pytest.raises(APIConfigError):
            create_app(config=cfg, accessor=InMemoryAccessor())

    def test_create_app_with_explicit_override_succeeds(self):
        cfg = APIConfig(host="0.0.0.0", api_key=None)
        app = create_app(
            config=cfg,
            accessor=InMemoryAccessor(),
            allow_insecure=True,
        )
        client = TestClient(app, base_url="http://127.0.0.1:8000")
        assert client.get("/").status_code == 200

    def test_create_app_default_loopback_still_works(self):
        # Regression guard: the existing dev-mode contract (api_key=None
        # on 127.0.0.1) must keep working without ceremony.
        app = create_app(
            config=APIConfig(),
            accessor=InMemoryAccessor(),
        )
        assert TestClient(app, base_url="http://127.0.0.1:8000").get("/").status_code == 200


class TestApiKeyJsonPlaintextWarning:
    """S4 (audit 2026-04-29): warn when api_key is loaded from JSON in plaintext.

    QGIS profile dirs are commonly synced (Dropbox/OneDrive); a key in
    config.json is a quiet credential leak. The warning steers operators
    toward the FILTERMATE_API_KEY env var without breaking existing
    deployments.
    """

    def test_api_key_in_json_emits_warning(self, tmp_path, caplog):
        path = tmp_path / "config.json"
        path.write_text('{"API": {"api_key": "secret-from-json"}}', encoding="utf-8")

        with caplog.at_level("WARNING", logger="filtermate_api"):
            cfg = APIConfig.from_json(path)

        assert cfg.api_key == "secret-from-json"
        assert any(
            "plaintext" in record.message and "FILTERMATE_API_KEY" in record.message
            for record in caplog.records
        ), "Expected a plaintext-key warning naming the env var alternative"

    def test_no_api_key_in_json_no_warning(self, tmp_path, caplog):
        path = tmp_path / "config.json"
        path.write_text('{"API": {"host": "127.0.0.1"}}', encoding="utf-8")

        with caplog.at_level("WARNING", logger="filtermate_api"):
            cfg = APIConfig.from_json(path)

        assert cfg.api_key is None
        assert not any(
            "plaintext" in record.message for record in caplog.records
        )

    def test_empty_string_api_key_no_warning(self, tmp_path, caplog):
        # Empty string is normalized to None — no secret, no warning.
        path = tmp_path / "config.json"
        path.write_text('{"API": {"api_key": ""}}', encoding="utf-8")

        with caplog.at_level("WARNING", logger="filtermate_api"):
            cfg = APIConfig.from_json(path)

        assert cfg.api_key is None
        assert not any(
            "plaintext" in record.message for record in caplog.records
        )


class TestWildcardCorsForcesNoCredentials:
    def test_wildcard_origin_disables_credentials_in_response(self):
        # When origins=["*"], the CORS middleware must not advertise
        # allow-credentials — even on loopback. Browsers ignore that
        # combination silently; we make the policy explicit.
        cfg = APIConfig(host="127.0.0.1", cors_origins=["*"], api_key="secret-123")
        client = TestClient(create_app(config=cfg, accessor=InMemoryAccessor()), base_url="http://127.0.0.1:8000")
        response = client.options(
            "/layers",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert response.headers.get("access-control-allow-credentials") != "true"

    def test_explicit_origin_allows_credentials(self):
        cfg = APIConfig(
            host="127.0.0.1",
            cors_origins=["https://trusted.example"],
        )
        client = TestClient(create_app(config=cfg, accessor=InMemoryAccessor()), base_url="http://127.0.0.1:8000")
        response = client.options(
            "/layers",
            headers={
                "Origin": "https://trusted.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert response.headers.get("access-control-allow-credentials") == "true"


class TestApiKeyHashAtRest:
    """P1-S4 (audit 2026-04-29): never compare against plaintext at runtime.

    The middleware sees only the digest. JSON deployments can avoid
    landing plaintext on disk entirely by setting ``api_key_sha256``
    instead of ``api_key``.
    """

    _SECRET = "shared-secret-123"
    _SECRET_HASH = (
        "da68a9aa0f4fa7079603140103d3ec5d24f2cfcb18113d5e841263d6e1567206"
    )

    def test_post_init_derives_hash_from_plaintext(self):
        cfg = APIConfig(api_key=self._SECRET)
        assert cfg.api_key_hash == self._SECRET_HASH
        assert cfg.has_auth is True

    def test_post_init_keeps_explicit_hash(self):
        cfg = APIConfig(api_key_hash=self._SECRET_HASH)
        # No plaintext was provided — just the digest survives.
        assert cfg.api_key is None
        assert cfg.api_key_hash == self._SECRET_HASH
        assert cfg.has_auth is True

    def test_no_auth_when_neither_set(self):
        cfg = APIConfig()
        assert cfg.api_key is None
        assert cfg.api_key_hash is None
        assert cfg.has_auth is False

    def test_from_json_api_key_sha256_avoids_plaintext_warning(
        self, tmp_path, caplog
    ):
        path = tmp_path / "config.json"
        path.write_text(
            f'{{"API": {{"api_key_sha256": "{self._SECRET_HASH}"}}}}',
            encoding="utf-8",
        )
        with caplog.at_level("WARNING", logger="filtermate_api"):
            cfg = APIConfig.from_json(path)
        assert cfg.api_key is None
        assert cfg.api_key_hash == self._SECRET_HASH
        assert not any(
            "plaintext" in record.message for record in caplog.records
        ), "Hash-at-rest path must not emit the plaintext warning"

    def test_from_json_hash_wins_over_legacy_plaintext(self, tmp_path, caplog):
        path = tmp_path / "config.json"
        path.write_text(
            f'{{"API": {{"api_key": "ignored-legacy", "api_key_sha256": "{self._SECRET_HASH}"}}}}',
            encoding="utf-8",
        )
        with caplog.at_level("WARNING", logger="filtermate_api"):
            cfg = APIConfig.from_json(path)
        # When both fields ship, the digest is authoritative and the
        # warning stays silent — the operator already migrated.
        assert cfg.api_key is None
        assert cfg.api_key_hash == self._SECRET_HASH
        assert not any(
            "plaintext" in record.message for record in caplog.records
        )

    def test_from_json_api_key_sha256_normalised_to_lowercase(self, tmp_path):
        path = tmp_path / "config.json"
        path.write_text(
            f'{{"API": {{"api_key_sha256": "  {self._SECRET_HASH.upper()}  "}}}}',
            encoding="utf-8",
        )
        cfg = APIConfig.from_json(path)
        assert cfg.api_key_hash == self._SECRET_HASH


class TestApiKeyMiddlewareHashCompare:
    """End-to-end: middleware accepts requests whose header digest matches."""

    _SECRET = "shared-secret-123"
    _SECRET_HASH = (
        "da68a9aa0f4fa7079603140103d3ec5d24f2cfcb18113d5e841263d6e1567206"
    )

    def _client(self) -> TestClient:
        cfg = APIConfig(api_key_hash=self._SECRET_HASH)
        return TestClient(create_app(config=cfg, accessor=InMemoryAccessor()), base_url="http://127.0.0.1:8000")

    def test_correct_plaintext_authorises(self):
        response = self._client().get(
            "/layers", headers={"X-API-Key": self._SECRET}
        )
        assert response.status_code == 200

    def test_wrong_plaintext_rejected(self):
        response = self._client().get(
            "/layers", headers={"X-API-Key": "wrong"}
        )
        assert response.status_code == 401

    def test_raw_hash_in_header_is_rejected(self):
        # A leaked digest must NOT authenticate as if it were the key.
        # The middleware hashes the provided header and compares against
        # the stored digest, so passing the digest yields a digest of a
        # digest (≠ stored). Anyone with read access to config.json
        # cannot escalate to API access.
        response = self._client().get(
            "/layers", headers={"X-API-Key": self._SECRET_HASH}
        )
        assert response.status_code == 401

    def test_missing_header_rejected(self):
        response = self._client().get("/layers")
        assert response.status_code == 401

    def test_health_check_open_even_with_auth_enabled(self):
        # Liveness probes never carry a key — root path stays public.
        response = self._client().get("/")
        assert response.status_code == 200
