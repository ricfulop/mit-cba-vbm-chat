import Lean
import VbmV8.Common
import VbmV8.ElabSupport
import VbmV8.AuditCore

open Lean Meta Elab VbmV8

namespace VbmV8.ProbeDaemon

private structure ProbeItem where
  raw               : String
  allowed           : List String
  held              : NameSet
  retired           : NameSet
  route             : List (String × Nat)
  script            : String
  preview           : Bool
  enableOmega       : Bool
  enableCaseSupport : Bool

private def parseProbeItem (topRaw? : Option String) (topHeld topRetired : NameSet)
    (j : Json) : Except String ProbeItem := do
  let raw ← match ← getOptStr? j "raw" with
    | some r => pure r
    | none =>
      match topRaw? with
      | some r => pure r
      | none => throw "missing field 'raw' in probe item"
  let allowedArr ← getOptStrArray j "allowed"
  let heldArr ← getOptStrArray j "held"
  let retiredArr ← getOptStrArray j "retired"
  let held := if heldArr.isEmpty then topHeld else nameSetOfStrings heldArr
  let retired := if retiredArr.isEmpty then topRetired else nameSetOfStrings retiredArr
  let route ← parseRoute j "route"
  let script ← getStrField j "script"
  let preview ← getOptBool j "preview" false
  let enableOmega ← getOptBool j "enable_omega" false
  let enableCaseSupport ← getOptBool j "enable_case_support" false
  return {
    raw
    allowed := allowedArr.toList
    held
    retired
    route
    script
    preview
    enableOmega
    enableCaseSupport
  }

private def runProbeGoal (item : ProbeItem) : TermElabM Json := do
  let effAllowed ← if item.enableOmega then
    try
      checkOmegaOrigins
      for (pre, _) in item.route do guardSupportSource pre
      guardSupportSource item.script
      let omegaUsed ← scriptUsesOmega item.script
      pure (supportAllowed item.allowed omegaUsed)
    catch ex =>
      let msg ← ex.toMessageData.toString
      throwError "tactic support source rejected: {msg}"
  else
    for (pre, _) in item.route do
      if let .ok stx := Parser.runParserCategory (← getEnv) `tactic pre then
        if (← usesSafeOmega stx) then
          throwError "vbm_safe_omega disabled"
    if let .ok stx := Parser.runParserCategory (← getEnv) `tactic item.script then
      if (← usesSafeOmega stx) then
        throwError "vbm_safe_omega disabled"
    pure item.allowed
  let src := (← getEnv).checked.get
  let some t := src.find? item.raw.toName | throwError "unresolved target {item.raw}"
  if item.route.length > 2 then throwError "depth budget"
  let root ← mkFreshExprSyntheticOpaqueMVar t.type
  let mut g := root.mvarId!
  for (pre, i) in item.route do
    let gs ← branchGoals g pre
    let some next := gs[i]? | throwError "missing child"
    g := next
  if item.preview then
    let gs ← branchGoals g item.script
    let views ← gs.mapM branchView
    return Json.mkObj [("ok", toJson true), ("goals", toJson views)]
  let rest ← branchRun g item.script
  unless rest.isEmpty do
    let msg ← rest.take 2 |>.mapM fun m => m.withContext do return (← ppGoal m).pretty
    throwError "open goals\n{String.intercalate "\n" msg}"
  Term.synthesizeSyntheticMVarsNoPostponing
  g.withContext do
    let p ← instantiateMVars (mkMVar g)
    let mut xs := #[]
    for d in (← getLCtx) do xs := xs.push d.toExpr
    let proof ← mkLambdaFVars xs p
    let ty ← mkForallFVars xs (← instantiateMVars (← g.getType))
    if proof.hasMVar || proof.hasFVar || proof.hasSorry || ty.hasMVar || ty.hasFVar || ty.hasSorry then
      throwError "incomplete certificate"
    checkAllowedExposure src proof t.type effAllowed
    match ← (probeAuditFast src `Preview.check ty proof item.held item.retired item.enableCaseSupport).toBaseIO with
    | .ok row => return row
    | .error err => throwError "{err.toString}"

private def appendElapsed (j : Json) (elapsedNs : Nat) : Json :=
  match j with
  | .obj kvs => Json.mkObj ((kvs.toList) ++ [("elapsed_ns", toJson elapsedNs)])
  | other => other

private def handleProbeBatch (baseElabEnv : Environment) (opts : Options)
    (cacheRef : IO.Ref OleanCache) (req : Json)
    (nonce binarySha manifestSha : String) (reqStart : Nat) : IO Json := do
  let authorized ← match getOptStoredRefs req "authorized_stored" with
    | .ok a => pure a
    | .error e =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))] (some e)
  let stopOnFirstOk ← match getOptBool req "stop_on_first_ok" false with
    | .ok b => pure b
    | .error e =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))] (some e)
  let topRaw? ← match getOptStr? req "raw" with
    | .ok r => pure r
    | .error _ => pure none
  let topHeld := nameSetOfStrings ((getOptStrArray req "held").toOption.getD #[])
  let topRetired := nameSetOfStrings ((getOptStrArray req "retired").toOption.getD #[])
  let itemsJson ← match req.getObjVal? "items" with
    | .ok (.arr arr) => pure arr
    | .ok _ =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))] (some "field 'items' must be an array")
    | .error e =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))] (some e)
  let viewEnv ← match ← (buildViewEnv baseElabEnv cacheRef authorized false none).toBaseIO with
    | .ok env => pure env
    | .error err =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))] (some err.toString)
  let mut results : Array Json := #[]
  for itemJ in itemsJson do
    let itemStart ← IO.monoNanosNow
    let resJ : Json ← match parseProbeItem topRaw? topHeld topRetired itemJ with
      | .error e =>
        let itemElapsed := (← IO.monoNanosNow) - itemStart
        pure <| Json.mkObj [
          ("ok", toJson false),
          ("feedback", toJson (e.take 1200).toString),
          ("elapsed_ns", toJson itemElapsed)
        ]
      | .ok item =>
        match ← runTermElabM viewEnv opts (runProbeGoal item) with
        | .ok row =>
          let itemElapsed := (← IO.monoNanosNow) - itemStart
          pure (appendElapsed row itemElapsed)
        | .error msg =>
          let itemElapsed := (← IO.monoNanosNow) - itemStart
          pure <| Json.mkObj [
            ("ok", toJson false),
            ("feedback", toJson (msg.take 1200).toString),
            ("elapsed_ns", toJson itemElapsed)
          ]
    results := results.push resJ
    let isOk := (resJ.getObjValAs? Bool "ok").toOption.getD false
    if stopOnFirstOk && isOk then
      break
  let elapsed := (← IO.monoNanosNow) - reqStart
  return mkBaseReply nonce binarySha manifestSha true elapsed [("results", toJson results)]

end VbmV8.ProbeDaemon

open VbmV8.ProbeDaemon in
unsafe def main (args : List String) : IO Unit := do
  let stdinS ← IO.getStdin
  let stdoutS ← IO.getStdout
  let stderrS ← IO.getStderr
  let failFatal (msg : String) : IO Unit := do
    stderrS.putStr (msg ++ "\n")
    stderrS.flush
    IO.Process.exit 1
  let [elabModStr, expectedCommit, manifestSha, binarySha] := args
    | failFatal "usage: vbm-probe-daemon <elabMod> <expectedCommit> <manifestSha> <binarySha>"
  unless Lean.githash == expectedCommit do
    failFatal s!"lean commit mismatch: expected {expectedCommit}, got {Lean.githash}"
  let elabMods := parseNameCsv elabModStr
  if elabMods.isEmpty then
    failFatal "empty elabMod"
  try
    initSearchPath (← findSysroot)
    enableInitializersExecution
  catch ex =>
    failFatal s!"startup init failed: {ex.toString}"
  let opts := defaultElabOpts
  let baseElabEnv ← try
    let env ← importModules (elabMods.map fun m => { module := m }) opts
      (trustLevel := 0) (leakEnv := true) (loadExts := true)
    let env := env.setMainModule `Probe
    pure (ensureVbmTactics env)
  catch ex =>
    failFatal s!"failed to import elabMod {elabModStr}: {ex.toString}"
    unreachable!
  let elabConstCount := countConsts baseElabEnv.constants
  let cacheRef ← IO.mkRef ({} : OleanCache)
  repeat
    let frame? ← try
      readFrame stdinS
    catch ex =>
      failFatal s!"frame read error: {ex.toString}"
      unreachable!
    let some raw := frame? | break
    let reqStart ← IO.monoNanosNow
    let reqStr := match String.fromUTF8? raw with
      | some s => s
      | none => ""
    let req ← match Json.parse reqStr with
      | .ok j => pure j
      | .error e =>
        failFatal s!"malformed json frame: {e}"
        unreachable!
    let nonce := (getStrField req "nonce").toOption.getD ""
    let op := (getStrField req "op").toOption.getD ""
    let reply : Json ← match op with
      | "HEALTH_CHECK" =>
        let cache ← cacheRef.get
        let elapsed := (← IO.monoNanosNow) - reqStart
        pure <| mkBaseReply nonce binarySha manifestSha true elapsed [
          ("cached_oleans", toJson cache.size),
          ("base_const_count", toJson elabConstCount),
          ("elab_const_count", toJson elabConstCount)
        ]
      | "PROBE_BATCH" =>
        handleProbeBatch baseElabEnv opts cacheRef req nonce binarySha manifestSha reqStart
      | _ =>
        let elapsed := (← IO.monoNanosNow) - reqStart
        pure <| mkBaseReply nonce binarySha manifestSha false elapsed [] (some s!"unsupported probe op: {op}")
    try
      writeFrame stdoutS reply.compress.toUTF8
    catch ex =>
      failFatal s!"frame write error: {ex.toString}"
