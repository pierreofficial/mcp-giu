"""Fail if anyone but the notifier can unwrap with notifier-vault-key (T124, F8).

Run by the Deploy and Infra workflows after `azure/login`:

    RESOURCE_GROUP=rg-unimcp-prod python3 scripts/check_notifier_key_access.py

It finds the key in the resource group's vault and lists every role assignment that
applies to it, inherited ones included (resource group, subscription, management
group). For each one it reads the role definition and checks its data actions. Any
principal other than the notifier's identity whose role allows
`Microsoft.KeyVault/vaults/keys/unwrap/action` or `.../decrypt/action` on the key
fails the check: groups too, as their members could use it. `web` wraps with the
public key it is given as a setting and needs no role on the key (D18 decision 7,
T114).

Needs only read access (the deploy identity is Contributor) and only the standard
library and the `az` CLI. Before the key exists (Infra hasn't run yet) it prints a
notice and passes. Prints principal and role IDs, never a key or a secret.
"""

import fnmatch
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

KEY_NAME = "notifier-vault-key"
DEFAULT_IDENTITY = "id-unimcp-notifier-prod"
FORBIDDEN_ACTIONS = (
    "Microsoft.KeyVault/vaults/keys/unwrap/action",
    "Microsoft.KeyVault/vaults/keys/decrypt/action",
)
ARM = "https://management.azure.com"
ROLE_DEFINITION_API = "2022-04-01"
VAULT_API = "2023-07-01"

AzRunner = Callable[[Sequence[str]], Any]


def _matches(pattern: str, action: str) -> bool:
    # Azure RBAC action patterns are case-insensitive and use `*` as the only wildcard.
    return fnmatch.fnmatchcase(action.lower(), pattern.lower().replace("[", "[[]"))


def permits(permissions: Iterable[Mapping[str, Any]], action: str) -> bool:
    """Whether a role definition's permissions allow a data action.

    Each permission block allows the actions in its dataActions minus those in its
    notDataActions; the role allows what any block allows.
    """
    for block in permissions:
        allowed = block.get("dataActions") or []
        excluded = block.get("notDataActions") or []
        if any(_matches(p, action) for p in allowed) and not any(
            _matches(p, action) for p in excluded
        ):
            return True
    return False


def offending_assignments(
    assignments: Iterable[Mapping[str, Any]],
    role_permissions: Mapping[str, Sequence[Mapping[str, Any]]],
    notifier_principal_id: str,
) -> list[tuple[str, str, str]]:
    """The (principal ID, role definition ID, action) of each forbidden assignment.

    An assignment whose role definition is missing from `role_permissions` counts as
    forbidden: the check can't prove it harmless.
    """
    found: list[tuple[str, str, str]] = []
    for assignment in assignments:
        principal = str(assignment.get("principalId", ""))
        if principal.lower() == notifier_principal_id.lower():
            continue
        role = str(assignment.get("roleDefinitionId", ""))
        permissions = role_permissions.get(role.lower())
        if permissions is None:
            found.append((principal, role, "unknown role definition"))
            continue
        for action in FORBIDDEN_ACTIONS:
            if permits(permissions, action):
                found.append((principal, role, action))
                break
    return found


def run_az(args: Sequence[str]) -> Any:
    done = subprocess.run(
        ["az", *args, "-o", "json"], capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise RuntimeError(
            f"az {' '.join(args[:3])} failed: {done.stderr.strip()[-500:]}"
        )
    return json.loads(done.stdout) if done.stdout.strip() else None


def check(resource_group: str, identity_name: str, az: AzRunner = run_az) -> int:
    vaults = az(["keyvault", "list", "-g", resource_group])
    if not vaults:
        print(f"key-access-check: no Key Vault in {resource_group}")
        return 1
    if len(vaults) != 1:
        print(f"key-access-check: expected one Key Vault in {resource_group}")
        return 1
    vault = vaults[0]
    if not vault.get("properties", {}).get("enableRbacAuthorization"):
        print(
            "key-access-check: the vault doesn't use Azure RBAC; access policies aren't checked"
        )
        return 1
    key_id = f"{vault['id']}/keys/{KEY_NAME}"
    # The control-plane list of the vault's keys: Contributor can read it, while
    # `az keyvault key show` would need a data-plane role.
    keys = az(
        [
            "rest",
            "--method",
            "get",
            "--url",
            f"{ARM}{vault['id']}/keys?api-version={VAULT_API}",
        ]
    )
    names = {str(k.get("name", "")).lower() for k in (keys or {}).get("value", [])}
    if KEY_NAME.lower() not in names:
        print(f"key-access-check: {KEY_NAME} doesn't exist yet; nothing to check")
        return 0

    notifier = az(["identity", "show", "-g", resource_group, "-n", identity_name])
    notifier_principal_id = str(notifier["principalId"])

    assignments = (
        az(["role", "assignment", "list", "--scope", key_id, "--include-inherited"])
        or []
    )
    role_permissions: dict[str, Sequence[Mapping[str, Any]]] = {}
    for role in {str(a.get("roleDefinitionId", "")) for a in assignments}:
        definition = az(
            [
                "rest",
                "--method",
                "get",
                "--url",
                f"{ARM}{role}?api-version={ROLE_DEFINITION_API}",
            ]
        )
        if definition:
            role_permissions[role.lower()] = definition.get("properties", {}).get(
                "permissions", []
            )

    print(
        f"key-access-check: {len(assignments)} role assignments apply to {KEY_NAME}; "
        f"the notifier is {notifier_principal_id}"
    )
    found = offending_assignments(assignments, role_permissions, notifier_principal_id)
    for principal, role, action in found:
        print(
            f"::error::principal {principal} can use {KEY_NAME} ({action}) "
            f"through role {role}"
        )
    if found:
        return 1
    print(f"key-access-check: only the notifier can unwrap or decrypt with {KEY_NAME}")
    return 0


def main(env: Mapping[str, str] = os.environ) -> int:
    resource_group = env.get("RESOURCE_GROUP", "")
    if not resource_group:
        print("key-access-check: set RESOURCE_GROUP")
        return 2
    return check(resource_group, env.get("NOTIFIER_IDENTITY", DEFAULT_IDENTITY))


if __name__ == "__main__":
    sys.exit(main())
