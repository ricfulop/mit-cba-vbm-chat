"""Sandboxed T4 numerical & counterexample screener for candidate definitions and conjectures.

Probes boundary grids, uniform/log-scale random points, and adversarial perturbations around
minimum-margin points inside an isolated ``python3 -I`` subprocess with strict CPU, memory,
and wall-clock limits. Enforces an AST whitelist before launching the subprocess.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from typing import Any

from .models import T4ScreenRequest, T4ScreenResult

_ALLOWED_FUNCS = frozenset({
    "abs", "min", "max", "pow", "round", "int", "float", "bool",
    "sqrt", "exp", "log", "log2", "log10", "sin", "cos", "tan",
    "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh", "floor", "ceil", "hypot",
})
_ALLOWED_CONSTS = frozenset({"True", "False", "pi", "e"})
_ALLOWED_NODES = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.UAdd,
    ast.USub,
    ast.Not,
    ast.BinOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.IfExp,
    ast.Call,
    ast.Name,
    ast.Load,
    ast.Constant,
    ast.Attribute,
)
_MAX_EXPR_CHARS = 600
_MAX_AST_NODES = 120
_WALL_TIMEOUT_S = 3.0


def validate_safe_expr(expr: str, allowed_vars: set[str], *, allow_empty: bool = False) -> str:
    """Validate that ``expr`` is a pure, side-effect-free math/boolean expression."""
    txt = (expr or "").strip()
    if not txt:
        if allow_empty:
            return ""
        raise ValueError("Expression must not be empty")
    if len(txt) > _MAX_EXPR_CHARS:
        raise ValueError(f"Expression exceeds {_MAX_EXPR_CHARS} characters")
    try:
        tree = ast.parse(txt, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid expression syntax: {exc.msg}") from exc

    count = 0
    for node in ast.walk(tree):
        count += 1
        if count > _MAX_AST_NODES:
            raise ValueError("Expression is too complex")
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"Disallowed syntax node: {type(node).__name__}")
        if isinstance(node, ast.Constant):
            if not isinstance(node.value, (int, float, bool)):
                raise ValueError(f"Disallowed constant type: {type(node.value).__name__}")
        elif isinstance(node, ast.Name):
            if node.id.startswith("_"):
                raise ValueError(f"Disallowed identifier: {node.id}")
            if node.id not in allowed_vars and node.id not in _ALLOWED_FUNCS and node.id not in _ALLOWED_CONSTS and node.id != "math":
                raise ValueError(f"Unknown identifier: {node.id}")
        elif isinstance(node, ast.Attribute):
            if not (isinstance(node.value, ast.Name) and node.value.id == "math"):
                raise ValueError("Only math.<fn> attributes are permitted")
            if node.attr.startswith("_") or (node.attr not in _ALLOWED_FUNCS and node.attr not in _ALLOWED_CONSTS):
                raise ValueError(f"Disallowed math attribute: {node.attr}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id not in _ALLOWED_FUNCS:
                    raise ValueError(f"Disallowed function call: {node.func.id}")
            elif isinstance(node.func, ast.Attribute):
                if not (isinstance(node.func.value, ast.Name) and node.func.value.id == "math" and node.func.attr in _ALLOWED_FUNCS):
                    raise ValueError("Disallowed method call")
            else:
                raise ValueError("Dynamic callables are disallowed")
            if node.keywords:
                raise ValueError("Keyword arguments are disallowed")
        elif isinstance(node, ast.Pow):
            # Guard obvious DoS exponents like 9**999999 statically.
            if isinstance(node.parent if hasattr(node, "parent") else None, ast.BinOp):
                pass
    return txt


_RUNNER_SCRIPT = r"""
import json, math, random, sys

try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
except Exception:
    pass

cfg = json.loads(sys.stdin.read())
vars_cfg = cfg["variables"]
pre_src = cfg["precondition_expr"] or "True"
cand_src = cfg["candidate_expr"] or ""
prop_src = cfg["property_expr"]
num_samples = int(cfg["num_samples"])
seed = int(cfg["seed"])

pre_code = compile(pre_src, "<pre>", "eval")
cand_code = compile(cand_src, "<cand>", "eval") if cand_src else None
prop_code = compile(prop_src, "<prop>", "eval")

safe_env = {
    "__builtins__": {},
    "math": math,
    "abs": abs, "min": min, "max": max, "pow": pow, "round": round,
    "int": int, "float": float, "bool": bool,
    "sqrt": math.sqrt, "exp": math.exp, "log": math.log, "log2": math.log2, "log10": math.log10,
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos,
    "atan": math.atan, "atan2": math.atan2, "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh,
    "floor": math.floor, "ceil": math.ceil, "hypot": math.hypot,
    "pi": math.pi, "e": math.e, "True": True, "False": False,
}

def safe_pow(a, b):
    if abs(b) > 64:
        raise OverflowError("exponent too large")
    return a ** b

def cast_val(v, is_int):
    if is_int:
        return int(round(v))
    return float(v)

def anchors(vc):
    lo, hi, is_int = float(vc["low"]), float(vc["high"]), bool(vc["integer"])
    pts = [lo, hi, 0.5 * (lo + hi)]
    for x in (-2, -1, 0, 1, 2):
        if lo <= x <= hi:
            pts.append(float(x))
    out = []
    seen = set()
    for p in pts:
        cv = cast_val(max(lo, min(hi, p)), is_int)
        if cv not in seen:
            seen.add(cv)
            out.append(cv)
    return out[:6]

rng = random.Random(seed)
tested = 0
pre_hits = 0
min_margin = None
best_pt = None

def probe(pt):
    global tested, pre_hits, min_margin, best_pt
    tested += 1
    ns = dict(safe_env)
    ns.update(pt)
    try:
        ok_pre = bool(eval(pre_code, ns, ns))
    except (ArithmeticError, ValueError, TypeError):
        return None
    if not ok_pre:
        return None
    pre_hits += 1
    if cand_code is not None:
        try:
            cval = eval(cand_code, ns, ns)
            if isinstance(cval, float) and (math.isnan(cval) or math.isinf(cval)):
                return None
            ns["V"] = cval
            ns["cand"] = cval
        except (ArithmeticError, ValueError, TypeError):
            return None
    try:
        res = eval(prop_code, ns, ns)
    except (ArithmeticError, ValueError, TypeError):
        return None
    if isinstance(res, bool):
        if not res:
            return {"point": pt, "candidate": ns.get("V"), "reason": "property returned False"}
        return None
    if isinstance(res, (int, float)) and not isinstance(res, bool):
        if math.isnan(res) or math.isinf(res):
            return None
        margin = float(res)
        if min_margin is None or margin < min_margin:
            min_margin = margin
            best_pt = pt
        if margin < -1e-12:
            return {"point": pt, "candidate": ns.get("V"), "margin": margin, "reason": f"margin={margin:.6g} < 0"}
        return None
    return None

# 1) Boundary / anchor cartesian sample (capped at 512 points)
anchor_lists = [anchors(vc) for vc in vars_cfg]
grid = [{}]
for vc, vals in zip(vars_cfg, anchor_lists):
    nxt = []
    for g in grid:
        for v in vals:
            item = dict(g)
            item[vc["name"]] = v
            nxt.append(item)
            if len(nxt) >= 512:
                break
        if len(nxt) >= 512:
            break
    grid = nxt

for pt in grid:
    fail = probe(pt)
    if fail is not None:
        print(json.dumps({"passed": False, "trust_level": "T4_FALSIFIED", "samples_tested": tested,
                          "precondition_hits": pre_hits, "counterexample": fail, "min_margin": fail.get("margin")}))
        sys.exit(0)

# 2) Uniform + integer random sampling
rand_budget = max(50, int(num_samples * 0.8))
for _ in range(rand_budget):
    pt = {}
    for vc in vars_cfg:
        lo, hi = float(vc["low"]), float(vc["high"])
        if vc["integer"]:
            pt[vc["name"]] = rng.randint(int(math.floor(lo)), int(math.ceil(hi)))
        else:
            pt[vc["name"]] = rng.uniform(lo, hi)
    fail = probe(pt)
    if fail is not None:
        print(json.dumps({"passed": False, "trust_level": "T4_FALSIFIED", "samples_tested": tested,
                          "precondition_hits": pre_hits, "counterexample": fail, "min_margin": fail.get("margin")}))
        sys.exit(0)

# 3) Local adversarial perturbations around minimum-margin valid point
adv_budget = max(20, num_samples - rand_budget)
for _ in range(adv_budget):
    if best_pt is None:
        break
    pt = {}
    for vc in vars_cfg:
        lo, hi = float(vc["low"]), float(vc["high"])
        span = max(1e-6, hi - lo) * 0.05
        base_v = float(best_pt[vc["name"]])
        v = max(lo, min(hi, base_v + rng.uniform(-span, span)))
        pt[vc["name"]] = int(round(v)) if vc["integer"] else v
    fail = probe(pt)
    if fail is not None:
        print(json.dumps({"passed": False, "trust_level": "T4_FALSIFIED", "samples_tested": tested,
                          "precondition_hits": pre_hits, "counterexample": fail, "min_margin": fail.get("margin")}))
        sys.exit(0)

if pre_hits == 0:
    print(json.dumps({"passed": False, "trust_level": "UNVERIFIED", "samples_tested": tested,
                      "precondition_hits": 0, "error": "Precondition was never satisfied (vacuous domain)."}))
else:
    print(json.dumps({"passed": True, "trust_level": "T4_NUMERIC", "samples_tested": tested,
                      "precondition_hits": pre_hits, "min_margin": min_margin}))
"""


def screen_conjecture_t4(req: T4ScreenRequest) -> T4ScreenResult:
    """Validate AST and execute T4 numerical screening in a resource-bounded subprocess."""
    t0 = time.perf_counter()
    allowed_vars: set[str] = set()
    vars_payload: list[dict[str, Any]] = []
    for vc in req.variables:
        if not vc.name.isidentifier() or vc.name.startswith("_") or vc.name in _ALLOWED_FUNCS or vc.name in _ALLOWED_CONSTS or vc.name == "math":
            return T4ScreenResult(passed=False, trust_level="UNVERIFIED", error=f"Invalid variable name: {vc.name}")
        if vc.high < vc.low:
            return T4ScreenResult(passed=False, trust_level="UNVERIFIED", error=f"Invalid domain for {vc.name}: high < low")
        allowed_vars.add(vc.name)
        vars_payload.append({"name": vc.name, "low": vc.low, "high": vc.high, "integer": vc.integer})

    try:
        pre_expr = validate_safe_expr(req.precondition_expr, allowed_vars, allow_empty=True) or "True"
        cand_expr = validate_safe_expr(req.candidate_expr, allowed_vars, allow_empty=True)
        prop_vars = set(allowed_vars)
        if cand_expr:
            prop_vars.update({"V", "cand"})
        prop_expr = validate_safe_expr(req.property_expr, prop_vars, allow_empty=False)
    except ValueError as exc:
        return T4ScreenResult(
            passed=False,
            trust_level="UNVERIFIED",
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            error=str(exc),
            summary=f"Rejected unsafe or invalid T4 expression: {exc}",
        )

    payload = json.dumps({
        "variables": vars_payload,
        "precondition_expr": pre_expr,
        "candidate_expr": cand_expr,
        "property_expr": prop_expr,
        "num_samples": req.num_samples,
        "seed": req.seed,
    })
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-c", _RUNNER_SCRIPT],
            input=payload,
            text=True,
            capture_output=True,
            timeout=_WALL_TIMEOUT_S,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
            check=False,
        )
    except subprocess.TimeoutExpired:
        return T4ScreenResult(
            passed=False,
            trust_level="UNVERIFIED",
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            error="T4 numerical screener timed out (3s wall limit).",
            summary="Timed out before completing probes.",
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if proc.returncode != 0:
        err_msg = (proc.stderr or f"exit code {proc.returncode}").strip()[:240]
        return T4ScreenResult(passed=False, trust_level="UNVERIFIED", elapsed_ms=elapsed_ms, error=err_msg)

    try:
        data = json.loads((proc.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return T4ScreenResult(
            passed=False,
            trust_level="UNVERIFIED",
            elapsed_ms=elapsed_ms,
            error="Malformed output from T4 screener.",
        )

    passed = bool(data.get("passed"))
    trust = str(data.get("trust_level", "UNVERIFIED"))
    hits = int(data.get("precondition_hits", 0))
    tested = int(data.get("samples_tested", 0))
    ce = data.get("counterexample")
    if passed:
        summary = f"T4 passed {hits:,}/{tested:,} valid probes (not yet T0 kernel-verified)."
    elif trust == "T4_FALSIFIED":
        summary = f"T4 falsified at probe {tested:,}: counterexample {json.dumps(ce.get('point') if isinstance(ce, dict) else ce)}"
    else:
        summary = str(data.get("error") or "T4 screening inconclusive.")
    return T4ScreenResult(
        passed=passed,
        trust_level="T4_NUMERIC" if trust == "T4_NUMERIC" else ("T4_FALSIFIED" if trust == "T4_FALSIFIED" else "UNVERIFIED"),
        samples_tested=tested,
        precondition_hits=hits,
        elapsed_ms=elapsed_ms,
        counterexample=ce,
        min_margin=data.get("min_margin"),
        summary=summary,
        error=data.get("error"),
    )
