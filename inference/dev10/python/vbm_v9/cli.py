"""Standard CLI for VBM v9 (Tracks A + B + C).

Usage:
  vbm-v9 status
  vbm-v9 serving-args /path/to/RLM-27B [--profile spark_fp8_per_channel]
  vbm-v9 gigalean-health
  vbm-v9 gigalean-lookup Nat.add_comm List.map_append
  vbm-v9 gigalean-search '"Nat.add_comm"' --repo leanprover/lean4
  python3 -m vbm_v9.cli status
"""

from __future__ import annotations

import argparse
import json
import sys

from .gigalean_client import GigaLeanClient
from .protocol import LEAN_COMMIT, RELEASE_VERSION, resolve_bin_dir, resolve_sysroot
from .serving import DEFAULT_SPARK_PROFILE, SERVING_PROFILES, get_serving_profile
from .turbo_lean import TurboLeanGate, statement_to_theorem_snippet


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vbm-v9", description=f"VBM v{RELEASE_VERSION} standard CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show standard v9 toolchain, binary paths, and default serving profile")

    p_srv = sub.add_parser("serving-args", help="Print standard vLLM CLI arguments for DGX Spark GB10")
    p_srv.add_argument("model_path", help="Local HF snapshot directory")
    p_srv.add_argument("--profile", default=DEFAULT_SPARK_PROFILE, choices=sorted(SERVING_PROFILES))
    p_srv.add_argument("--port", type=int, default=8000)
    p_srv.add_argument("--vllm-bin", default="vllm")

    sub.add_parser("gigalean-health", help="Check live api.gigalean.org health, snapshot_id, and Server-Timing")

    p_lk = sub.add_parser("gigalean-lookup", help="Batch-resolve qualified Lean names on api.gigalean.org")
    p_lk.add_argument("names", nargs="+", help="Qualified Lean declaration names")
    p_lk.add_argument("--repo", default="leanprover/lean4")

    p_qs = sub.add_parser("gigalean-search", help="Run gigalean_type_search with exclude_private=True")
    p_qs.add_argument("query", help="Type search query")
    p_qs.add_argument("--repo", default=None)
    p_qs.add_argument("--limit", type=int, default=6)

    p_as = sub.add_parser("audit-spec", help="Run turbo-lean anti-vacuity spec audit on a file or Lean statement")
    p_as.add_argument("target", help="Path to .lean file or Lean proposition/theorem string")
    p_as.add_argument("--ident", default="vbm_goal")
    p_as.add_argument("--policy", default="default")

    p_fl = sub.add_parser("falsify", help="Run turbo-lean kernel-certified counterexample search on a file or statement")
    p_fl.add_argument("target", help="Path to .lean file or Lean proposition/theorem string")
    p_fl.add_argument("--ident", default="vbm_goal")
    p_fl.add_argument("--budget-ms", type=int, default=3000)

    args = parser.parse_args(argv)

    if args.cmd == "status":
        sysroot = resolve_sysroot()
        bin_dir = resolve_bin_dir()
        prof = get_serving_profile(DEFAULT_SPARK_PROFILE)
        gate = TurboLeanGate()
        tl_avail = gate.available()
        out = {
            "release": f"v{RELEASE_VERSION}",
            "lean_commit": LEAN_COMMIT,
            "sysroot": str(sysroot),
            "bin_dir": str(bin_dir),
            "binaries_present": {
                name: (bin_dir / name).is_file()
                for name in ("vbm-probe-daemon", "vbm-audit-daemon", "vbm-recheck")
            },
            "turbo_lean": {
                "available": tl_avail,
                "version": gate.version() if tl_avail else "",
                "bwrap": gate.has_bwrap() if tl_avail else False,
                "binary": gate.binary,
            },
            "default_spark_profile": prof.name,
            "default_spark_profile_sha256": prof.profile_sha256(),
            "gigalean_endpoint": "https://api.gigalean.org/mcp/v1",
        }
        print(json.dumps(out, indent=2))
        return 0

    if args.cmd == "serving-args":
        prof = get_serving_profile(args.profile)
        cmd = prof.vllm_args(args.model_path, port=args.port, vllm_bin=args.vllm_bin)
        print(json.dumps({"profile": prof.name, "profile_sha256": prof.profile_sha256(), "argv": cmd}, indent=2))
        return 0

    if args.cmd == "gigalean-health":
        with GigaLeanClient() as client:
            h = client.health()
            print(
                json.dumps(
                    {
                        "ok": h.ok,
                        "version": h.version,
                        "engine": h.engine,
                        "snapshot_id": h.snapshot_id,
                        "wall_ms": h.timing.wall_ms,
                        "server_total_ms": h.timing.server_total_ms,
                    },
                    indent=2,
                )
            )
        return 0

    if args.cmd == "gigalean-lookup":
        with GigaLeanClient() as client:
            res = client.get_decls_batch([(args.repo, n) for n in args.names], exclude_private=True)
            print(
                json.dumps(
                    {
                        "snapshot_id": res.snapshot_id,
                        "wall_ms": res.timing.wall_ms,
                        "server_db_ms": res.timing.server_db_ms,
                        "items": [
                            {
                                "qualified_name": it.qualified_name,
                                "found": it.found,
                                "path": it.path,
                                "head_sha": it.head_sha,
                                "source_header": it.source_header,
                            }
                            for it in res.items
                        ],
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        return 0

    if args.cmd == "gigalean-search":
        with GigaLeanClient() as client:
            res = client.type_search(args.query, repo=args.repo, exclude_private=True, limit=args.limit)
            print(
                json.dumps(
                    {
                        "snapshot_id": res.snapshot_id,
                        "wall_ms": res.timing.wall_ms,
                        "server_db_ms": res.timing.server_db_ms,
                        "decl_count": res.decl_count,
                        "hits": [
                            {
                                "name": h.name,
                                "kind": h.kind,
                                "path": h.path,
                                "source_header": h.source_header,
                            }
                            for h in res.hits
                        ],
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        return 0

    if args.cmd == "audit-spec":
        import os

        gate = TurboLeanGate()
        src = args.target if os.path.exists(args.target) else statement_to_theorem_snippet(args.target, ident=args.ident)
        res = gate.audit_spec(src, policy=args.policy)
        print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
        return 0 if (res.ok and not res.vacuous) else 1

    if args.cmd == "falsify":
        import os

        gate = TurboLeanGate()
        src = args.target if os.path.exists(args.target) else statement_to_theorem_snippet(args.target, ident=args.ident)
        res = gate.falsify(src, budget_ms=args.budget_ms)
        print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
        return 1 if res.falsified else 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
