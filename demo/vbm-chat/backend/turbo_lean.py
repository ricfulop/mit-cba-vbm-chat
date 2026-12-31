"""Backend adapter for turbo-lean anti-narrowing, falsification, and quarantine receipts."""

from __future__ import annotations

import asyncio
from functools import lru_cache
import os
from typing import Any

from vbm_v9.spec_alignment import audit_statement_alignment
from vbm_v9.turbo_lean import DEFAULT_LEAN_TOOLCHAIN, TurboLeanGate


@lru_cache(maxsize=1)
def get_turbo_lean_gate() -> TurboLeanGate:
    return TurboLeanGate(toolchain=DEFAULT_LEAN_TOOLCHAIN)


def turbo_lean_health_fields() -> dict[str, Any]:
    gate = get_turbo_lean_gate()
    avail = gate.available()
    return {
        "turbo_lean_available": avail,
        "turbo_lean_version": gate.version() if avail else "",
        "turbo_lean_bwrap": gate.has_bwrap() if avail else False,
    }


def promotion_spec_check(lean_code: str, *, reject_trivial: bool = False) -> tuple[bool, str]:
    """Run deterministic statement-alignment + fast (~12 ms) turbo-lean audit-spec gate before promotion.

    Rejects vacuous preconditions (e.g. ``h : n < 0``) both via deterministic static
    statement-alignment analysis (always available, even without ``turbo-lean``) and
    via ``turbo-lean audit-spec`` when installed. Set ``reject_trivial=True`` to also
    block simple tautological helper statements. Disable via
    ``VBM_TURBO_LEAN_PROMOTION_AUDIT=0``.
    """
    if (os.environ.get("VBM_TURBO_LEAN_PROMOTION_AUDIT") or "1").strip().lower() in {"0", "false", "no", "off"}:
        return True, ""
    align = audit_statement_alignment(lean_code)
    for finding in align.findings:
        code = str(finding.get("code") or "")
        if code == "vacuous_hypothesis":
            return False, str(finding.get("message") or "statement alignment flagged vacuous precondition")
        if reject_trivial and code == "trivial_conclusion":
            return False, str(finding.get("message") or "statement alignment flagged trivial conclusion")
    gate = get_turbo_lean_gate()
    if not gate.available():
        return True, ""
    res = gate.audit_spec(lean_code, require_nonempty=False, timeout_s=10.0)
    if res.vacuous:
        return False, "turbo-lean audit-spec flagged vacuous precondition"
    if reject_trivial and res.trivial_count > 0:
        return False, f"turbo-lean audit-spec flagged {res.trivial_count} trivial/tautological spec(s)"
    return True, ""


def run_turbo_lean_audit_sync(
    lean_code: str,
    *,
    informal_statement: str | None = None,
    include_spec_card: bool = True,
    run_falsify: bool = False,
    run_quarantine: bool = False,
    falsify_budget_ms: int = 3000,
) -> dict[str, Any]:
    """Synchronous runner for ``POST /api/turbo-lean/audit``."""
    gate = get_turbo_lean_gate()
    avail = gate.available()
    ver = gate.version() if avail else ""
    bwrap = gate.has_bwrap() if avail else False

    if not avail:
        align = audit_statement_alignment(lean_code, informal_statement=informal_statement)
        return {
            "available": False,
            "ok": False,
            "toolchain": DEFAULT_LEAN_TOOLCHAIN,
            "turbo_lean_version": "",
            "bwrap": False,
            "audit_spec": None,
            "spec_card": None,
            "statement_alignment": align.to_dict(),
            "falsify": None,
            "quarantine": None,
            "error": "turbo-lean binary is not installed on this host",
        }

    card_out = gate.spec_card(lean_code, timeout_s=15.0) if include_spec_card else None
    card_raw = card_out.raw if (card_out and card_out.raw) else (card_out.to_dict() if card_out else None)
    align = audit_statement_alignment(
        lean_code,
        informal_statement=informal_statement,
        spec_card=card_raw,
    )

    if run_quarantine:
        signing_key = (os.environ.get("TURBO_LEAN_RECEIPT_SIGNING_KEY") or "").strip() or None
        verify_pubkey = (os.environ.get("TURBO_LEAN_RECEIPT_VERIFY_PUBKEY") or "").strip() or None
        q = gate.quarantine_verify_snippet(
            lean_code,
            mode="untrusted",
            require_sandbox=False,
            run_falsify=run_falsify,
            signing_key=signing_key,
            verify_pubkey=verify_pubkey,
            timeout_s=60.0,
        )
        return {
            "available": True,
            "ok": q.passed,
            "toolchain": q.toolchain,
            "turbo_lean_version": q.turbo_lean_version,
            "bwrap": bwrap,
            "audit_spec": q.audit_spec.to_dict() if q.audit_spec else None,
            "spec_card": card_out.to_dict() if card_out else None,
            "statement_alignment": align.to_dict(),
            "falsify": q.falsify.to_dict() if q.falsify else None,
            "quarantine": q.to_dict(),
            "error": "; ".join(q.reasons) if q.reasons else None,
        }

    spec = gate.audit_spec(lean_code, require_nonempty=True, timeout_s=15.0)
    fals = None
    if run_falsify:
        fals = gate.falsify(lean_code, budget_ms=falsify_budget_ms, timeout_s=15.0)
    informal_mismatches = (align.informal_alignment or {}).get("mismatches") or []
    has_high_informal_mismatch = any(str(m.get("severity") or "") == "high" for m in informal_mismatches)
    ok = (
        spec.ok
        and not spec.vacuous
        and spec.trivial_count == 0
        and not (fals and fals.falsified)
        and not has_high_informal_mismatch
    )
    err_parts: list[str] = []
    if spec.vacuous:
        err_parts.append("vacuous precondition")
    if spec.trivial_count > 0:
        err_parts.append(f"{spec.trivial_count} trivial/tautological spec(s)")
    if not spec.ok and spec.error:
        err_parts.append(spec.error)
    if fals and fals.falsified:
        err_parts.append("falsified with counterexample")
    if has_high_informal_mismatch:
        err_parts.append(
            f"informal-vs-formal alignment mismatch ({', '.join(str(m.get('check')) for m in informal_mismatches)})"
        )
    return {
        "available": True,
        "ok": ok,
        "toolchain": DEFAULT_LEAN_TOOLCHAIN,
        "turbo_lean_version": ver,
        "bwrap": bwrap,
        "audit_spec": spec.to_dict(),
        "spec_card": card_out.to_dict() if card_out else None,
        "statement_alignment": align.to_dict(),
        "falsify": fals.to_dict() if fals else None,
        "quarantine": None,
        "error": "; ".join(err_parts) if err_parts else None,
    }


async def run_turbo_lean_audit(
    lean_code: str,
    *,
    informal_statement: str | None = None,
    include_spec_card: bool = True,
    run_falsify: bool = False,
    run_quarantine: bool = False,
    falsify_budget_ms: int = 3000,
) -> dict[str, Any]:
    return await asyncio.to_thread(
        run_turbo_lean_audit_sync,
        lean_code,
        informal_statement=informal_statement,
        include_spec_card=include_spec_card,
        run_falsify=run_falsify,
        run_quarantine=run_quarantine,
        falsify_budget_ms=falsify_budget_ms,
    )
