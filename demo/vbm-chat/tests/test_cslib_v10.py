"""Unit, CLI, and optional live Lean 4.37.1 tests for VBM v10 CSLib integration."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import Any

import pytest

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

import backend  # noqa: F401 - ensures inference/dev10/python is on sys.path

REPO_ROOT = Path(__file__).resolve().parents[3]

from vbm_v9 import (
    CSLIB_REPO,
    MAX_INLINE_LAKE_MANIFEST_BYTES,
    CslibOverlay,
    GigaLeanBatchItem,
    GigaLeanBatchResult,
    GigaLeanClient,
    GigaLeanHit,
    GigaLeanHybridSearchResult,
    GigaLeanOfflineError,
    GigaLeanSearchResult,
    GigaLeanSubgoalRetrieveResult,
    GigaLeanTiming,
    IncrementalVbmStore,
    PublicEntry,
    StaleSnapshotError,
    TieredPublicCatalog,
    TurboLeanGate,
    VbmLeanVerifierPool,
    VbmV9Controller,
    build_lean_paths_with_cslib,
    discover_cslib_overlay,
    execute_trial_local_path,
    extract_missing_lemma_queries,
    is_cslib_core_repo,
    manifest_cslib_rev,
    manifest_mathlib_rev,
    manifest_requires_cslib,
    module_hints_cslib,
    parse_optional_bool,
    resolve_bin_dir,
    resolve_prefer_cslib,
    resolve_sysroot,
    serialize_lake_manifest,
    source_hints_cslib,
    statement_to_theorem_snippet,
)
from vbm_v9 import cli as vbm_cli
from vbm_v9.protocol import DEFAULT_LEAN_TOOLCHAIN, LEAN_COMMIT


SAMPLE_CSLIB_REV = "49a01b2c3d4e5f60718293a4b5c6d7e8f9012345"
SAMPLE_MATHLIB_REV = "abcdef0123456789abcdef0123456789abcdef01"


def _sample_cslib_manifest(
    *,
    cslib_rev: str = SAMPLE_CSLIB_REV,
    mathlib_rev: str = SAMPLE_MATHLIB_REV,
    packages_dir: str = ".lake/packages",
) -> dict[str, Any]:
    return {
        "version": "1.1.0",
        "packagesDir": packages_dir,
        "packages": [
            {
                "type": "git",
                "name": "cslib",
                "url": "https://github.com/leanprover/cslib",
                "rev": cslib_rev,
            },
            {
                "type": "git",
                "name": "mathlib",
                "url": "https://github.com/leanprover-community/mathlib4",
                "rev": mathlib_rev,
            },
        ],
    }


def _make_lake_cslib_workspace(
    root: Path,
    *,
    toolchain: str = DEFAULT_LEAN_TOOLCHAIN,
    cslib_rev: str = SAMPLE_CSLIB_REV,
    mathlib_rev: str = SAMPLE_MATHLIB_REV,
    include_cslib_olean: bool = True,
    include_mathlib_olean: bool = True,
    packages_dir: str = ".lake/packages",
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "lean-toolchain").write_text(f"{toolchain}\n", encoding="utf-8")
    (root / "lake-manifest.json").write_text(
        json.dumps(
            _sample_cslib_manifest(
                cslib_rev=cslib_rev,
                mathlib_rev=mathlib_rev,
                packages_dir=packages_dir,
            )
        ),
        encoding="utf-8",
    )
    (root / ".lake" / "build" / "lib" / "lean").mkdir(parents=True, exist_ok=True)
    cslib_lib = root / ".lake" / "packages" / "cslib" / ".lake" / "build" / "lib" / "lean"
    cslib_lib.mkdir(parents=True, exist_ok=True)
    if include_cslib_olean:
        (cslib_lib / "Cslib" / "Algorithms" / "Lean").mkdir(parents=True, exist_ok=True)
        (cslib_lib / "Cslib" / "Algorithms" / "Lean" / "TimeM.olean").write_bytes(b"fake-cslib-olean")
    mathlib_lib = root / ".lake" / "packages" / "mathlib" / ".lake" / "build" / "lib" / "lean"
    mathlib_lib.mkdir(parents=True, exist_ok=True)
    if include_mathlib_olean:
        (mathlib_lib / "Mathlib.olean").write_bytes(b"fake-mathlib-olean")
    batteries_lib = root / ".lake" / "packages" / "batteries" / ".lake" / "build" / "lib" / "lean"
    batteries_lib.mkdir(parents=True, exist_ok=True)
    (batteries_lib / "Batteries.olean").write_bytes(b"fake-batteries-olean")
    return root


def _make_stub_daemon_binaries(bin_dir: Path) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name in ("vbm-probe-daemon", "vbm-audit-daemon", "vbm-recheck"):
        p = bin_dir / name
        p.write_text(f"#!/bin/sh\n# stub {name}\nexit 0\n", encoding="utf-8")
        p.chmod(0o755)
    return bin_dir


# ---------------------------------------------------------------------------
# 1. cslib.py helpers & manifest serialization
# ---------------------------------------------------------------------------


def test_parse_optional_bool_and_repo_helpers():
    assert parse_optional_bool(None) is None
    assert parse_optional_bool("") is None
    assert parse_optional_bool("auto") is None
    assert parse_optional_bool(" AUTO ") is None
    assert parse_optional_bool(True) is True
    assert parse_optional_bool(False) is False
    assert parse_optional_bool("true") is True
    assert parse_optional_bool("1") is True
    assert parse_optional_bool("yes") is True
    assert parse_optional_bool("false") is False
    assert parse_optional_bool("0") is False
    assert parse_optional_bool("off") is False
    with pytest.raises(ValueError):
        parse_optional_bool("maybe")

    assert is_cslib_core_repo("leanprover/cslib") is True
    assert is_cslib_core_repo(" LeanProver/CSLib ") is True
    assert is_cslib_core_repo("leanprover/lean4") is False
    assert is_cslib_core_repo(None) is False


def test_serialize_lake_manifest_inline_wire_contract(tmp_path: Path):
    doc = _sample_cslib_manifest()
    m_file = tmp_path / "lake-manifest.json"
    m_file.write_text(json.dumps(doc, indent=2), encoding="utf-8")

    # Dict, inline JSON, file path, and project directory all produce identical compact inline JSON
    s_dict = serialize_lake_manifest(doc)
    s_inline = serialize_lake_manifest(json.dumps(doc, indent=4))
    s_file = serialize_lake_manifest(m_file)
    s_file_str = serialize_lake_manifest(str(m_file))
    s_dir = serialize_lake_manifest(tmp_path)

    assert s_dict == s_inline == s_file == s_file_str == s_dir
    assert s_file is not None
    assert s_file.startswith("{") and s_file.endswith("}")
    assert str(tmp_path) not in s_file
    assert serialize_lake_manifest(None) is None
    assert serialize_lake_manifest("   ") is None

    # Missing file -> FileNotFoundError
    with pytest.raises(FileNotFoundError):
        serialize_lake_manifest(tmp_path / "does-not-exist.json")

    # Non-object / invalid JSON -> ValueError
    with pytest.raises(ValueError):
        serialize_lake_manifest("[1, 2, 3]")
    with pytest.raises(ValueError):
        serialize_lake_manifest("{bad json")

    # Wrong type -> TypeError
    with pytest.raises(TypeError):
        serialize_lake_manifest(123)  # type: ignore[arg-type]

    # Exceeding wire cap -> ValueError
    big_doc = {"packages": [{"name": "cslib", "blob": "x" * 2048}]}
    with pytest.raises(ValueError, match="wire limit"):
        serialize_lake_manifest(big_doc, max_bytes=256)
    oversized = {"packages": [{"name": "cslib", "blob": "a" * (MAX_INLINE_LAKE_MANIFEST_BYTES + 64)}]}
    with pytest.raises(ValueError, match="wire limit"):
        serialize_lake_manifest(oversized)


def test_manifest_detection_nested_guillemets_and_spoof_rejection():
    nested = {
        "packages": [
            {
                "git": {
                    "name": "«cslib»",
                    "url": "git@github.com:leanprover/cslib.git",
                    "rev": SAMPLE_CSLIB_REV,
                }
            },
            {
                "git": {
                    "name": "mathlib",
                    "url": "https://github.com/leanprover-community/mathlib4.git",
                    "rev": SAMPLE_MATHLIB_REV,
                }
            },
        ]
    }
    assert manifest_requires_cslib(nested) is True
    assert manifest_cslib_rev(nested) == SAMPLE_CSLIB_REV
    assert manifest_mathlib_rev(nested) == SAMPLE_MATHLIB_REV

    # Spoofed lookalike hostnames must NOT match
    spoofed = {
        "packages": [
            {"name": "not_cslib", "url": "https://evilgithub.com/leanprover/cslib", "rev": "1111"},
            {
                "name": "not_mathlib",
                "url": "https://evilgithub.com/leanprover-community/mathlib4",
                "rev": "2222",
            },
        ]
    }
    assert manifest_requires_cslib(spoofed) is False
    assert manifest_cslib_rev(spoofed) is None
    assert manifest_mathlib_rev(spoofed) is None
    assert manifest_requires_cslib("{corrupt") is False


def test_resolve_prefer_cslib_precedence_and_auto_detection():
    cslib_manifest = _sample_cslib_manifest()
    plain_manifest = {"packages": [{"name": "batteries", "rev": "deadbeef"}]}

    # Explicit overrides always win
    assert resolve_prefer_cslib(True, domain="number-theory", lake_manifest=plain_manifest) is True
    assert (
        resolve_prefer_cslib(
            False,
            domain="computer-science-verification",
            lake_manifest=cslib_manifest,
            base_import="Cslib.Algorithms.Lean.TimeM",
            goal_statement="Cslib.LTS.Bisimilar p q",
        )
        is False
    )

    # Auto-detection triggers
    assert resolve_prefer_cslib(None, domain="computer-science-verification") is True
    assert resolve_prefer_cslib(None, lake_manifest=cslib_manifest) is True
    assert resolve_prefer_cslib(None, base_import="Init, Cslib.Algorithms.Lean.TimeM") is True
    assert resolve_prefer_cslib(None, goal_statement="∀ x, Cslib.Algorithms.Lean.TimeM.pure x = x") is True
    assert resolve_prefer_cslib(None, failed_code="import Cslib\nby rfl") is True

    # Non-CSLib remains False
    assert resolve_prefer_cslib(None, domain="algebra", lake_manifest=plain_manifest, base_import="Init") is False
    assert module_hints_cslib("Cslib") is True
    assert module_hints_cslib("Mathlib.Data.Nat.Basic") is False
    assert source_hints_cslib("theorem foo : 1 + 1 = 2") is False


# ---------------------------------------------------------------------------
# 2. CSLib overlay discovery & LEAN_PATH assembly
# ---------------------------------------------------------------------------


def test_discover_cslib_overlay_layouts_and_ordering(tmp_path: Path):
    # Layout A: Lake consumer workspace
    ws = _make_lake_cslib_workspace(tmp_path / "consumer")
    ov = discover_cslib_overlay(ws, lean_toolchain=DEFAULT_LEAN_TOOLCHAIN)
    assert ov.has_cslib_olean is True
    assert ov.has_mathlib_olean is True
    assert ov.cslib_rev == SAMPLE_CSLIB_REV
    assert ov.mathlib_rev == SAMPLE_MATHLIB_REV
    assert ov.lean_toolchain == DEFAULT_LEAN_TOOLCHAIN
    # Ordering: workspace build lib -> cslib -> mathlib -> batteries
    assert ov.packages == ("cslib", "mathlib", "batteries")
    assert ov.lean_paths[0] == (ws / ".lake" / "build" / "lib" / "lean").resolve()
    assert ov.lean_paths[1] == (ws / ".lake" / "packages" / "cslib" / ".lake" / "build" / "lib" / "lean").resolve()

    # Layout B: Standalone cslib checkout
    standalone = tmp_path / "cslib_standalone"
    (standalone / ".lake" / "build" / "lib" / "lean").mkdir(parents=True)
    (standalone / ".lake" / "build" / "lib" / "lean" / "Cslib.olean").write_bytes(b"cslib")
    ov_sa = discover_cslib_overlay(standalone, require_toolchain_match=False)
    assert ov_sa.has_cslib_olean is True
    assert ov_sa.lean_paths == ((standalone / ".lake" / "build" / "lib" / "lean").resolve(),)

    # Layout C: Direct .olean lib directory
    direct = tmp_path / "direct_lib"
    (direct / "Cslib").mkdir(parents=True)
    (direct / "Cslib" / "Init.olean").write_bytes(b"cslib")
    ov_dir = discover_cslib_overlay(direct, require_toolchain_match=False)
    assert ov_dir.has_cslib_olean is True
    assert ov_dir.lean_paths == (direct.resolve(),)

    # Layout D: GigaLean pools root with multiple pools + .tmp_ staging dir
    pools_root = tmp_path / "cslib_pools"
    pools_root.mkdir()
    _make_lake_cslib_workspace(
        pools_root / ".tmp_staging__cslib_aaaaaaaaaaaa__0000000000",
        cslib_rev="aaaaaaaaaaaa0000000000000000000000000000",
    )
    _make_lake_cslib_workspace(
        pools_root / "v4.37.1__cslib_111111111111__aaaaaaaaaa",
        cslib_rev="1111111111110000000000000000000000000000",
    )
    wanted_pool = _make_lake_cslib_workspace(
        pools_root / f"v4.37.1__cslib_{SAMPLE_CSLIB_REV[:12]}__bbbbbbbbbb",
        cslib_rev=SAMPLE_CSLIB_REV,
    )
    ov_pool = discover_cslib_overlay(
        pools_root,
        lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
        cslib_rev=SAMPLE_CSLIB_REV[:12],
    )
    assert ov_pool.root == wanted_pool.resolve()
    assert ov_pool.cslib_rev == SAMPLE_CSLIB_REV


def test_discover_cslib_overlay_security_and_abi_checks(tmp_path: Path):
    # Toolchain mismatch rejected when require_toolchain_match=True
    ws_old = _make_lake_cslib_workspace(tmp_path / "old_tc", toolchain="leanprover/lean4:v4.28.0")
    with pytest.raises(ValueError, match="toolchain mismatch"):
        discover_cslib_overlay(ws_old, lean_toolchain=DEFAULT_LEAN_TOOLCHAIN, require_toolchain_match=True)
    ov_relaxed = discover_cslib_overlay(
        ws_old, lean_toolchain=DEFAULT_LEAN_TOOLCHAIN, require_toolchain_match=False
    )
    assert ov_relaxed.lean_toolchain == "leanprover/lean4:v4.28.0"

    # Revision mismatch rejected (including unknown rev when caller explicitly pins cslib_rev)
    ws_good = _make_lake_cslib_workspace(tmp_path / "good_ws")
    with pytest.raises(ValueError, match="revision mismatch"):
        discover_cslib_overlay(ws_good, cslib_rev="deadbeef0000")
    direct = tmp_path / "direct_no_rev"
    (direct / "Cslib").mkdir(parents=True)
    (direct / "Cslib" / "Init.olean").write_bytes(b"cslib")
    with pytest.raises(ValueError, match="revision mismatch"):
        discover_cslib_overlay(direct, cslib_rev="deadbeef0000", require_toolchain_match=False)

    # Path traversal in packagesDir rejected
    ws_escape = _make_lake_cslib_workspace(tmp_path / "escape_ws", packages_dir="../../etc")
    with pytest.raises(ValueError, match="escapes overlay root"):
        discover_cslib_overlay(ws_escape)

    # Dangling package symlink rejected
    ws_sym = _make_lake_cslib_workspace(tmp_path / "dangling_pkg")
    (ws_sym / ".lake" / "packages" / "broken_dep").symlink_to(tmp_path / "nonexistent_target")
    with pytest.raises(FileNotFoundError, match="dangling symlink"):
        discover_cslib_overlay(ws_sym)

    # Dangling .lake/build symlink inside package rejected
    ws_sym2 = _make_lake_cslib_workspace(tmp_path / "dangling_build")
    pkg_broken = ws_sym2 / ".lake" / "packages" / "aesop" / ".lake"
    pkg_broken.mkdir(parents=True)
    (pkg_broken / "build").symlink_to(tmp_path / "missing_build_dir")
    with pytest.raises(FileNotFoundError, match="dangling symlink"):
        discover_cslib_overlay(ws_sym2)


def test_build_lean_paths_with_cslib_priority_and_sysroot_last(tmp_path: Path):
    ws = _make_lake_cslib_workspace(tmp_path / "ws")
    ov = discover_cslib_overlay(ws)
    sysroot = tmp_path / "fake_sysroot"
    sysroot_lib = sysroot / "lib" / "lean"
    sysroot_lib.mkdir(parents=True)
    stored_dir = tmp_path / "stored"
    fixture_dir = tmp_path / "fixture"
    stored_dir.mkdir()
    fixture_dir.mkdir()

    # Even if caller puts sysroot_lib early and duplicates an overlay path,
    # result keeps local paths first, overlay paths next, sysroot_lib last!
    merged = build_lean_paths_with_cslib(
        [stored_dir, sysroot_lib, fixture_dir, ov.lean_paths[0]],
        ov,
        sysroot=sysroot,
        include_sysroot=True,
    )
    assert merged[0] == stored_dir
    assert merged[1] == fixture_dir
    assert merged[-1] == sysroot_lib
    resolved = [p.resolve() for p in merged]
    assert len(resolved) == len(set(resolved))
    assert ov.cslib_lib_dir in resolved


# ---------------------------------------------------------------------------
# 3. GigaLeanClient wire payloads & offline safety
# ---------------------------------------------------------------------------


def test_gigalean_client_cslib_wire_payloads_and_parsing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    manifest_file = tmp_path / "lake-manifest.json"
    manifest_file.write_text(json.dumps(_sample_cslib_manifest()), encoding="utf-8")

    captured: list[tuple[str, dict[str, Any]]] = []

    def _fake_mcp(self: GigaLeanClient, tool_name: str, arguments: dict[str, Any]):
        captured.append((tool_name, dict(arguments)))
        timing = GigaLeanTiming(wall_ms=1.5, server_db_ms=0.4, snapshot_id="snap-test-cslib")
        cslib_hit = {
            "name": "Cslib.Algorithms.Lean.TimeM.pure",
            "kind": "def",
            "repo": CSLIB_REPO,
            "path": "Cslib/Algorithms/Lean/TimeM.lean",
            "source_header": "def pure (a : α) : TimeM α := ⟨a, 0⟩",
            "is_private": False,
            "is_mathlib_core": False,
            "is_cslib_core": True,
            "is_foundation_core": True,
            "sorry_free": True,
            "trust_level": "verified_core",
        }
        if tool_name == "gigalean_type_search":
            return {"snapshot_id": "snap-test-cslib", "prefer_cslib": True, "hits": [cslib_hit]}, timing
        if tool_name == "gigalean_type_search_batch":
            return {
                "snapshot_id": "snap-test-cslib",
                "prefer_cslib": arguments.get("prefer_cslib", True),
                "merged_hits": [cslib_hit],
                "results": [{"query": arguments["queries"][0], "hits": [cslib_hit]}],
            }, timing
        if tool_name == "gigalean_hybrid_search":
            return {
                "snapshot_id": "snap-test-cslib",
                "prefer_cslib": True,
                "declarations": [cslib_hit],
                "directly_callable": [cslib_hit],
                "external_reference": [],
                "modules": [],
                "papers": [],
                "mathlib_core_count": 0,
                "cslib_core_count": 1,
            }, timing
        if tool_name == "gigalean_subgoal_retrieve":
            return {
                "snapshot_id": "snap-test-cslib",
                "prefer_cslib": True,
                "generated_queries": ["Cslib.Algorithms.Lean.TimeM.pure"],
                "directly_callable": [cslib_hit],
                "external_reference": [],
                "merged_hits": [cslib_hit],
                "mathlib_core_count": 0,
                "cslib_core_count": 1,
            }, timing
        raise AssertionError(f"unexpected tool {tool_name}")

    monkeypatch.setattr(GigaLeanClient, "_mcp", _fake_mcp)

    with GigaLeanClient(
        offline=False,
        domain="computer-science-verification",
        lake_manifest=manifest_file,
    ) as client:
        # 1. type_search: auto prefer_cslib omitted; lake_manifest transmitted as compact inline JSON
        r_ts = client.type_search('"TimeM"')
        assert r_ts.prefer_cslib is True
        assert len(r_ts.hits) == 1
        assert r_ts.hits[0].is_cslib_core is True
        assert r_ts.hits[0].is_foundation_core is True
        assert r_ts.hits[0].sorry_free is True
        tool, args = captured[-1]
        assert tool == "gigalean_type_search"
        assert "prefer_cslib" not in args
        assert args["domain"] == "computer-science-verification"
        assert args["lake_manifest"].startswith("{")
        assert str(tmp_path) not in args["lake_manifest"]

        # 2. type_search_batch: explicit prefer_cslib=False transmitted verbatim
        r_batch = client.type_search_batch(["TimeM"], prefer_cslib=False)
        assert len(r_batch.merged_hits) == 1
        tool, args = captured[-1]
        assert tool == "gigalean_type_search_batch"
        assert args["prefer_cslib"] is False
        assert args["lake_manifest"].startswith("{")

        # Empty queries returns immediately without RPC
        before_n = len(captured)
        r_empty = client.type_search_batch([])
        assert r_empty.merged_hits == ()
        assert len(captured) == before_n

        # 3. hybrid_search
        r_hyb = client.hybrid_search("TimeM monad", prefer_cslib=True)
        assert r_hyb.cslib_core_count == 1
        assert len(r_hyb.directly_callable) == 1
        tool, args = captured[-1]
        assert tool == "gigalean_hybrid_search"
        assert args["prefer_cslib"] is True

        # 4. subgoal_retrieve
        r_sub = client.subgoal_retrieve(
            goal_statement="∀ x, (TimeM.pure x).time = 0",
            diagnostic="unknown identifier TimeM.pure",
            failed_code="by simp [TimeM.pure]",
        )
        assert r_sub.cslib_core_count == 1
        assert r_sub.generated_queries == ("Cslib.Algorithms.Lean.TimeM.pure",)
        tool, args = captured[-1]
        assert tool == "gigalean_subgoal_retrieve"
        assert args["lake_manifest"].startswith("{")


def test_gigalean_client_offline_blocks_all_new_rpcs():
    with GigaLeanClient(offline=True) as client:
        assert client.type_search_batch([]).merged_hits == ()
        with pytest.raises(GigaLeanOfflineError):
            client.type_search_batch(["Nat.add_comm"])
        with pytest.raises(GigaLeanOfflineError):
            client.hybrid_search("TimeM")
        with pytest.raises(GigaLeanOfflineError):
            client.subgoal_retrieve(goal_statement="∀ n : Nat, n = n")


# ---------------------------------------------------------------------------
# 4. v10 P1 extraction + TieredPublicCatalog + VbmV9Controller
# ---------------------------------------------------------------------------


def test_v10_extract_missing_lemma_queries_cslib_and_held_isolation():
    # CSLib context auto-detected -> extracts Cslib.* names + CSLIB_SUBGOAL_HINTS
    qs = extract_missing_lemma_queries(
        goal_statement="∀ a : Nat, (Cslib.Algorithms.Lean.TimeM.pure a).time = 0",
        stuck_subgoal="⊢ (TimeM.bind m f).time = m.time + (f m.ret).time",
        failed_scripts=["(rw [Cslib.Algorithms.Lean.TimeM.tick_time])"],
        current_allowed=["Cslib.Algorithms.Lean.TimeM.pure"],
        held=["Cslib.Algorithms.Lean.TimeM.bind"],
        max_queries=12,
    )
    assert "Cslib.Algorithms.Lean.TimeM.tick_time" in qs
    assert "Cslib.Algorithms.Lean.TimeM.tick" in qs
    assert "Cslib.Algorithms.Lean.TimeM.pure" not in qs  # already allowed
    assert "Cslib.Algorithms.Lean.TimeM.bind" not in qs  # held

    # Explicit prefer_cslib=False suppresses CSLib hints
    qs_off = extract_missing_lemma_queries(
        goal_statement="∀ p q, IsBisimulation R → Bisimilar p q",
        domain="computer-science-verification",
        lake_manifest=_sample_cslib_manifest(),
        prefer_cslib=False,
    )
    assert all(not q.startswith("Cslib.") for q in qs_off)

    # Plain Nat/List goal has zero CSLib queries
    qs_plain = extract_missing_lemma_queries(
        goal_statement="∀ xs : List Nat, xs.reverse.reverse = xs",
    )
    assert all(not q.startswith("Cslib.") for q in qs_plain)


class _StubGigaLean:
    """Deterministic in-memory GigaLeanClient stub recording exact calls & kwargs."""

    def __init__(self, *, fail_subgoal: bool = False) -> None:
        self.pinned_snapshot_id = "snap-stub-1"
        self.domain = None
        self.prefer_cslib = None
        self.lake_manifest_json = None
        self.fail_subgoal = fail_subgoal
        self.type_search_calls: list[dict[str, Any]] = []
        self.hybrid_calls: list[dict[str, Any]] = []
        self.batch_calls: list[list[tuple[str, str]]] = []
        self.subgoal_calls: list[dict[str, Any]] = []

        class _Stats:
            def __init__(self) -> None:
                self.cache_hits = 0

            def record_cache_hit(self) -> None:
                self.cache_hits += 1

            def snapshot(self) -> dict[str, Any]:
                return {"rpc_count": 1, "cache_hits": self.cache_hits}

        self.stats = _Stats()

    def type_search(self, query: str, **kwargs: Any) -> GigaLeanSearchResult:
        self.type_search_calls.append({"query": query, **kwargs})
        hits = (
            GigaLeanHit(
                name="Cslib.LTS.Bisimilar",
                repo=CSLIB_REPO,
                source_header="def Bisimilar : Prop",
                is_cslib_core=True,
                is_foundation_core=True,
            ),
            GigaLeanHit(
                name="Cslib.LTS._private_aux",
                repo=CSLIB_REPO,
                is_private=True,
            ),
            GigaLeanHit(
                name="Cslib.LTS.HeldSecret",
                repo=CSLIB_REPO,
                is_cslib_core=True,
                is_foundation_core=True,
            ),
        )
        return GigaLeanSearchResult(
            query=query,
            snapshot_id=self.pinned_snapshot_id,
            hits=hits,
            timing=GigaLeanTiming(wall_ms=1.0, snapshot_id=self.pinned_snapshot_id),
            prefer_cslib=kwargs.get("prefer_cslib"),
        )

    def hybrid_search(self, query: str, **kwargs: Any) -> GigaLeanHybridSearchResult:
        self.hybrid_calls.append({"query": query, **kwargs})
        h = GigaLeanHit(
            name="Cslib.Automata.DA.FinAcc",
            repo=CSLIB_REPO,
            source_header="structure FinAcc",
            is_cslib_core=True,
            is_foundation_core=True,
        )
        return GigaLeanHybridSearchResult(
            query=query,
            snapshot_id=self.pinned_snapshot_id,
            declarations=(h,),
            directly_callable=(h,),
            external_reference=(),
            modules=(),
            papers=(),
            timing=GigaLeanTiming(wall_ms=1.0, snapshot_id=self.pinned_snapshot_id),
            prefer_cslib=True,
            cslib_core_count=1,
        )

    def get_decls_batch(
        self, items: list[tuple[str, str]], **kwargs: Any
    ) -> GigaLeanBatchResult:
        self.batch_calls.append(list(items))
        out = tuple(
            GigaLeanBatchItem(
                repo=r,
                qualified_name=qn,
                found=True,
                source_header=f"theorem {qn} : True",
            )
            for r, qn in items
        )
        return GigaLeanBatchResult(
            snapshot_id=self.pinned_snapshot_id,
            items=out,
            timing=GigaLeanTiming(wall_ms=1.0, snapshot_id=self.pinned_snapshot_id),
        )

    def subgoal_retrieve(self, **kwargs: Any) -> GigaLeanSubgoalRetrieveResult:
        self.subgoal_calls.append(dict(kwargs))
        if self.fail_subgoal:
            raise RuntimeError("transient backend error")
        direct = (
            GigaLeanHit(
                name="Cslib.Algorithms.Lean.TimeM.tick",
                repo=CSLIB_REPO,
                source_header="def tick : TimeM Unit",
                is_cslib_core=True,
                is_foundation_core=True,
            ),
            GigaLeanHit(
                name="Cslib.Algorithms.Lean.TimeM.held_lemma",
                repo=CSLIB_REPO,
                is_cslib_core=True,
                is_foundation_core=True,
            ),
            GigaLeanHit(
                name="Cslib.Algorithms.Lean.TimeM._priv",
                repo=CSLIB_REPO,
                is_private=True,
            ),
        )
        return GigaLeanSubgoalRetrieveResult(
            snapshot_id=self.pinned_snapshot_id,
            generated_queries=("Cslib.Algorithms.Lean.TimeM.tick",),
            directly_callable=direct,
            external_reference=(),
            merged_hits=direct,
            timing=GigaLeanTiming(wall_ms=1.0, snapshot_id=self.pinned_snapshot_id),
            prefer_cslib=True,
            cslib_core_count=2,
        )

    def close(self) -> None:
        pass


def test_catalog_cslib_routing_cache_isolation_and_single_rtt_subgoal(tmp_path: Path):
    stub = _StubGigaLean()
    manifest_file = tmp_path / "lake-manifest.json"
    manifest_file.write_text(json.dumps(_sample_cslib_manifest()), encoding="utf-8")

    local = [PublicEntry(name="Nat.add_zero", statement="∀ n, n + 0 = n")]
    cat = TieredPublicCatalog(
        local,
        mode="hybrid_live",
        gigalean=stub,  # type: ignore[arg-type]
        default_domain="computer-science-verification",
        lake_manifest=manifest_file,
    )

    # 1. discover_gigalean drops default "leanprover/lean4" repo lock when CSLib is active,
    #    and filters both held and private hits
    hits = cat.discover_gigalean(
        "Bisimilar",
        held=["Cslib.LTS.HeldSecret"],
    )
    assert [h.name for h in hits] == ["Cslib.LTS.Bisimilar"]
    assert hits[0].is_cslib_core is True
    assert stub.type_search_calls[-1]["repo"] is None
    assert stub.type_search_calls[-1]["domain"] == "computer-science-verification"
    assert stub.type_search_calls[-1]["lake_manifest"].startswith("{")

    # 2. Cache isolation: toggling prefer_cslib=False must NOT hit the previous cache entry
    cat.discover_gigalean("Bisimilar", prefer_cslib=False)
    assert len(stub.type_search_calls) == 2
    assert stub.type_search_calls[-1]["prefer_cslib"] is False
    assert stub.type_search_calls[-1]["repo"] == "leanprover/lean4"

    # 3. use_hybrid=True calls gigalean.hybrid_search
    hyb_hits = cat.discover_gigalean("FinAcc", use_hybrid=True)
    assert [h.name for h in hyb_hits] == ["Cslib.Automata.DA.FinAcc"]
    assert len(stub.hybrid_calls) == 1

    # 4. resolve_missing routes Cslib.* names to leanprover/cslib and leaves Nat.* on default_repo
    resolved = cat.resolve_missing(["Cslib.LTS.TraceEq", "Nat.mul_one"])
    assert stub.batch_calls[-1] == [
        (CSLIB_REPO, "Cslib.LTS.TraceEq"),
        ("leanprover/lean4", "Nat.mul_one"),
    ]
    by_name = {e.name: e for e in resolved}
    assert by_name["Cslib.LTS.TraceEq"].is_cslib_core is True
    assert by_name["Nat.mul_one"].is_cslib_core is False

    # 5. subgoal_retrieve is truly single-RTT (uses gigalean.subgoal_retrieve without extra get_decls_batch)
    batch_before = len(stub.batch_calls)
    sub_entries, nq = cat.subgoal_retrieve(
        "∀ a, (TimeM.pure a).time = 0",
        stuck_subgoal="⊢ (TimeM.tick).time = 1",
        held=["Cslib.Algorithms.Lean.TimeM.held_lemma"],
    )
    assert nq > 0
    assert len(stub.batch_calls) == batch_before  # zero redundant batch RPCs!
    assert len(stub.subgoal_calls) == 1
    assert stub.subgoal_calls[0]["lake_manifest"].startswith("{")
    sub_names = {e.name for e in sub_entries}
    assert "Cslib.Algorithms.Lean.TimeM.tick" in sub_names
    assert "Cslib.Algorithms.Lean.TimeM.held_lemma" not in sub_names
    assert "Cslib.Algorithms.Lean.TimeM._priv" not in sub_names

    # 6. Circuit breaker records 1 failure per failed subgoal_retrieve call
    flaky = _StubGigaLean(fail_subgoal=True)
    cat_flaky = TieredPublicCatalog(
        local,
        mode="hybrid_live",
        gigalean=flaky,  # type: ignore[arg-type]
        remote_failure_threshold=2,
    )
    cat_flaky.subgoal_retrieve("∀ n, n + 0 = n", prefer_cslib=True)
    assert cat_flaky.remote_circuit_open is False
    cat_flaky.subgoal_retrieve("∀ n, n + 0 = n", prefer_cslib=True)
    assert cat_flaky.remote_circuit_open is True


def test_pool_controller_and_turbo_lean_overlay_wiring(tmp_path: Path):
    ws = _make_lake_cslib_workspace(tmp_path / "ws")
    bin_dir = _make_stub_daemon_binaries(tmp_path / "bin")
    sysroot = tmp_path / "leanprover--lean4---v4.37.1"
    (sysroot / "lib" / "lean").mkdir(parents=True)
    (sysroot / "lib" / "lean" / "Init.olean").write_bytes(b"fake-init-olean")

    # Factory wires overlay, merges lean_paths, and computes manifest_sha256 deterministically
    pool = VbmLeanVerifierPool.with_cslib_overlay(
        elab_mod="Cslib.Algorithms.Lean.TimeM",
        kernel_base_mods=["Init"],
        cslib_overlay_dir=ws,
        bin_dir=bin_dir,
        sysroot=sysroot,
    )
    assert pool.cslib_overlay is not None
    assert pool.cslib_overlay.has_cslib_olean is True
    assert len(pool.manifest_sha256) == 64
    assert pool.cslib_overlay.cslib_lib_dir in [p.resolve() for p in pool.lean_paths]
    assert pool.lean_paths[-1] == sysroot / "lib" / "lean"

    # Passing a mismatched CslibOverlay directly fails closed
    bad_overlay = CslibOverlay(
        root=ws.resolve(),
        lean_paths=pool.cslib_overlay.lean_paths,
        cslib_lib_dir=pool.cslib_overlay.cslib_lib_dir,
        has_cslib_olean=True,
        has_mathlib_olean=True,
        lean_toolchain="leanprover/lean4:v4.28.0",
    )
    with pytest.raises(ValueError, match="toolchain mismatch"):
        VbmLeanVerifierPool(
            elab_mod="Init",
            kernel_base_mods=["Init"],
            manifest_sha256=pool.manifest_sha256,
            lean_paths=[sysroot / "lib" / "lean"],
            bin_dir=bin_dir,
            sysroot=sysroot,
            cslib_overlay=bad_overlay,
            require_cslib_toolchain_match=True,
        )

    # Controller auto-inherits lake-manifest.json from pool.cslib_overlay and reflects status
    stub = _StubGigaLean()
    cat = TieredPublicCatalog([], mode="hybrid_live", gigalean=stub)  # type: ignore[arg-type]
    store = IncrementalVbmStore(tmp_path / "vbm.db", stored_dir=tmp_path / "stored")
    ctrl = VbmV9Controller(pool=pool, store=store, catalog=cat, prefer_cslib=True)
    assert ctrl.lake_manifest_json is not None and ctrl.lake_manifest_json.startswith("{")
    st = ctrl.status()
    assert st.cslib_overlay_ready is True
    assert st.cslib_rev == SAMPLE_CSLIB_REV
    assert st.prefer_cslib is True

    _, l1 = ctrl.discover_public("Bisimilar", held=["Cslib.LTS.HeldSecret"])
    assert [h.name for h in l1] == ["Cslib.LTS.Bisimilar"]
    assert stub.type_search_calls[-1]["prefer_cslib"] is True
    assert stub.type_search_calls[-1]["lake_manifest"] == ctrl.lake_manifest_json

    # TurboLeanGate LEAN_PATH merging
    gate = TurboLeanGate(binary="/nonexistent/turbo-lean", cslib_overlay=pool.cslib_overlay)
    env_merged = gate._merge_lean_path_env(lean_paths=[tmp_path / "extra_lp"])
    assert env_merged is not None and "LEAN_PATH" in env_merged
    parts = env_merged["LEAN_PATH"].split(os.pathsep)
    assert parts[0] == str(tmp_path / "extra_lp")
    assert str(pool.cslib_overlay.cslib_lib_dir) in parts
    store.close()


# ---------------------------------------------------------------------------
# 5. CLI tests
# ---------------------------------------------------------------------------


def test_cli_cslib_overlay_status_and_gigalean_subcommands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    ws = _make_lake_cslib_workspace(tmp_path / "ws")

    # cslib-overlay command
    rc = vbm_cli.main(["cslib-overlay", str(ws)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["has_cslib_olean"] is True
    assert out["cslib_rev"] == SAMPLE_CSLIB_REV
    assert str(ws / ".lake" / "packages" / "cslib" / ".lake" / "build" / "lib" / "lean") in out["lean_path_env"]

    # status command picks up VBM_CSLIB_OVERLAY_DIR
    monkeypatch.setenv("VBM_CSLIB_OVERLAY_DIR", str(ws))
    rc_st = vbm_cli.main(["status"])
    assert rc_st == 0
    st = json.loads(capsys.readouterr().out)
    assert st["cslib_overlay"]["ready"] is True
    assert st["cslib_overlay"]["cslib_rev"] == SAMPLE_CSLIB_REV

    # gigalean-search / gigalean-hybrid / gigalean-subgoal forward CLI flags
    stub = _StubGigaLean()

    class _PatchedClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> _StubGigaLean:
            return stub

        def __exit__(self, *exc: Any) -> None:
            pass

    monkeypatch.setattr(vbm_cli, "GigaLeanClient", _PatchedClient)
    manifest_file = ws / "lake-manifest.json"

    assert (
        vbm_cli.main(
            [
                "gigalean-search",
                "--prefer-cslib",
                "true",
                "Bisimilar",
                "--domain",
                "computer-science-verification",
                "--lake-manifest",
                str(manifest_file),
            ]
        )
        == 0
    )
    search_out = json.loads(capsys.readouterr().out)
    assert stub.type_search_calls[-1]["query"] == "Bisimilar"
    assert stub.type_search_calls[-1]["prefer_cslib"] is True
    assert stub.type_search_calls[-1]["domain"] == "computer-science-verification"
    assert stub.type_search_calls[-1]["lake_manifest"] == str(manifest_file)
    assert search_out["hits"][0]["is_cslib_core"] is True

    assert (
        vbm_cli.main(
            [
                "gigalean-hybrid",
                "--prefer-cslib",
                "false",
                "FinAcc",
                "--lake-manifest",
                str(manifest_file),
            ]
        )
        == 0
    )
    hyb_out = json.loads(capsys.readouterr().out)
    assert stub.hybrid_calls[-1]["query"] == "FinAcc"
    assert stub.hybrid_calls[-1]["prefer_cslib"] is False
    assert hyb_out["cslib_core_count"] == 1

    assert (
        vbm_cli.main(
            [
                "gigalean-subgoal",
                "--goal",
                "∀ x, (TimeM.pure x).time = 0",
                "--diagnostic",
                "unknown identifier",
                "--prefer-cslib",
                "auto",
                "--lake-manifest",
                str(manifest_file),
            ]
        )
        == 0
    )
    sub_out = json.loads(capsys.readouterr().out)
    assert stub.subgoal_calls[-1]["prefer_cslib"] is None
    assert sub_out["cslib_core_count"] == 2


# ---------------------------------------------------------------------------
# 5b. Adversarial review regression tests (all blocking + hardening checks)
# ---------------------------------------------------------------------------


def test_adversarial_regressions_overlay_symlinks_toolchain_and_nan(tmp_path: Path):
    # 1. serialize_lake_manifest rejects NaN/Infinity (allow_nan=False)
    with pytest.raises(ValueError):
        serialize_lake_manifest({"packages": [], "bad": float("nan")})

    # 2. Dangling .lake/packages symlink pointing INSIDE overlay root must be caught
    ws_in_sym = tmp_path / "dangling_inside"
    (ws_in_sym / "lean-toolchain").parent.mkdir(parents=True)
    (ws_in_sym / "lean-toolchain").write_text(f"{DEFAULT_LEAN_TOOLCHAIN}\n", encoding="utf-8")
    (ws_in_sym / ".lake" / "build" / "lib" / "lean").mkdir(parents=True)
    (ws_in_sym / ".lake" / "build" / "lib" / "lean" / "Cslib.olean").write_bytes(b"cslib")
    (ws_in_sym / ".lake" / "packages").symlink_to(ws_in_sym / ".lake" / "nonexistent_pkgs")
    with pytest.raises(FileNotFoundError, match="dangling symlink"):
        discover_cslib_overlay(ws_in_sym, lean_toolchain=DEFAULT_LEAN_TOOLCHAIN)

    # 3. Dangling .lake/build/lib/lean symlink inside a package must be caught
    ws_deep_sym = _make_lake_cslib_workspace(tmp_path / "dangling_deep")
    deep_lib = ws_deep_sym / ".lake" / "packages" / "aesop" / ".lake" / "build" / "lib"
    deep_lib.mkdir(parents=True)
    (deep_lib / "lean").symlink_to(tmp_path / "missing_lean_lib")
    with pytest.raises(FileNotFoundError, match="dangling symlink"):
        discover_cslib_overlay(ws_deep_sym, lean_toolchain=DEFAULT_LEAN_TOOLCHAIN)

    # 4. require_toolchain_match=True fails CLOSED when lean-toolchain is missing (None)
    direct_no_tc = tmp_path / "direct_no_tc"
    (direct_no_tc / "Cslib").mkdir(parents=True)
    (direct_no_tc / "Cslib" / "Init.olean").write_bytes(b"cslib")
    with pytest.raises(ValueError, match="toolchain mismatch"):
        discover_cslib_overlay(
            direct_no_tc, lean_toolchain=DEFAULT_LEAN_TOOLCHAIN, require_toolchain_match=True
        )
    ov_no_tc = discover_cslib_overlay(
        direct_no_tc, lean_toolchain=DEFAULT_LEAN_TOOLCHAIN, require_toolchain_match=False
    )
    assert ov_no_tc.lean_toolchain is None

    # VbmLeanVerifierPool also rejects missing lean_toolchain when require_cslib_toolchain_match=True
    bin_dir = _make_stub_daemon_binaries(tmp_path / "bin_tc")
    sysroot = tmp_path / "leanprover--lean4---v4.37.1"
    (sysroot / "lib" / "lean").mkdir(parents=True)
    with pytest.raises(ValueError, match="toolchain mismatch"):
        VbmLeanVerifierPool(
            elab_mod="Init",
            kernel_base_mods=["Init"],
            manifest_sha256="0" * 64,
            lean_paths=[sysroot / "lib" / "lean"],
            bin_dir=bin_dir,
            sysroot=sysroot,
            cslib_overlay=ov_no_tc,
            require_cslib_toolchain_match=True,
        )


def test_adversarial_regressions_multi_import_and_word_boundary():
    # Comma-separated base_import must emit one `import <Mod>` line per module and drop bare Init
    snip = statement_to_theorem_snippet(
        "∀ n : Nat, n = n",
        ident="demo_thm",
        import_header="Init, Cslib.Algorithms.Lean.TimeM, Cslib.LTS, Cslib.LTS",
    )
    lines = [ln for ln in snip.splitlines() if ln.strip()]
    assert lines[0] == "import Cslib.Algorithms.Lean.TimeM"
    assert lines[1] == "import Cslib.LTS"
    assert lines[2].startswith("theorem demo_thm")
    assert "import Init" not in snip

    # Word-boundary matching: "SUCCESS" / "ACCESS" must NOT trigger "CCS" hints
    qs = extract_missing_lemma_queries(
        goal_statement="∀ x, SUCCESS x = ACCESS x",
        domain="computer-science-verification",
        prefer_cslib=True,
    )
    assert all(not q.startswith("Cslib.CCS") for q in qs)
    qs_ccs = extract_missing_lemma_queries(
        goal_statement="∀ p : CCS.Process, p = p",
        domain="computer-science-verification",
        prefer_cslib=True,
    )
    assert "Cslib.CCS.Process" in qs_ccs


def test_adversarial_regressions_catalog_cache_subgoal_and_stale_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    stub = _StubGigaLean()
    local = [
        PublicEntry(name="Cslib.Algorithms.Lean.TimeM.pure", statement="def pure"),
        PublicEntry(name="Cslib.Algorithms.Lean.TimeM.bind", statement="def bind"),
        PublicEntry(name="Cslib.Algorithms.Lean.TimeM.tick", statement="def tick"),
    ]
    cat = TieredPublicCatalog(
        local,
        mode="hybrid_live",
        gigalean=stub,  # type: ignore[arg-type]
        default_repo="org/custom-repo",
        default_domain="computer-science-verification",
    )

    # 1. Cache key isolates prefer_mathlib and limit
    cat.discover_gigalean("Bisimilar", prefer_mathlib=False, limit=1)
    cat.discover_gigalean("Bisimilar", prefer_mathlib=True, limit=1)
    cat.discover_gigalean("Bisimilar", prefer_mathlib=True, limit=6)
    assert len(stub.type_search_calls) == 3

    # Identical call hits cache
    cat.discover_gigalean("Bisimilar", prefer_mathlib=True, limit=6)
    assert len(stub.type_search_calls) == 3
    assert stub.stats.cache_hits == 1

    # 2. Snapshot drift during discover_gigalean fails closed with StaleSnapshotError
    def _drifted_type_search(query: str, **kwargs: Any) -> GigaLeanSearchResult:
        return GigaLeanSearchResult(
            query=query,
            snapshot_id="snap-drifted-999",
            hits=(),
            timing=GigaLeanTiming(wall_ms=1.0, snapshot_id="snap-drifted-999"),
        )

    monkeypatch.setattr(stub, "type_search", _drifted_type_search)
    with pytest.raises(StaleSnapshotError):
        cat.discover_gigalean("NewQueryAfterDrift", limit=4)

    # 3. subgoal_retrieve: max_queries=0 makes ZERO remote RPCs
    before_sub = len(stub.subgoal_calls)
    res_zero, nq_zero = cat.subgoal_retrieve(
        "∀ a, (TimeM.pure a).time = 0", max_queries=0, prefer_cslib=True
    )
    assert res_zero == [] and nq_zero == 0
    assert len(stub.subgoal_calls) == before_sub

    # 4. subgoal_retrieve: when all extracted queries are already in L0, do NOT re-send them on wire;
    #    also preserve custom default_repo even when cslib_active=True
    cat.subgoal_retrieve(
        "∀ a, (TimeM.pure a).time = 0",
        prefer_cslib=True,
        max_queries=3,
    )
    assert len(stub.subgoal_calls) == before_sub + 1
    assert stub.subgoal_calls[-1]["queries"] is None
    assert stub.subgoal_calls[-1]["repo"] == "org/custom-repo"

    # 5. GigaLeanClient type_search_batch filters private hits in per-query results & propagates StaleSnapshotError
    def _fake_batch_mcp(self: GigaLeanClient, tool_name: str, arguments: dict[str, Any]):
        if arguments.get("snapshot_id") == "snap-stale":
            raise StaleSnapshotError("stale_snapshot")
        timing = GigaLeanTiming(wall_ms=1.0, snapshot_id="snap-1")
        return {
            "snapshot_id": "snap-1",
            "merged_hits": [
                {"name": "Cslib.Foo", "repo": CSLIB_REPO, "is_cslib_core": True, "is_private": False},
                {"name": "Cslib._priv", "repo": CSLIB_REPO, "is_cslib_core": True, "is_private": True},
            ],
            "results": [
                {
                    "query": "Cslib",
                    "hits": [
                        {"name": "Cslib.Foo", "is_private": False},
                        {"name": "Cslib._priv", "is_private": True},
                    ],
                }
            ],
        }, timing

    monkeypatch.setattr(GigaLeanClient, "_mcp", _fake_batch_mcp)
    with GigaLeanClient(offline=False) as gl:
        bres = gl.type_search_batch(["Cslib"], exclude_private=True)
        assert [h.name for h in bres.merged_hits] == ["Cslib.Foo"]
        # is_foundation_core omitted -> defaults safely to is_mathlib_core (False), not is_cslib_core
        assert bres.merged_hits[0].is_foundation_core is False
        assert [h["name"] for h in bres.results[0]["hits"]] == ["Cslib.Foo"]

        with pytest.raises(StaleSnapshotError):
            gl.type_search_batch(["Cslib"], snapshot_id="snap-stale")
        with pytest.raises(StaleSnapshotError):
            gl.hybrid_search("Cslib", snapshot_id="snap-stale")
        with pytest.raises(StaleSnapshotError):
            gl.subgoal_retrieve(goal_statement="x", snapshot_id="snap-stale")

    # 6. Controller tolerates corrupt overlay lake-manifest.json and reports cslib_overlay_ready=False
    #    when overlay was NOT wired onto pool.lean_paths
    ws_corrupt = _make_lake_cslib_workspace(tmp_path / "ws_corrupt")
    (ws_corrupt / "lake-manifest.json").write_text("{corrupt json", encoding="utf-8")
    bin_dir = _make_stub_daemon_binaries(tmp_path / "bin_ctrl")
    sysroot = tmp_path / "leanprover--lean4---v4.37.1"
    (sysroot / "lib" / "lean").mkdir(parents=True)
    unwired_pool = VbmLeanVerifierPool(
        elab_mod="Init",
        kernel_base_mods=["Init"],
        manifest_sha256="0" * 64,
        lean_paths=[sysroot / "lib" / "lean"],
        bin_dir=bin_dir,
        sysroot=sysroot,
    )
    store = IncrementalVbmStore(tmp_path / "ctrl_corrupt.db", stored_dir=tmp_path / "ctrl_stored")
    ctrl = VbmV9Controller(
        pool=unwired_pool,
        store=store,
        catalog=TieredPublicCatalog([], mode="sealed_offline"),
        cslib_overlay_dir=ws_corrupt,
    )
    assert ctrl.lake_manifest_json is None
    assert ctrl.status().cslib_overlay_ready is False
    store.close()


# ---------------------------------------------------------------------------
# 6. Optional Live Native Lean 4.37.1 CSLib Overlay E2E Verification
# ---------------------------------------------------------------------------

_CSLIB_DEMOS_DIR = REPO_ROOT / "cslib_demos"
_CSLIB_DEMOS_BUILT = (
    _CSLIB_DEMOS_DIR
    / ".lake"
    / "packages"
    / "cslib"
    / ".lake"
    / "build"
    / "lib"
    / "lean"
    / "Cslib"
    / "Algorithms"
    / "Lean"
    / "TimeM.olean"
).is_file()


def _native_bins_ready() -> bool:
    bdir = resolve_bin_dir()
    sysroot = resolve_sysroot()
    return (
        (sysroot / "lib" / "lean" / "Init.olean").is_file()
        and all(
            (bdir / name).is_file()
            for name in ("vbm-probe-daemon", "vbm-audit-daemon", "vbm-recheck")
        )
    )


@pytest.mark.skipif(
    not (_CSLIB_DEMOS_BUILT and _native_bins_ready()),
    reason="requires built cslib_demos CSLib .oleans and Lean 4.37.1 vbm daemons",
)
def test_live_native_lean_4371_cslib_overlay_prove_emit_and_recheck(tmp_path: Path):
    """End-to-end T0 verification against real CSLib .oleans on native Lean 4.37.1 daemons."""
    import subprocess

    stored_dir = tmp_path / "stored"
    fixture_dir = tmp_path / "fixture"
    stored_dir.mkdir()
    fixture_dir.mkdir()

    sysroot = resolve_sysroot()
    overlay = discover_cslib_overlay(_CSLIB_DEMOS_DIR)
    compile_paths = build_lean_paths_with_cslib(
        [fixture_dir], overlay, sysroot=sysroot, include_sysroot=True
    )
    target_lean = fixture_dir / "CslibTarget.lean"
    target_lean.write_text(
        "import Cslib.Algorithms.Lean.TimeM\n"
        "theorem cslib_timeM_pure_zero_target (a : Nat) :\n"
        "    (Cslib.Algorithms.Lean.TimeM.pure a : Cslib.Algorithms.Lean.TimeM Nat Nat).time = 0 := by\n"
        "  rfl\n",
        encoding="utf-8",
    )
    compile_env = {
        **os.environ,
        "LEAN_SYSROOT": str(sysroot),
        "LEAN_PATH": ":".join(str(p) for p in compile_paths),
    }
    proc = subprocess.run(
        [
            str(sysroot / "bin" / "lean"),
            "-R",
            str(fixture_dir),
            "-o",
            str(fixture_dir / "CslibTarget.olean"),
            str(target_lean),
        ],
        cwd=fixture_dir,
        env=compile_env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout

    store = IncrementalVbmStore(tmp_path / "vbm_cslib.db", stored_dir=stored_dir)
    pool = VbmLeanVerifierPool.with_cslib_overlay(
        elab_mod="CslibTarget",
        kernel_base_mods=["Cslib.Algorithms.Lean.TimeM"],
        cslib_overlay_dir=_CSLIB_DEMOS_DIR,
        lean_paths=[stored_dir, fixture_dir],
        lean_commit=LEAN_COMMIT,
    )
    try:
        p_health, a_health = pool.health_check()
        assert p_health.ok and a_health.ok
        assert pool.probe_daemon.pid != pool.audit_daemon.pid
        assert a_health.base_const_count > 100_000

        outcome = execute_trial_local_path(
            pool,
            store,
            raw="cslib_timeM_pure_zero_target",
            ident="cslib_timeM_pure_zero_e2e",
            family_id="cslib_e2e",
            slot=0,
            statement="∀ (a : Nat), (Cslib.Algorithms.Lean.TimeM.pure a : Cslib.Algorithms.Lean.TimeM Nat Nat).time = 0",
            base_import="Cslib.Algorithms.Lean.TimeM",
            visible_names=[],
            held=[],
            allowed_public=[],
            candidate_scripts=["(intro a; rfl)"],
            include_quick_tactics=True,
            verify_disk_readback=True,
        )
        assert outcome.ok is True, outcome.error
        assert outcome.block is not None
        assert outcome.block.axioms == ()
        assert Path(outcome.block.olean_path).is_file()

        # Offline fresh-process vbm-recheck against CSLib overlay
        ctrl = VbmV9Controller(
            pool=pool,
            store=store,
            catalog=TieredPublicCatalog([], mode="sealed_offline"),
            prefer_cslib=True,
        )
        recheck = ctrl.offline_recheck(family_id="cslib_e2e")
        assert recheck.get("ok") is True, recheck
        assert ctrl.status(family_id="cslib_e2e").cslib_overlay_ready is True
    finally:
        pool.close()
        store.close()
