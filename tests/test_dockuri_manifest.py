from __future__ import annotations

import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / "src" / "dockuri.json"
SRC_ROOT = REPO_ROOT / "src"
EXPECTED_SCHEMA = "wellmanifest.dockuri/manifest/v1"
EXPECTED_APP = "semcod-portalhub"
EXPECTED_VERSION = "1.0.0"
EXPECTED_REPOSITORY = "https://github.com/semcod/portalhub"
EXPECTED_AUTHORITY = "catalog_only_no_execution_grant"
ALLOWED_EFFECTS = frozenset({"pure"})
EXPECTED_URI_PREFIX = "proc://semcod-portalhub/"


def _load_manifest() -> dict[str, Any]:
    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        msg = "Manifest root must be a JSON object"
        raise TypeError(msg)
    return raw


def _resolve_runtime_ref(runtime_ref: str) -> Callable[..., Any]:
    src_root_str = str(SRC_ROOT)
    if src_root_str not in sys.path:
        sys.path.insert(0, src_root_str)

    rel_path, symbol_name = runtime_ref.split(":", maxsplit=1)
    prefix = "src/"
    if not rel_path.startswith(prefix):
        msg = f"Unexpected runtime ref root: {runtime_ref}"
        raise ValueError(msg)
    module_path = rel_path[len(prefix) :].removesuffix(".py")
    module_name = module_path.replace("/", ".")
    module = importlib.import_module(module_name)
    target = getattr(module, symbol_name)
    if not callable(target):
        msg = f"Runtime ref is not callable: {runtime_ref}"
        raise TypeError(msg)
    return target  # type: ignore[no-any-return]


def test_dockuri_manifest_structure_and_closed_schemas() -> None:
    manifest = _load_manifest()

    assert manifest["schema"] == EXPECTED_SCHEMA
    assert manifest["app"] == EXPECTED_APP
    assert manifest["version"] == EXPECTED_VERSION
    assert manifest["repository"] == EXPECTED_REPOSITORY
    assert manifest["authority"] == EXPECTED_AUTHORITY
    assert manifest["grants_execution_authority"] is False

    operations = manifest["operations"]
    assert isinstance(operations, list)
    assert len(operations) == 6

    seen_ids: set[str] = set()
    seen_uris: set[str] = set()
    for op in operations:
        assert isinstance(op, dict)
        op_id = op["id"]
        uri = op["uri"]
        description = op["description"]
        effects = op["effects"]
        runtime_ref = op["runtimeRef"]
        input_schema = op["inputSchema"]

        assert isinstance(op_id, str) and op_id
        assert op_id not in seen_ids
        seen_ids.add(op_id)

        assert isinstance(uri, str)
        assert uri.startswith(EXPECTED_URI_PREFIX)
        assert uri.endswith("/v1")
        assert uri not in seen_uris
        seen_uris.add(uri)

        assert isinstance(description, str) and description

        assert isinstance(effects, list) and effects
        assert set(effects).issubset(ALLOWED_EFFECTS)

        assert isinstance(runtime_ref, str) and ":" in runtime_ref
        rel_path, symbol_name = runtime_ref.split(":", maxsplit=1)
        assert (REPO_ROOT / Path(*rel_path.split("/"))).is_file()
        assert symbol_name

        assert isinstance(input_schema, dict)
        assert input_schema["type"] == "object"
        assert input_schema["additionalProperties"] is False
        assert isinstance(input_schema["properties"], dict)


def test_runtime_refs_resolve_and_invoke_all_six_operations() -> None:
    manifest = _load_manifest()
    by_id: dict[str, Callable[..., Any]] = {}
    for op in manifest["operations"]:
        by_id[op["id"]] = _resolve_runtime_ref(op["runtimeRef"])

    assert by_id["resolve_portalhub_family"]("portalhub-web-1") == "portalhub"

    categorize = by_id["categorize_portalhub_service"]
    assert (
        categorize(
            kind="http",
            name="portalhub",
            process="python3",
            container=None,
        )
        == "raw"
    )

    owner_from_cgroup = by_id["parse_portalhub_cgroup_owner"]
    owner = owner_from_cgroup(
        "0::/user.slice/user-1000.slice/user@1000.service/app.slice/"
        "portalhub.service\n"
    )
    assert owner["unit"] == "portalhub.service"
    assert owner["scope"] == "user"

    priority_for = by_id["resolve_portalhub_resource_priority"]
    assert priority_for("portalhub.service", {"portalhub.service": "high"}) == "high"

    system: dict[str, Any] = {
        "memory": {"swap_percent": 95.0, "available_gib": 4.0},
        "disk": {"free_gib": 50.0},
        "load": {"per_cpu": 0.5},
        "psi": {"memory": {"avg10": 1.0}},
    }
    cfg: dict[str, Any] = {
        "thresholds": {
            "swap_percent": 80.0,
            "available_gib": 2.0,
            "disk_free_gib": 10.0,
            "load_per_cpu": 2.0,
            "psi_memory_avg10": 10.0,
        },
        "hysteresis": {"default_percent": 10.0},
    }
    alerts = by_id["evaluate_portalhub_alerts"](system, cfg)
    assert len(alerts) == 1
    assert alerts[0]["code"] == "swap-high"

    assert by_id["extract_portalhub_alert_metric"](system, "swap-high") == 95.0
