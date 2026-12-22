"""The deploy check on who can unwrap with notifier-vault-key (T124, F8).

`scripts/` isn't in the Docker image, so there these tests skip; the CI tests job
runs them on the checkout.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "check_notifier_key_access.py"

pytestmark = pytest.mark.skipif(
    not SCRIPT.exists(), reason="scripts/ is not in the Docker image"
)

VAULT_ID = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/kv"
ROLES = "/subscriptions/s/providers/Microsoft.Authorization/roleDefinitions/"
CRYPTO_USER = ROLES + "12338af0-0e69-4776-bea7-57ae8d297424"
SECRETS_USER = ROLES + "4633458b-17de-408a-b874-0445c86b69e6"
CUSTOM = ROLES + "custom"
NOTIFIER = "notifier-principal"
WEB = "web-principal"

PERMISSIONS: dict[str, list[dict[str, Any]]] = {
    CRYPTO_USER: [
        {
            "dataActions": [
                "Microsoft.KeyVault/vaults/keys/read",
                "Microsoft.KeyVault/vaults/keys/wrap/action",
                "Microsoft.KeyVault/vaults/keys/unwrap/action",
                "Microsoft.KeyVault/vaults/keys/decrypt/action",
            ]
        }
    ],
    SECRETS_USER: [
        {"dataActions": ["Microsoft.KeyVault/vaults/secrets/getSecret/action"]}
    ],
}


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_notifier_key_access", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _assignment(principal: str, role: str) -> dict[str, str]:
    return {"principalId": principal, "roleDefinitionId": role}


class FakeAz:
    def __init__(
        self,
        assignments: list[dict[str, str]],
        permissions: dict[str, list[dict[str, Any]]] = PERMISSIONS,
        key_exists: bool = True,
    ) -> None:
        self.assignments = assignments
        self.permissions = permissions
        self.key_exists = key_exists

    def __call__(self, args: Sequence[str]) -> Any:
        if args[:2] == ["keyvault", "list"]:
            return [{"id": VAULT_ID, "properties": {"enableRbacAuthorization": True}}]
        if args[:2] == ["identity", "show"]:
            return {"principalId": NOTIFIER}
        if args[:3] == ["role", "assignment", "list"]:
            assert (
                args[args.index("--scope") + 1] == f"{VAULT_ID}/keys/notifier-vault-key"
            )
            return self.assignments
        if args[0] == "rest":
            url = args[args.index("--url") + 1]
            if "/keys?" in url:
                names = ["notifier-vault-key"] if self.key_exists else []
                return {"value": [{"name": name} for name in names]}
            role = url.split("https://management.azure.com", 1)[1].split("?", 1)[0]
            return {"properties": {"permissions": self.permissions[role]}}
        raise AssertionError(f"unexpected az call: {args}")


def test_passes_when_only_the_notifier_can_unwrap(
    capsys: pytest.CaptureFixture[str],
) -> None:
    az = FakeAz([_assignment(NOTIFIER, CRYPTO_USER), _assignment(WEB, SECRETS_USER)])

    assert _module().check("rg", "id", az) == 0
    assert "only the notifier" in capsys.readouterr().out


def test_fails_when_web_gets_crypto_user(capsys: pytest.CaptureFixture[str]) -> None:
    az = FakeAz([_assignment(NOTIFIER, CRYPTO_USER), _assignment(WEB, CRYPTO_USER)])

    assert _module().check("rg", "id", az) == 1
    assert f"principal {WEB} can use notifier-vault-key" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("data_actions", "not_data_actions", "forbidden"),
    [
        (["*"], [], True),
        (["Microsoft.KeyVault/vaults/keys/*"], [], True),
        (["microsoft.keyvault/vaults/keys/decrypt/action"], [], True),
        (["Microsoft.KeyVault/*"], ["Microsoft.KeyVault/vaults/keys/*"], False),
        (["Microsoft.KeyVault/vaults/keys/wrap/action"], [], False),
        (["Microsoft.KeyVault/vaults/secrets/*"], [], False),
    ],
)
def test_matches_wildcards_and_exclusions(
    data_actions: list[str], not_data_actions: list[str], forbidden: bool
) -> None:
    permissions = {
        CUSTOM: [{"dataActions": data_actions, "notDataActions": not_data_actions}]
    }
    az = FakeAz([_assignment("someone", CUSTOM)], permissions)

    assert (_module().check("rg", "id", az) == 1) is forbidden


def test_unknown_role_definitions_fail() -> None:
    found = _module().offending_assignments([_assignment(WEB, CUSTOM)], {}, NOTIFIER)

    assert found == [(WEB, CUSTOM, "unknown role definition")]


def test_passes_before_the_key_exists(capsys: pytest.CaptureFixture[str]) -> None:
    az = FakeAz([_assignment(WEB, CRYPTO_USER)], key_exists=False)

    assert _module().check("rg", "id", az) == 0
    assert "doesn't exist yet" in capsys.readouterr().out
