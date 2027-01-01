"""Integration tests against the native Init daemon and fresh vbm-recheck."""

import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config import Settings
from backend.lean_daemon import ChatVerifierPool
from vbm_v8.protocol import LEAN_COMMIT, ManifestPin, file_sha256
from vbm_v8.store import (
    BlockAdmission,
    IncrementalVbmStore,
    StoredBlock,
    UnauthorizedBlockError,
    mod_name_for_block_id,
)


@pytest.fixture(scope="module")
def settings():
    return replace(Settings.from_env(), lean_enabled=True, base_mods=("Init",), lean_workers=1)


@pytest.fixture(scope="module")
def pool(settings):
    service = ChatVerifierPool(settings)
    service.start()
    try:
        assert service.daemon_error is None, service.daemon_error
        yield service
    finally:
        service.close()


def test_health(pool):
    status = pool.health()
    assert status["ready"] and status["ok"], status
    assert status["lean_commit"] == LEAN_COMMIT
    assert status["base_mods"] == ["Init"] and not status["mathlib_loaded"]
    assert status["base_const_count"] > 0


def admit(pool, store, slot, name, body, deps=()) -> StoredBlock:
    block_id = f"blk_{slot:016x}"
    mod = mod_name_for_block_id(block_id)
    out = store.olean_path_for(block_id)
    refs = store.authorized_closure_refs([dep.const_name for dep in deps])
    code = f"theorem {name} {body}"
    result = pool.verify_theorem(
        name,
        code,
        mod_name=mod,
        out_olean=out,
        base_import="Init",
        direct_stored_mods=[d.mod_name for d in deps],
        authorized_stored=refs,
    )
    assert result.ok and result.stage == "done", result
    assert result.pretty_type and result.olean_sha256 == file_sha256(out)
    assert result.elab_ms > 0 and result.kernel_ms > 0 and result.emit_ms > 0
    assert result.verdict["deps"] == [d.const_name for d in deps]
    assert result.overlay_size == len(refs)
    assert not any(n.startswith("_private.") for n in result.verdict["direct"])
    return store.admit(
        BlockAdmission(
            family_id="chat",
            slot=slot,
            const_name=name,
            statement=result.pretty_type,
            block_id=block_id,
            mod_name=mod,
            olean_path=out,
            olean_sha256=result.olean_sha256,
            verdict=result.verdict,
            recipe={"code": code},
            direct_dep_names=tuple(result.verdict["deps"]),
        )
    )


def recheck(settings: Settings, store: IncrementalVbmStore, blocks: list[StoredBlock], path: Path):
    keys = [b.const_name for b in blocks]
    refs = store.authorized_closure_refs(keys, verify_olean_on_disk=True)
    spec = {
        "keys": keys,
        "authorized_stored": [r.to_wire() for r in refs],
        "expected_receipts": {b.const_name: b.verdict for b in blocks},
        "retired": store.retired_const_names(),
    }
    path.write_text(json.dumps(spec))
    pin = ManifestPin.from_paths([settings.lean_sysroot / "lib/lean"], ["Init"])
    env = dict(os.environ, PATH=f"{settings.lean_sysroot}/bin:{os.defpath}")
    proc = subprocess.run(
        ["lake", "exe", "vbm-recheck", "Init", "Init", LEAN_COMMIT, pin.manifest_sha256, str(path)],
        cwd=settings.lean_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    reply = json.loads(proc.stdout)
    assert reply["ok"] and reply["absent"] == sorted(spec["retired"])
    assert [item["verdict"] for item in reply["results"]] == [b.verdict for b in blocks]


def test_admit_reuse_recheck_withdraw(pool, settings, tmp_path):
    with IncrementalVbmStore(tmp_path / "store.db", tmp_path) as store:
        first = admit(pool, store, 1, "Stored.Step1", "(n : Nat) : n + 0 = n := rfl")
        second = admit(
            pool, store, 2, "Stored.Step2", "(n : Nat) : n + 0 = n := Stored.Step1 n", [first]
        )
        assert second.direct_dep_ids == (first.block_id,)
        assert pool.health()["cached_oleans"] > 0
        omega = admit(
            pool, store, 3, "Stored.Compare", "(a b : Nat) (h : a < b) : a + 1 ≤ b := by omega"
        )
        induction = admit(
            pool,
            store,
            4,
            "Stored.Induction",
            """(n : Nat) : 0 + n = n := by
  induction n with
  | zero => rfl
  | succ n ih => exact congrArg Nat.succ ih""",
        )
        assert store.verify_all_receipts(verify_olean_on_disk=True) == 4
        spec = tmp_path / "check.json"
        recheck(settings, store, [first, second, omega, induction], spec)
        retired = store.withdraw(first.const_name)
        assert set(retired.retired_const_names) == {"Stored.Step1", "Stored.Step2"}
        assert retired.surviving_active_count == 2
        recheck(settings, store, [omega, induction], spec)
        with pytest.raises(UnauthorizedBlockError):
            store.authorized_closure_refs(["Stored.Step1"])
        result = pool.verify_theorem(
            "Stored.Step3",
            "theorem Stored.Step3 (n : Nat) : n + 0 = n := Stored.Step1 n",
            authorized_stored=[first.to_stored_ref()],
            retired=store.retired_const_names(),
            emit=False,
        )
        assert not result.ok and result.stage == "firewall" and "retired" in result.error
        result = pool.verify_theorem(
            "Stored.Step1",
            "theorem Stored.Step1 : True := trivial",
            retired=store.retired_const_names(),
            emit=False,
        )
        assert not result.ok and result.stage == "firewall"
        result = pool.verify_theorem(
            "Stored.Step3", "theorem Stored.Step3 : 0 + 0 = 0 := Stored.Step1 0", emit=False
        )
        assert not result.ok and result.stage == "elab"


@pytest.mark.parametrize(
    "code",
    [
        "theorem Stored.X : False := by sorry",
        "theorem Stored.X : False := by admit",
        "axiom Stored.X : False",
        "theorem Stored.X : True := by native_decide",
        "theorem Stored.X : True := by decide +native",
        "protected theorem Stored.X : True := trivial",
        "theorem Stored.X : True := by run_tac trivial",
        "#eval 3",
        "set_option maxHeartbeats 0",
        "import Init",
        "theorem Stored.X : IO Unit = IO Unit := rfl",
        "theorem Stored.X : _root_.System.FilePath = System.FilePath := rfl",
        "open Lean.Meta\ntheorem Stored.X : True := trivial",
        "partial def Stored.X (n : Nat) : Nat := Stored.X n",
        "@[simp] theorem Stored.X : True := trivial",
        "private theorem Stored.X : True := trivial",
        "noncomputable theorem Stored.X : True := trivial",
        "theorem Stored.Y : True := trivial",
        "theorem Stored.X : True := trivial\ntheorem Stored.Y : True := trivial",
        "theorem Stored.X : True := trivial\n#exit",
        "theorem Stored.X : True := trivial\n--" + "π" * 32768,
    ],
    ids=lambda code: code[:48],
)
def test_firewall(pool, code):
    result = pool.verify_theorem("Stored.X", code, emit=False)
    assert not result.ok and result.stage == "firewall", result
    assert 0 < len(result.error) <= 2400


@pytest.mark.parametrize("name", ["X", "Stored.", "Stored..X", "Stored.X!", "Stored.π"])
def test_bad_ident(pool, name):
    result = pool.verify_theorem(name, "theorem Stored.X : True := trivial", emit=False)
    assert not result.ok and result.stage == "firewall"


def test_stages_and_nonemitting_verification(pool):
    for code, stage in [
        ("theorem Stored.X : True :=", "syntax"),
        ("theorem Stored.X : False := by trivial", "elab"),
        ("theorem Stored.X : True := trivial", "emit"),
    ]:
        result = pool.verify_theorem("Stored.X", code)
        assert not result.ok and result.stage == stage, result
    code = "open Nat\nuniverse u\nvariable {α : Type u}\ntheorem Stored.X (a : α) : a = a := by simp"
    result = pool.verify_theorem("Stored.X", code, emit=False)
    assert result.ok and "α" in result.pretty_type and result.olean_sha256 == "", result


def test_disabled_and_missing_binary(settings, tmp_path):
    for cfg in [replace(settings, lean_enabled=False), replace(settings, lean_bin=tmp_path / "missing")]:
        service = ChatVerifierPool(cfg)
        service.start()
        assert not service.health()["ready"] and service.daemon_error
        assert service.verify_theorem("Stored.X", "", emit=False).stage == "infra"
        service.close()


def test_paper_sandboxes_real_lean_daemon(pool, tmp_path):
    from backend.paper_sandbox import get_scenario, list_scenarios, probe_retired_block
    from backend.orchestrator import LeanState
    from backend.store_manager import SessionStoreManager

    scenarios = list_scenarios()
    assert {s.id for s in scenarios} == {
        "henon-chain",
        "withdrawal-diamond",
        "withdrawal-contract",
        "plausible-lie",
        "poisoned-firewall",
        "amm-tower",
        "frontier-2026",
        "quorum-safety",
        "horizon-20",
        "scale-100",
        "spec-change-impact",
        "swarm-lift",
        "risk-certificate",
        "verified-escrow",
        "verified-rbac-policy",
        "verified-packet-parser",
        "verified-compiler-opt",
        "exhaust-case-audit",
        "cryptographic-mod-arith",
        "scheduling-deadlock-free",
        "state-machine-liveness",
        "sorting-list-invariants",
        "phys-lorentz-invariance",
        "phys-carnot-thermo",
        "phys-landauer-cba",
        "phys-noether-symplectic",
        "phys-quantum-uncertainty",
        "phys-bell-chsh",
        "phys-lawson-fusion",
        "phys-schwarzschild-gr",
        "phys-maxwell-poynting",
        "phys-orbital-kepler",
        "phys-fluids-bernoulli",
        "phys-optics-snell",
        "phys-statmech-boltzmann",
        "phys-particle-conservation",
        "phys-condensed-supercond",
        # 36 Applied Vertical demos (6 verticals × 6 demos)
        "hw-sta-timing",
        "hw-tolerance-stack",
        "hw-structural-fos",
        "hw-thermal-margin",
        "hw-fifo-depth",
        "hw-power-rail-drop",
        "aero-drone-headwind",
        "aero-cobot-iso",
        "aero-rocket-dv",
        "aero-atc-separation",
        "aero-wing-load",
        "aero-landing-runway",
        "bio-infusion-pump",
        "bio-radiotherapy",
        "bio-renal-dosing",
        "bio-ventilator-pressure",
        "bio-blood-bank",
        "bio-pacemaker-rate",
        "eng-grid-n1",
        "eng-tieline-thermal",
        "eng-bms-thermal",
        "eng-ev-pack-balance",
        "eng-microgrid-island",
        "eng-solar-inverter",
        "ai-perm-lattice",
        "ai-spend-tree",
        "ai-tool-sandbox",
        "ai-context-window",
        "ai-rate-burst",
        "ai-quorum-approval",
        "zk-r1cs-range",
        "zk-merkle-depth",
        "ins-reinsurance-layers",
        "ins-solvency-ratio",
        "rf-link-budget",
        "rf-spectrum-guard",
        # 6 Guidance & Orbital Mechanics demos
        "gnc-hohmann-transfer",
        "gnc-zermelo-powered-descent",
        "gnc-prop-nav-intercept",
        "gnc-iss-rendezvous-koz",
        "gnc-attitude-slew-cmg",
        "gnc-orbital-conjunction",
        # 10 MIT CBA Innovations demos
        "cba-offline-puf",
        "cba-digital-materials",
        "cba-aqufp-zeptojoule",
        "cba-asynchronous-logic-automata",
        "cba-microfluidic-bubble-logic",
        "cba-kirigami-resch-shells",
        "cba-electropermanent-magnets",
        "cba-relative-robots-maxl",
        "cba-nmr-quantum-search",
        "cba-internet0-pan",
        # 2 Flagship Mega-Demos
        "mega-lunar-lander-stack",
        "mega-frontier-blueprint-swarm",
        # 4 CSLib (Lean CS Library) demos
        "cslib-auth-gate-dfa",
        "cslib-mutex-lts",
        "cslib-handshake-ccs",
        "cslib-verified-mergesort",
    }

    # Verify every theorem and expected rejection across all 22 scenarios through the real Lean 4.37.1 daemon
    for sc_idx, sc_summary in enumerate(scenarios, 1):
        spec = get_scenario(sc_summary.id)
        assert spec is not None
        sdir = tmp_path / spec.id
        with IncrementalVbmStore(sdir / "store.db", sdir) as store:
            blocks: dict[str, StoredBlock] = {}
            admitted_count = 0
            for idx, st in enumerate(spec.steps, 1):
                if st.expect_reject is not None:
                    rej = pool.verify_theorem(
                        st.const_name,
                        st.lean_code,
                        base_import="Init",
                        emit=False,
                    )
                    assert not rej.ok and rej.stage == st.expect_reject, f"{st.const_name}: expected reject@{st.expect_reject}, got {rej}"
                    continue
                dep_blocks = [blocks[d] for d in st.depends_on]
                slot = sc_idx * 200 + idx
                block_id = f"blk_{slot:016x}"
                mod = mod_name_for_block_id(block_id)
                out = store.olean_path_for(block_id)
                refs = store.authorized_closure_refs([d.const_name for d in dep_blocks])
                result = pool.verify_theorem(
                    st.const_name,
                    st.lean_code,
                    mod_name=mod,
                    out_olean=out,
                    base_import="Init",
                    direct_stored_mods=[d.mod_name for d in dep_blocks],
                    authorized_stored=refs,
                )
                assert result.ok and result.stage == "done", f"{st.const_name}: {result}"
                assert sorted(result.verdict["deps"]) == sorted(st.depends_on), f"{st.const_name}: {result.verdict['deps']}"
                blk = store.admit(
                    BlockAdmission(
                        family_id="chat",
                        slot=slot,
                        const_name=st.const_name,
                        statement=result.pretty_type,
                        block_id=block_id,
                        mod_name=mod,
                        olean_path=out,
                        olean_sha256=result.olean_sha256,
                        verdict=result.verdict,
                        recipe={"code": st.lean_code},
                        direct_dep_names=tuple(result.verdict["deps"]),
                    )
                )
                blocks[st.const_name] = blk
                admitted_count += 1
            assert store.verify_all_receipts(verify_olean_on_disk=True) == admitted_count

            # Check diamond withdrawal cascade explicitly
            if spec.id == "withdrawal-diamond":
                report = store.withdraw("Stored.WithdrawDemo_PremiseL", family_id="chat")
                assert sorted(report.retired_const_names) == [
                    "Stored.WithdrawDemo_LemmaA",
                    "Stored.WithdrawDemo_LemmaB",
                    "Stored.WithdrawDemo_PremiseL",
                    "Stored.WithdrawDemo_TheoremC",
                ]
                assert report.surviving_active_count == 1
                assert [b.const_name for b in store.list_active(family_id="chat")] == [
                    "Stored.WithdrawDemo_IndependentD"
                ]

            # Check 10-block AMM mid-tower withdrawal retires 6 and keeps 4 survivors
            if spec.id == "amm-tower":
                report = store.withdraw("Stored.Amm_QuoteFloorSafe", family_id="chat")
                assert sorted(report.retired_const_names) == [
                    "Stored.Amm_FeeAdjustedQuote",
                    "Stored.Amm_NoDrainSingle",
                    "Stored.Amm_NoDrainTwoHop",
                    "Stored.Amm_ProtocolSafety",
                    "Stored.Amm_QuoteFloorSafe",
                    "Stored.Amm_TwoHopInvariant",
                ]
                assert report.surviving_active_count == 4
                assert sorted(b.const_name for b in store.list_active(family_id="chat")) == [
                    "Stored.Amm_FeeNetLe",
                    "Stored.Amm_LpShareConservation",
                    "Stored.Amm_MulMono",
                    "Stored.Amm_ReservesPos",
                ]

            if spec.id == "horizon-20":
                report = store.withdraw("Stored.Horizon20_S10", family_id="chat")
                assert len(report.retired_const_names) == 11
                assert report.surviving_active_count == 9

            if spec.id == "scale-100":
                report = store.withdraw("Stored.Scale100_S050", family_id="chat")
                assert len(report.retired_const_names) == 51
                assert report.surviving_active_count == 49

            if spec.id == "cslib-auth-gate-dfa":
                report = store.withdraw("Stored.Cslib_AuthStepRevoke", family_id="chat")
                assert sorted(report.retired_const_names) == [
                    "Stored.Cslib_AuthRejectsAfterRevoke",
                    "Stored.Cslib_AuthStepRevoke",
                ]
                assert report.surviving_active_count == 6

            if spec.id == "cslib-mutex-lts":
                report = store.withdraw("Stored.Cslib_MutexStepSafe", family_id="chat")
                assert sorted(report.retired_const_names) == [
                    "Stored.Cslib_MutexDeadlockFree",
                    "Stored.Cslib_MutexSafetyInvariant",
                    "Stored.Cslib_MutexStepSafe",
                ]
                assert report.surviving_active_count == 5

            if spec.id == "cslib-handshake-ccs":
                report = store.withdraw("Stored.Cslib_HandshakeStepReq", family_id="chat")
                assert sorted(report.retired_const_names) == [
                    "Stored.Cslib_HandshakeCompleteExec",
                    "Stored.Cslib_HandshakeStepReq",
                ]
                assert report.surviving_active_count == 6

            if spec.id == "cslib-verified-mergesort":
                report = store.withdraw("Stored.Cslib_MergeSortWithinBudget", family_id="chat")
                assert sorted(report.retired_const_names) == [
                    "Stored.Cslib_MergeSortWithinBudget",
                    "Stored.Cslib_TwoShardMasterBudget",
                ]
                assert report.surviving_active_count == 6

    # Test real probe_retired_block against SessionStoreManager + real Lean daemon
    cfg = replace(pool.settings, data_dir=tmp_path / "probe_data")
    stores = SessionStoreManager(cfg)
    sid = "sandbox-probe-1"
    with IncrementalVbmStore(stores.session_dir(sid) / "store.db", stores.session_dir(sid)) as store:
        admit(pool, store, 9001, "Stored.WithdrawDemo_PremiseL", "(a b : Nat) (h : a ≤ b) : a + 1 ≤ b + 1 := Nat.succ_le_succ h")
    stores.withdraw(sid, const_name="Stored.WithdrawDemo_PremiseL")
    res = asyncio.run(
        probe_retired_block(
            sid,
            "Stored.WithdrawDemo_PremiseL",
            verifier=pool,
            lean_state=LeanState(ready=True),
            stores=stores,
        )
    )
    assert res.blocked is True and res.stage in ("firewall", "elab", "audit"), res

    # Test real run_what_if_surgery on risk-certificate (weakening 150% -> 100% margin)
    from backend.models import SandboxRunRequest
    from backend.paper_sandbox import run_what_if_surgery, stream_sandbox_turn
    from backend.gigalean import GigaLeanBridge

    wi_cfg = replace(pool.settings, data_dir=tmp_path / "whatif_data", gigalean_offline=True)
    wi_stores = SessionStoreManager(wi_cfg)
    wi_sid = "sandbox-whatif-1"
    wi_lock = asyncio.Lock()
    wi_giga = GigaLeanBridge(wi_cfg)

    async def _run_wi():
        req = SandboxRunRequest(session_id=wi_sid, scenario_id="risk-certificate", recipient_model="astra")
        async for _ev, _data in stream_sandbox_turn(
            req, verifier=pool, lean_state=LeanState(ready=True), gigalean=wi_giga, stores=wi_stores, session_lock=wi_lock
        ):
            pass
        resp = await run_what_if_surgery(
            wi_sid,
            "Stored.Risk_InitialMargin",
            "theorem Stored.Risk_InitialMargin (debt coll : Nat) (hpos : 0 < debt) (hm : 2 * debt ≤ 2 * coll) : debt < coll := by omega",
            verifier=pool,
            lean_state=LeanState(ready=True),
            stores=wi_stores,
            session_lock=wi_lock,
        )
        await wi_giga.close()
        return resp

    wi_res = asyncio.run(_run_wi())
    assert wi_res.root_ok is False and wi_res.root_stage == "elab", wi_res
    assert wi_res.retired_count == 4 and wi_res.surviving_unchanged_count == 2
    assert all(r.status == "skipped" for r in wi_res.results)

    # Test real run_what_if_surgery on verified-escrow (dropping net + f = amt breaks downstream transfers)
    es_sid = "sandbox-escrow-wi-1"
    es_lock = asyncio.Lock()

    async def _run_escrow_wi():
        req = SandboxRunRequest(session_id=es_sid, scenario_id="verified-escrow", recipient_model="astra")
        async for _ev, _data in stream_sandbox_turn(
            req, verifier=pool, lean_state=LeanState(ready=True), gigalean=wi_giga, stores=wi_stores, session_lock=es_lock
        ):
            pass
        resp = await run_what_if_surgery(
            es_sid,
            "Stored.Escrow_FeeSplitConserves",
            "theorem Stored.Escrow_FeeSplitConserves (amt fee net f : Nat)\n"
            "    (h : (if fee ≤ amt then some (amt - fee, fee) else none) = some (net, f)) :\n"
            "    f ≤ amt := by\n"
            "  split at h\n"
            "  · cases h\n"
            "    omega\n"
            "  · cases h",
            verifier=pool,
            lean_state=LeanState(ready=True),
            stores=wi_stores,
            session_lock=es_lock,
        )
        return resp

    es_res = asyncio.run(_run_escrow_wi())
    assert es_res.root_ok is True, es_res
    assert es_res.retired_count == 3 and es_res.surviving_unchanged_count == 2
    assert {r.old_const_name: r.status for r in es_res.results} == {
        "Stored.Escrow_AtomicTransfer": "broken",
        "Stored.Escrow_BatchConserves": "broken",
    }


def test_parallel_and_recovery(settings):
    service = ChatVerifierPool(replace(settings, lean_workers=2))
    service.start()

    async def concurrent():
        return await asyncio.gather(
            *(
                service.verify_theorem_async(
                    "Stored.X", "theorem Stored.X : 1 < 2 := by decide", emit=False
                )
                for _ in range(8)
            )
        )

    try:
        assert service.health()["ready"], service.daemon_error
        worker = service._idle[0]
        pid = worker.pid
        assert pid is not None
        os.kill(pid, signal.SIGSTOP)
        timeout = service.verify_theorem(
            "Stored.X", "theorem Stored.X : True := trivial", emit=False, timeout_s=0.1
        )
        assert not timeout.ok and timeout.stage == "infra"
        assert not worker.is_running
        assert all(outcome.ok for outcome in asyncio.run(concurrent()))
        assert worker.is_running and worker.pid != pid
    finally:
        service.close()
    assert not service.health()["ready"]


def test_autopilot_kernel_demos_real_lean_daemon(pool, tmp_path):
    from backend.autoresearch import AutopilotEngine
    from backend.llm import ApiKeys
    from backend.models import AutopilotMode, AutopilotStartRequest
    from backend.orchestrator import LeanState
    from backend.store_manager import SessionStoreManager

    cfg = replace(
        Settings.from_env(),
        data_dir=tmp_path / "ap_data",
        lean_enabled=True,
        base_mods=("Init",),
        use_global_cache=True,
    )
    stores = SessionStoreManager(cfg)
    engine = AutopilotEngine(cfg, pool, None, None, stores, lean_state=LeanState(ready=True))

    async def _run(challenge_id: str):
        req = AutopilotStartRequest(
            challenge_id=challenge_id,
            mode=AutopilotMode.KERNEL_DEMO,
            team_count=2,
            include_solo_baseline=True,
        )
        events = []
        async for ev in engine.stream_run(req, ApiKeys()):
            events.append(ev)
        return events

    expectations = [
        ("henon-radius", 6.0, 14.0),
        ("lyapunov-horizon", 7.0, 8.0),
        ("nicomachus-tower", None, None),
    ]
    for challenge_id, want_t1, want_solo in expectations:
        events = asyncio.run(_run(challenge_id))
        done = next(p for n, p in events if n == "autopilot.done")
        by_id = {t["team_id"]: t for t in done["teams"]}
        assert by_id["t1"]["solved"] is True, (challenge_id, by_id["t1"])
        assert by_id["t2"]["solved"] is True, (challenge_id, by_id["t2"])
        assert by_id["solo"]["solved"] is False, (challenge_id, by_id["solo"])
        if want_t1 is not None:
            assert by_id["t1"]["best_metric"] == want_t1
            assert by_id["solo"]["best_metric"] == want_solo
        assert by_id["t1"]["withdrawn_count"] >= 1
        assert by_id["t1"]["cross_model_relays"] >= 1
        assert not (cfg.global_store_dir / "store.db").exists()
        for team in done["teams"]:
            dag = stores.get_dag(team["session_id"])
            assert dag.active_count > 0
            assert dag.receipt_verified_count == dag.active_count + dag.withdrawn_count
            with IncrementalVbmStore(
                stores.session_dir(team["session_id"]) / "store.db",
                stores.session_dir(team["session_id"]),
            ) as st:
                assert st.verify_all_receipts(verify_olean_on_disk=True) == dag.active_count + dag.withdrawn_count


def test_safe_definition_and_abbrev_real_lean_daemon(pool, tmp_path):
    """Phase 2: safe def/abbrev compile to .olean, can be cited by theorems, withdraw cascades, unsafe rejected."""
    sdir = tmp_path / "defs"
    with IncrementalVbmStore(sdir / "store.db", sdir) as store:
        bid1 = f"blk_{101:016x}"
        mod1 = mod_name_for_block_id(bid1)
        out1 = store.olean_path_for(bid1)
        dres = pool.verify_theorem(
            "Stored.LyapMargin",
            "def Stored.LyapMargin (n : Nat) : Int := (n : Int) * (n : Int) - 5 * (n : Int) - 12",
            mod_name=mod1,
            out_olean=out1,
            base_import="Init",
        )
        assert dres.ok and dres.stage == "done", dres
        assert dres.verdict.get("decl_kind") == "definition"
        blk1 = store.admit(
            BlockAdmission(
                family_id="chat",
                slot=1,
                const_name="Stored.LyapMargin",
                statement=dres.pretty_type,
                block_id=bid1,
                mod_name=mod1,
                olean_path=out1,
                olean_sha256=dres.olean_sha256,
                verdict=dres.verdict,
                recipe={"decl_kind": "definition"},
            )
        )

        # abbrev support
        bid_ab = f"blk_{102:016x}"
        mod_ab = mod_name_for_block_id(bid_ab)
        out_ab = store.olean_path_for(bid_ab)
        ares = pool.verify_theorem(
            "Stored.MarginAlias",
            "abbrev Stored.MarginAlias (n : Nat) : Int := Stored.LyapMargin n",
            mod_name=mod_ab,
            out_olean=out_ab,
            base_import="Init",
            direct_stored_mods=[blk1.mod_name],
            authorized_stored=store.authorized_closure_refs(["Stored.LyapMargin"]),
        )
        assert ares.ok and ares.stage == "done", ares
        assert ares.verdict.get("decl_kind") == "definition"

        # Downstream theorem citing the admitted def
        bid2 = f"blk_{103:016x}"
        mod2 = mod_name_for_block_id(bid2)
        out2 = store.olean_path_for(bid2)
        refs = store.authorized_closure_refs(["Stored.LyapMargin"])
        tres = pool.verify_theorem(
            "Stored.LyapMarginAt7",
            "theorem Stored.LyapMarginAt7 : 0 < Stored.LyapMargin 7 := by decide",
            mod_name=mod2,
            out_olean=out2,
            base_import="Init",
            direct_stored_mods=[blk1.mod_name],
            authorized_stored=refs,
        )
        assert tres.ok and tres.stage == "done", tres
        assert "Stored.LyapMargin" in tres.verdict["deps"]
        store.admit(
            BlockAdmission(
                family_id="chat",
                slot=2,
                const_name="Stored.LyapMarginAt7",
                statement=tres.pretty_type,
                block_id=bid2,
                mod_name=mod2,
                olean_path=out2,
                olean_sha256=tres.olean_sha256,
                verdict=tres.verdict,
                recipe={"decl_kind": "theorem"},
                direct_dep_names=tuple(tres.verdict["deps"]),
            )
        )

        # Withdrawing def cascades cleanly to dependent theorem
        rep = store.withdraw("Stored.LyapMargin", family_id="chat")
        assert sorted(rep.retired_const_names) == ["Stored.LyapMargin", "Stored.LyapMarginAt7"]

    # Firewall rejects partial def, unsafe def, private def, and sorry inside def
    for bad_name, bad_code in (
        ("Stored.BadPartial", "partial def Stored.BadPartial (n : Nat) : Nat := Stored.BadPartial n"),
        ("Stored.BadUnsafe", "unsafe def Stored.BadUnsafe (n : Nat) : Nat := n"),
        ("Stored.BadPrivate", "private def Stored.BadPrivate (n : Nat) : Nat := n"),
        ("Stored.BadSorryDef", "def Stored.BadSorryDef : Nat := sorry"),
    ):
        rej = pool.verify_theorem(bad_name, bad_code, base_import="Init", emit=False)
        assert not rej.ok and rej.stage == "firewall", f"{bad_name}: {rej}"
