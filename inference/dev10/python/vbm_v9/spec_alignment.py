"""Deterministic Statement–Specification Alignment Auditor for VBM.

Kernel verification establishes derivability of a formal Lean 4 statement from its
stated assumptions, and an English reader helps a person read the statement, but
neither automatically checks whether a formal model disagrees with the informal
theorem or external program it represents.

This module provides a pure-Python deterministic statement-alignment audit that
always runs (even when ``turbo-lean`` is absent) and composes cleanly with
``TurboLeanGate.spec_card`` and ``TurboLeanGate.falsify`` when available.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
import time
from typing import Any

_NAT_TYPES = frozenset({"Nat", "ℕ"})
_INT_REAL_TYPES = frozenset({"Int", "ℤ", "Rat", "ℚ", "Real", "ℝ", "Complex", "ℂ"})
_STD_TOKENS = frozenset(
    {
        "Nat", "ℕ", "Int", "ℤ", "Rat", "ℚ", "Real", "ℝ", "Complex", "ℂ",
        "Prop", "Type", "Sort", "Bool", "String", "Unit", "List", "Array",
        "Option", "Fin", "True", "False", "And", "Or", "Not", "Eq", "Iff",
        "forall", "exists", "fun", "let", "in", "if", "then", "else", "match",
        "with", "by", "have", "show", "where", "theorem", "lemma", "def",
        "abbrev", "example", "axiom", "megatheorem", "Stored",
    }
)
_IDENT_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_']*\b")
_QUAL_RE = re.compile(r"\b[A-Z][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_']*)+\b")
_UNPROVED_RE = re.compile(r"\b(sorry|admit|native_decide|unsafe|implemented_by|extern|opaque)\b")
_BIN_SUB_RE = re.compile(r"(?<![<>=!:/\-])\s-\s(?!>)")
_BIN_DIV_RE = re.compile(r"(?<!/)\s(?:/|÷)\s(?!/)")
_NONZERO_RE = re.compile(
    r"(?:≠\s*0|!=\s*0|0\s*≠|0\s*!=|>\s*0|0\s*<|≥\s*1|>=\s*1|1\s*≤|1\s*<=|\bNeZero\b|\bPos\b|\bNat\.Prime\b)"
)
_ORDER_RE = re.compile(r"(?:≤|<=|≥|>=|<|>)")
_DECL_RE = re.compile(
    r"^(?:@\[[^\]]*\]\s*)*(?:(?:private|protected|public|noncomputable|unsafe|partial)\s+)*"
    r"(theorem|lemma|example|def|abbrev|axiom|megatheorem)\s+([^\s(\[{:=]+)?",
    re.UNICODE,
)

VERIFICATION_SCOPE_NOTE = (
    "Kernel verification establishes derivability of the formal Lean statement from its "
    "stated assumptions. Statement-alignment auditing checks common formal-vs-informal "
    "traps, vacuous hypotheses, and opaque symbol dependencies, and pairs with "
    "turbo-lean spec-card / falsify witnesses, but does not prove equivalence to an "
    "informal specification or external program semantics."
)


@dataclass(frozen=True)
class StatementAlignmentReport:
    ok: bool
    alignment_status: str  # "aligned_no_flags" | "warnings" | "high_risk" | "error"
    decl_kind: str
    decl_name: str
    severity_counts: dict[str, int] = field(default_factory=dict)
    variables: list[dict[str, str]] = field(default_factory=list)
    hypotheses: list[dict[str, str]] = field(default_factory=list)
    conclusion: str = ""
    opaque_symbols: list[str] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    informal_alignment: dict[str, Any] = field(default_factory=dict)
    spec_card: dict[str, Any] | None = None
    verification_scope: str = VERIFICATION_SCOPE_NOTE
    unchecked_boundaries: list[str] = field(default_factory=list)
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _strip_comments(text: str) -> str:
    out: list[str] = []
    i, n, depth = 0, len(text), 0
    while i < n:
        two = text[i : i + 2]
        if two == "/-":
            depth += 1
            i += 2
        elif two == "-/" and depth:
            depth -= 1
            i += 2
        elif depth:
            i += 1
        elif two == "--":
            while i < n and text[i] != "\n":
                i += 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out).strip()


def _split_top_level(text: str, marker: str) -> tuple[str, str] | None:
    depth = 0
    in_str = False
    i = 0
    n = len(text)
    mlen = len(marker)
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            i += 1
            continue
        if ch in "([{⟨⦃":
            depth += 1
        elif ch in ")]}⟩⦄":
            depth = max(0, depth - 1)
        elif depth == 0 and text.startswith(marker, i):
            return text[:i].strip(), text[i + mlen :].strip()
        i += 1
    return None


def _parse_statement_surface(source: str) -> tuple[str, str, dict[str, str], list[dict[str, str]], list[str], str, str]:
    clean = _strip_comments(source)
    # Remove leading preamble lines (open/universe/variable/import)
    lines = [
        ln
        for ln in clean.splitlines()
        if not re.match(r"^\s*(?:import|open|universe|variable|namespace|end|set_option)\b", ln)
    ]
    body = "\n".join(lines).strip()
    decl_kind = "proposition"
    decl_name = ""
    rest = body
    m = _DECL_RE.match(body)
    if m:
        decl_kind = m.group(1)
        decl_name = (m.group(2) or "").strip() if decl_kind != "example" else "example"
        rest = body[m.end() :].strip()

    sp_assign = _split_top_level(rest, ":=")
    sig_only = sp_assign[0] if sp_assign is not None else rest

    var_domains: dict[str, str] = {}
    hypotheses: list[dict[str, str]] = []
    instances: list[str] = []
    rel_markers = ("=", "≠", "!=", "<", ">", "≤", "<=", "≥", ">=", "↔", "<->", "∧", "/\\", "∨", "\\/", "False", "True", "Nat.Prime")

    # Parse leading bracketed binders
    idx = 0
    while idx < len(sig_only) and sig_only[idx] in "([{⦃":
        open_c = sig_only[idx]
        close_c = {"(": ")", "[": "]", "{": "}", "⦃": "⦄"}[open_c]
        depth = 0
        j = idx
        while j < len(sig_only):
            if sig_only[j] == open_c:
                depth += 1
            elif sig_only[j] == close_c:
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= len(sig_only):
            break
        inner = sig_only[idx + 1 : j].strip()
        idx = j + 1
        while idx < len(sig_only) and sig_only[idx].isspace():
            idx += 1
        if open_c == "[":
            instances.append(inner)
            continue
        sp = _split_top_level(inner, ":")
        if sp is None:
            continue
        lhs, rhs = sp[0].strip(), sp[1].strip()
        names = lhs.split()
        is_hyp = any(mk in rhs for mk in rel_markers) or (
            len(names) == 1 and re.match(r"^h[A-Za-z0-9_']*$", names[0]) and rhs not in _NAT_TYPES and rhs not in _INT_REAL_TYPES
        )
        if is_hyp:
            for nm in names or ["_"]:
                hypotheses.append({"name": nm, "text": rhs})
        else:
            for nm in names:
                var_domains[nm] = rhs

    tail = sig_only[idx:].strip()
    if tail.startswith(":"):
        tail = tail[1:].strip()

    # Also unwrap leading ∀ / forall binders
    working = tail
    while True:
        mf = re.match(r"^(?:∀|forall)\s+([^,]+),(.+)$", working, re.DOTALL)
        if not mf:
            break
        bseg = mf.group(1).strip()
        working = mf.group(2).strip()
        for grp in re.findall(r"\(([^()]+)\)", bseg) or [bseg]:
            if ":" in grp:
                lpart, rpart = grp.split(":", 1)
                for nm in lpart.strip().split():
                    if _IDENT_RE.fullmatch(nm):
                        var_domains.setdefault(nm, rpart.strip())

    # Unwrap top-level `→` implications
    conclusion = working
    imp_idx = 0
    while True:
        sp = _split_top_level(conclusion, "→") or _split_top_level(conclusion, "->")
        if sp is None or not sp[0] or not sp[1]:
            break
        imp_idx += 1
        hypotheses.append({"name": f"H_imp_{imp_idx}", "text": sp[0]})
        conclusion = sp[1]

    return decl_kind, decl_name, var_domains, hypotheses, instances, tail, conclusion


def audit_statement_alignment(
    source: str,
    *,
    informal_statement: str | None = None,
    spec_card: dict[str, Any] | None = None,
) -> StatementAlignmentReport:
    """Run deterministic statement–specification alignment checks on a Lean 4 theorem/statement."""
    t0 = time.perf_counter()
    raw = str(source or "").strip()
    if not raw:
        return StatementAlignmentReport(
            ok=False,
            alignment_status="error",
            decl_kind="unknown",
            decl_name="",
            findings=[{"code": "empty_source", "severity": "high", "message": "Empty Lean source."}],
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    decl_kind, decl_name, var_domains, hypotheses, instances, formal_stmt, conclusion = _parse_statement_surface(raw)
    findings: list[dict[str, Any]] = []
    nat_vars = {v for v, t in var_domains.items() if t in _NAT_TYPES}
    all_hyps_text = " ".join(h["text"] for h in hypotheses)

    # 1. Vacuous / contradictory hypotheses
    eq_facts: dict[str, set[str]] = {}
    neq_facts: dict[str, set[str]] = {}
    lt_pairs: set[tuple[str, str]] = set()
    le_pairs: set[tuple[str, str]] = set()
    for h in hypotheses:
        txt = h["text"].strip().strip("()")
        if txt == "False" or re.fullmatch(r"¬\s*True", txt):
            findings.append({"code": "vacuous_hypothesis", "severity": "high", "hypothesis": h["name"], "message": f"Hypothesis `{h['name']} : {txt}` is identically False."})
            continue
        m_num = re.fullmatch(r"(\d+)\s*=\s*(\d+)", txt)
        if m_num and m_num.group(1) != m_num.group(2):
            findings.append({"code": "vacuous_hypothesis", "severity": "high", "hypothesis": h["name"], "message": f"Hypothesis `{h['name']} : {txt}` is contradictory."})
            continue
        m_lt0 = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_']*)\s*<\s*0", txt) or re.fullmatch(r"0\s*>\s*([A-Za-z_][A-Za-z0-9_']*)", txt)
        if m_lt0 and m_lt0.group(1) in nat_vars:
            findings.append({"code": "vacuous_hypothesis", "severity": "high", "hypothesis": h["name"], "message": f"Hypothesis `{h['name']} : {txt}` is impossible for `Nat` variable `{m_lt0.group(1)}`."})
            continue
        m_eq = re.fullmatch(r"([A-Za-z0-9_']+)\s*=\s*([A-Za-z0-9_']+)", txt)
        if m_eq:
            eq_facts.setdefault(m_eq.group(1), set()).add(m_eq.group(2))
            eq_facts.setdefault(m_eq.group(2), set()).add(m_eq.group(1))
        m_neq = re.fullmatch(r"([A-Za-z0-9_']+)\s*(?:≠|!=)\s*([A-Za-z0-9_']+)", txt)
        if m_neq:
            if m_neq.group(1) == m_neq.group(2):
                findings.append({"code": "vacuous_hypothesis", "severity": "high", "hypothesis": h["name"], "message": f"Hypothesis `{h['name']} : {txt}` is contradictory."})
            neq_facts.setdefault(m_neq.group(1), set()).add(m_neq.group(2))
            neq_facts.setdefault(m_neq.group(2), set()).add(m_neq.group(1))
        m_lt = re.fullmatch(r"([A-Za-z0-9_']+)\s*<\s*([A-Za-z0-9_']+)", txt)
        if m_lt:
            if m_lt.group(1) == m_lt.group(2):
                findings.append({"code": "vacuous_hypothesis", "severity": "high", "hypothesis": h["name"], "message": f"Hypothesis `{h['name']} : {txt}` asserts irreflexive `<`."})
            lt_pairs.add((m_lt.group(1), m_lt.group(2)))
        m_le = re.fullmatch(r"([A-Za-z0-9_']+)\s*(?:≤|<=)\s*([A-Za-z0-9_']+)", txt)
        if m_le:
            le_pairs.add((m_le.group(1), m_le.group(2)))
        m_gt = re.fullmatch(r"([A-Za-z0-9_']+)\s*>\s*([A-Za-z0-9_']+)", txt)
        if m_gt:
            lt_pairs.add((m_gt.group(2), m_gt.group(1)))
        m_ge = re.fullmatch(r"([A-Za-z0-9_']+)\s*(?:≥|>=)\s*([A-Za-z0-9_']+)", txt)
        if m_ge:
            le_pairs.add((m_ge.group(2), m_ge.group(1)))

    for a, bs in eq_facts.items():
        for b in bs:
            if a < b and b in neq_facts.get(a, set()):
                findings.append({"code": "vacuous_hypothesis", "severity": "high", "message": f"Hypotheses contradict: `{a} = {b}` and `{a} ≠ {b}`."})
    for a, b in sorted(lt_pairs):
        if (b, a) in lt_pairs or (b, a) in le_pairs:
            findings.append({"code": "vacuous_hypothesis", "severity": "high", "message": f"Hypotheses contradict: `{a} < {b}` and `{b} ≤ {a}`."})

    # 2. Nat truncated subtraction trap
    if _BIN_SUB_RE.search(formal_stmt) or _BIN_SUB_RE.search(all_hyps_text):
        used = set(_IDENT_RE.findall(formal_stmt + " " + all_hyps_text))
        if ((nat_vars & used) or re.search(r":\s*(?:Nat|ℕ)\b", raw)) and not _ORDER_RE.search(all_hyps_text):
            findings.append(
                {
                    "code": "nat_truncated_subtraction",
                    "severity": "medium",
                    "message": "Subtraction `-` over `Nat` without an ordering guard (`b ≤ a`): Lean truncates `a - b` at 0.",
                }
            )

    # 3. Totalized division by zero trap
    if _BIN_DIV_RE.search(formal_stmt) or _BIN_DIV_RE.search(all_hyps_text):
        if not _NONZERO_RE.search(all_hyps_text + " " + " ".join(instances)):
            findings.append(
                {
                    "code": "unchecked_division_by_zero",
                    "severity": "medium",
                    "message": "Division `/` without a nonzero/positivity guard (`≠ 0`, `> 0`, `NeZero`): Lean totalizes `x / 0 = 0`.",
                }
            )

    # 4. Trivial conclusion
    clean_conc = conclusion.strip().strip("()")
    if clean_conc == "True":
        findings.append({"code": "trivial_conclusion", "severity": "high", "message": "Conclusion is literally `True`."})
    else:
        meq = re.fullmatch(r"(.+?)\s*=\s*(.+)", clean_conc)
        if meq and meq.group(1).strip() == meq.group(2).strip():
            findings.append({"code": "trivial_conclusion", "severity": "high", "message": f"Conclusion `{clean_conc}` is a reflexivity tautology."})

    # 5. Assumed / unproved escape hatches
    if decl_kind in ("axiom", "megatheorem"):
        findings.append({"code": "assumed_not_proved", "severity": "high", "message": f"Declaration is `{decl_kind}` (assumed, not proved)."})
    escapes = sorted(set(_UNPROVED_RE.findall(raw)))
    if escapes:
        findings.append({"code": "unproved_or_escape_hatch", "severity": "high", "tokens": escapes, "message": f"Contains escape-hatch/unproved token(s): {', '.join(escapes)}."})

    # 6. Unused bound variables
    conc_tokens = set(_IDENT_RE.findall(conclusion))
    hyp_tokens = set(_IDENT_RE.findall(all_hyps_text))
    for vname, vtype in var_domains.items():
        if not vname.startswith("_") and not vtype.startswith(("Type", "Sort")) and vname not in conc_tokens and vname not in hyp_tokens:
            findings.append({"code": "unused_binder", "severity": "low", "variable": vname, "message": f"Bound variable `{vname} : {vtype}` is unused in hypotheses and conclusion."})

    # 7. Opaque / custom definitions in statement
    opaque_symbols = sorted({q for q in _QUAL_RE.findall(formal_stmt + " " + all_hyps_text) if not q.startswith("Stored.")})[:30]
    if opaque_symbols:
        findings.append(
            {
                "code": "opaque_definitions_present",
                "severity": "info",
                "symbols": opaque_symbols,
                "message": f"Statement references {len(opaque_symbols)} qualified symbol(s); kernel verification is relative to their definitions.",
            }
        )

    # 8. Informal-vs-formal alignment cross-check
    inf_result: dict[str, Any] = {"provided": False, "checks": [], "mismatches": []}
    if informal_statement and informal_statement.strip():
        inf = " ".join(informal_statement.split())
        inf_l = inf.lower()
        all_formal = f"{formal_stmt} {all_hyps_text} {' '.join(instances)}"
        checks: list[dict[str, Any]] = []
        mismatches: list[dict[str, Any]] = []

        def _chk(cid: str, ok_flag: bool, detail: str, sev: str = "medium") -> None:
            rec = {"check": cid, "aligned": ok_flag, "severity": "info" if ok_flag else sev, "detail": detail}
            checks.append(rec)
            if not ok_flag:
                mismatches.append(rec)
                findings.append({"code": f"informal_mismatch:{cid}", "severity": sev, "message": detail})

        if re.search(r"\b(?:strictly positive|positive|nonzero|non-zero)\b|>\s*0|≠\s*0|!=\s*0", inf_l):
            ok_g = bool(_NONZERO_RE.search(all_formal))
            _chk("positivity_or_nonzero_guard", ok_g, "Positivity/nonzero guard present." if ok_g else "Informal text requires positive/nonzero values, but formal statement lacks `> 0`/`≠ 0`/`NeZero`.", "high")
        if re.search(
            r"\b(?:real numbers?|reals|integers?|rational numbers?|rationals|complex numbers?|(?:real|integer|rational|complex)\s+[A-Za-z_])\b|[ℤℚℝℂ]",
            inf,
            re.IGNORECASE,
        ):
            doms = set(var_domains.values())
            ok_d = not (bool(doms) and doms.issubset(_NAT_TYPES)) or bool(re.search(r"\b(?:Int|Rat|Real|Complex)\b|[ℤℚℝℂ]", all_formal))
            _chk("numeric_domain_alignment", ok_d, "Numeric domain matches informal text." if ok_d else "Informal text mentions integers/reals/rationals/complex numbers, but formal statement binds only `Nat`.", "high")
        if re.search(r"\b(?:unique|uniquely|exactly one)\b", inf_l):
            ok_u = bool(re.search(r"∃!|\bExistsUnique\b|\bUnique\b", all_formal))
            _chk("uniqueness_quantifier", ok_u, "Uniqueness encoded." if ok_u else "Informal text claims uniqueness, but formal statement lacks `∃!`/`ExistsUnique`.", "medium")
        if re.search(r"\bstrictly\s+(?:greater|less|positive)\b", inf_l):
            ok_s = bool(re.search(r"(?<![<>=!])(?:<|>)(?![=])", all_formal))
            _chk("strict_inequality_alignment", ok_s, "Strict inequality present." if ok_s else "Informal text specifies strict inequality, but only non-strict/equality found.", "medium")
        inf_result = {
            "provided": True,
            "informal_statement": inf,
            "checks_run": len(checks),
            "mismatch_count": len(mismatches),
            "aligned": len(mismatches) == 0,
            "checks": checks,
            "mismatches": mismatches,
        }

    # 9. Merge turbo-lean spec-card verdicts if supplied
    unchecked = [
        "transitive imported axioms and unfolding of external definitions",
        "semantic equivalence between custom Lean predicates and an informal theorem or external program",
    ]
    if isinstance(spec_card, dict):
        for card in spec_card.get("cards") or []:
            if not isinstance(card, dict):
                continue
            v = str(card.get("verdict") or "").upper()
            if v == "VACUOUS" and not any(f["code"] == "vacuous_hypothesis" for f in findings):
                findings.append({"code": "turbo_lean_vacuous", "severity": "high", "message": f"turbo-lean spec-card verdict VACUOUS ({card.get('assessment') or ''})."})
            drop = card.get("droppable_hypotheses") or []
            if drop:
                findings.append({"code": "droppable_hypotheses", "severity": "medium", "hypotheses": drop, "message": f"turbo-lean spec-card flagged droppable hypotheses: {drop}."})
        for ub in spec_card.get("unchecked_boundaries") or []:
            sub = str(ub)
            if sub and sub not in unchecked:
                unchecked.append(sub)

    sev_counts = {"high": 0, "medium": 0, "low": 0, "info": 0}
    for f in findings:
        s = str(f.get("severity") or "info")
        sev_counts[s] = sev_counts.get(s, 0) + 1

    status = "high_risk" if sev_counts["high"] > 0 else ("warnings" if (sev_counts["medium"] + sev_counts["low"]) > 0 else "aligned_no_flags")
    return StatementAlignmentReport(
        ok=sev_counts["high"] == 0,
        alignment_status=status,
        decl_kind=decl_kind,
        decl_name=decl_name,
        severity_counts=sev_counts,
        variables=[{"name": k, "type": v} for k, v in var_domains.items()],
        hypotheses=hypotheses,
        conclusion=conclusion,
        opaque_symbols=opaque_symbols,
        findings=findings,
        informal_alignment=inf_result,
        spec_card=spec_card,
        unchecked_boundaries=unchecked,
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
    )
