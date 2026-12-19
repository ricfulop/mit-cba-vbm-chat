"""Phase 2 tests: Sandboxed T4 numerical/counterexample screener & API endpoint."""

from __future__ import annotations

from pathlib import Path
import sys

from fastapi.testclient import TestClient

DEMO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO_ROOT))

from backend.app import create_app  # noqa: E402
from backend.models import T4ScreenRequest, T4VariableDomain  # noqa: E402
from backend.t4_screener import screen_conjecture_t4, validate_safe_expr  # noqa: E402
from test_autoresearch import (  # noqa: E402
    _FakeAutopilotLlm,
    _FakeGigaLean,
    _FakeVerifier,
    _make_settings,
)


def test_t4_screener_passes_valid_lyapunov_invariant():
    req = T4ScreenRequest(
        title="Henon quadratic escape margin",
        variables=[T4VariableDomain(name="n", low=7, high=80, integer=True)],
        precondition_expr="n >= 7",
        candidate_expr="n * n - 5 * n - 12",
        property_expr="V > 0",
        num_samples=800,
        seed=42,
    )
    res = screen_conjecture_t4(req)
    assert res.passed is True
    assert res.trust_level == "T4_NUMERIC"
    assert res.precondition_hits >= 50
    assert res.counterexample is None


def test_t4_screener_falsifies_bad_conjecture_with_counterexample():
    req = T4ScreenRequest(
        title="Flawed R=5 escape claim",
        variables=[
            T4VariableDomain(name="x", low=6, high=10, integer=True),
            T4VariableDomain(name="y", low=4, high=6, integer=True),
            T4VariableDomain(name="b", low=3, high=4, integer=True),
            T4VariableDomain(name="c", low=-12, high=-6, integer=True),
        ],
        precondition_expr="abs(x) > 5 and abs(y) <= abs(x)",
        candidate_expr="abs(x * x + c - b * y) - abs(x)",
        property_expr="V > 0",
        num_samples=1500,
        seed=7,
    )
    res = screen_conjecture_t4(req)
    assert res.passed is False
    assert res.trust_level == "T4_FALSIFIED"
    assert res.counterexample is not None
    assert "point" in res.counterexample


def test_t4_screener_rejects_vacuous_precondition():
    req = T4ScreenRequest(
        title="Impossible precondition",
        variables=[T4VariableDomain(name="x", low=0, high=5, integer=True)],
        precondition_expr="x > 100",
        property_expr="x == 0",
        num_samples=100,
    )
    res = screen_conjecture_t4(req)
    assert res.passed is False
    assert res.trust_level == "UNVERIFIED"
    assert res.precondition_hits == 0


def test_t4_screener_blocks_unsafe_expressions():
    unsafe_samples = [
        "__import__('os').system('id')",
        "open('/etc/passwd').read()",
        "exec('x=1')",
        "(lambda z: z)(1)",
        "x.__class__",
        "math.__loader__",
    ]
    for bad in unsafe_samples:
        try:
            validate_safe_expr(bad, {"x"})
            raise AssertionError(f"Should have rejected: {bad}")
        except ValueError:
            pass

    res = screen_conjecture_t4(
        T4ScreenRequest(
            title="Unsafe",
            variables=[T4VariableDomain(name="x", low=0, high=2)],
            property_expr="__import__('os').system('echo pwn')",
        )
    )
    assert res.passed is False
    assert res.trust_level == "UNVERIFIED"
    assert res.error is not None


def test_t4_screen_api_endpoint(tmp_path: Path):
    app = create_app(_make_settings(tmp_path / "t4api"), _FakeVerifier(), _FakeGigaLean(), _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        r = client.post(
            "/api/t4/screen",
            json={
                "title": "AM-GM 2-state margin",
                "variables": [
                    {"name": "x", "low": -5, "high": 5, "integer": False},
                    {"name": "y", "low": -5, "high": 5, "integer": False},
                ],
                "candidate_expr": "(x + y) ** 2 - 4 * x * y",
                "property_expr": "V",
                "num_samples": 400,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["passed"] is True
        assert body["trust_level"] == "T4_NUMERIC"
        assert body["min_margin"] is not None and body["min_margin"] >= -1e-12
