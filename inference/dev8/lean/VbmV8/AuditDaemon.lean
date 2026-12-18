import Lean
import VbmV8.Common
import VbmV8.ElabSupport
import VbmV8.AuditCore

open Lean Meta Elab VbmV8

namespace VbmV8.AuditDaemon

private structure AuditRequest where
  authorized             : Array StoredRef
  raw                    : String
  ident                  : String
  blockId                : String
  modName                : String
  baseImport             : String
  directStoredMods       : Array String
  outOlean               : String
  allowed                : List String
  held                   : NameSet
  retired                : NameSet
  permittedPrefix        : NameSet
  permittedPrefixPrefixes : Array String
  script                 : String
  enableCaseSupport      : Bool
  enableOmega            : Bool
  isRef                  : Bool
  change                 : Bool
  expandAll              : Bool
  rename                 : List (String × String × Bool)
  expectedTypeHash?      : Option String
  expectedBodyHash?      : Option String
  expectedDeps?          : Option (Array String)

private def parseAuditRequest (req : Json) : Except String AuditRequest := do
  let authorized ← getOptStoredRefs req "authorized_stored"
  let raw ← getStrField req "raw"
  let ident ← getStrField req "ident"
  let blockId ← getOptStr req "block_id" ""
  let modName ← getStrField req "mod_name"
  let baseImport ← getOptStr req "base_import" ""
  let directStoredMods ← getOptStrArray req "direct_stored_mods"
  let outOlean ← getStrField req "out_olean" (some "emit_path")
  let allowedArr ← getOptStrArray req "allowed"
  let heldArr ← getOptStrArray req "held"
  let retiredArr ← getOptStrArray req "retired"
  let permArr ← getOptStrArray req "permitted_prefix"
  let permPrefixes ← getOptStrArray req "permitted_prefix_prefixes"
  let script ← getOptStr req "script" ""
  let enableCaseSupport ← getOptBool req "enable_case_support" false
  let enableOmega ← getOptBool req "enable_omega" false
  let isRef ← getOptBool req "is_ref" false
  let change ← getOptBool req "change" false
  let expandAll ← getOptBool req "expand_all" false
  let rename ← parseRename req "rename"
  let expectedTypeHash? ← getOptStr? req "expected_type_hash"
  let expectedBodyHash? ← getOptStr? req "expected_body_hash"
  let expectedDeps? ← getOptStrArray? req "expected_deps"
  return {
    authorized
    raw
    ident
    blockId
    modName
    baseImport
    directStoredMods
    outOlean
    allowed := allowedArr.toList
    held := nameSetOfStrings heldArr
    retired := nameSetOfStrings retiredArr
    permittedPrefix := nameSetOfStrings permArr
    permittedPrefixPrefixes := permPrefixes
    script
    enableCaseSupport
    enableOmega
    isRef
    change
    expandAll
    rename
    expectedTypeHash?
    expectedBodyHash?
    expectedDeps?
  }

private def elaborateCandidate (ar : AuditRequest) :
    TermElabM (Kernel.Environment × Name × Expr × Expr × List Name) := do
  let src := (← getEnv).checked.get
  let some tgt := src.find? ar.raw.toName | throwError "unresolved reference {ar.raw}"
  let name := ar.ident.toName
  let ty := if ar.change then mkForall `pre .default (mkConst ``True) tgt.type else tgt.type
  let p0 ← if ar.isRef then
    if ar.enableOmega then
      throwError "support adapter requires model mode"
    replayTerm tgt ar.rename ar.expandAll
  else
    let effAllowed ← if ar.enableOmega then
      if ar.expandAll || !ar.rename.isEmpty then
        throwError "support adapter requires model mode"
      checkOmegaOrigins
      guardSupportSource ar.script
      let omegaUsed ← scriptUsesOmega ar.script
      pure (supportAllowed ar.allowed omegaUsed)
    else
      if let .ok stx := Parser.runParserCategory (← getEnv) `tactic ar.script then
        if (← usesSafeOmega stx) then
          throwError "vbm_safe_omega disabled"
      pure ar.allowed
    let proof ← prove tgt.type ar.script
    checkAllowedExposure src proof tgt.type effAllowed
    pure proof
  let p := if ar.change then mkLambda `pre .default (mkConst ``True) p0 else p0
  return (src, name, ty, p, tgt.levelParams)

private def handleAuditAndEmit (baseKE : Kernel.Environment) (baseElabEnv : Environment)
    (opts : Options) (cacheRef : IO.Ref OleanCache) (req : Json)
    (nonce binarySha manifestSha : String) (reqStart : Nat) : IO Json := do
  let ar ← match parseAuditRequest req with
    | .ok a => pure a
    | .error e =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [] (some e)
  let mut authorizedNames : NameSet := {}
  for ref in ar.authorized do
    if ar.retired.contains ref.constName then
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [] (some s!"retired theorem in authorized_stored: {ref.constName}")
    authorizedNames := authorizedNames.insert ref.constName
  if ar.retired.contains ar.ident.toName then
    let elapsed := (← IO.monoNanosNow) - reqStart
    return mkBaseReply nonce binarySha manifestSha false elapsed [] (some s!"target ident is retired: {ar.ident}")
  let viewEnv ← match ← (buildViewEnv baseElabEnv cacheRef ar.authorized false none).toBaseIO with
    | .ok env => pure env
    | .error err =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [] (some err.toString)
  for r in ar.retired do
    if (viewEnv.find? r).isSome then
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [] (some s!"retired theorem still in scope {r}")
  -- Stage 1: Independent elaboration
  let elabStart ← IO.monoNanosNow
  let elabRes ← runTermElabM viewEnv opts (elaborateCandidate ar)
  let elabNs := (← IO.monoNanosNow) - elabStart
  let (src, name, ty, p, levelParams) ← match elabRes with
    | .ok v => pure v
    | .error msg =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("elab_ns", toJson elabNs)] (some msg)
  -- Stage 2: Independent T0 kernel audit against baseKE + overlay
  let kernelStart ← IO.monoNanosNow
  let auditRes ← (auditAgainstBase baseKE src name ty p levelParams ar.held ar.retired
    ar.permittedPrefix ar.permittedPrefixPrefixes authorizedNames ar.enableCaseSupport).toBaseIO
  let kernelNs := (← IO.monoNanosNow) - kernelStart
  let audited ← match auditRes with
    | .ok a => pure a
    | .error err =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [
        ("elab_ns", toJson elabNs),
        ("kernel_ns", toJson kernelNs)
      ] (some err.toString)
  -- Verify optional expected hashes / deps before writing .olean
  if let some expTy := ar.expectedTypeHash? then
    unless audited.typeHash == expTy do
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [
        ("elab_ns", toJson elabNs), ("kernel_ns", toJson kernelNs)
      ] (some s!"type_hash mismatch: expected {expTy}, got {audited.typeHash}")
  if let some expBody := ar.expectedBodyHash? then
    unless audited.bodyHash == expBody do
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [
        ("elab_ns", toJson elabNs), ("kernel_ns", toJson kernelNs)
      ] (some s!"body_hash mismatch: expected {expBody}, got {audited.bodyHash}")
  if let some expDeps := ar.expectedDeps? then
    let expSorted := expDeps.toList.mergeSort
    unless audited.usedDeps == expSorted do
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [
        ("elab_ns", toJson elabNs), ("kernel_ns", toJson kernelNs)
      ] (some s!"deps mismatch: expected {expSorted}, got {audited.usedDeps}")
  -- Stage 3: Emit immutable single-theorem .olean
  let emitStart ← IO.monoNanosNow
  let baseImport? : Option Name := if ar.baseImport.isEmpty then none else some ar.baseImport.toName
  let directModNames := ar.directStoredMods.map String.toName
  let emitRes ← (emitStoredOlean ar.modName.toName baseImport? directModNames
    audited.certified (System.FilePath.mk ar.outOlean) nonce).toBaseIO
  let emitNs := (← IO.monoNanosNow) - emitStart
  match emitRes with
  | .error err =>
    let elapsed := (← IO.monoNanosNow) - reqStart
    return mkBaseReply nonce binarySha manifestSha false elapsed [
      ("elab_ns", toJson elabNs), ("kernel_ns", toJson kernelNs), ("emit_ns", toJson emitNs)
    ] (some s!"emit failed: {err.toString}")
  | .ok oleanSha =>
    let elapsed := (← IO.monoNanosNow) - reqStart
    return mkBaseReply nonce binarySha manifestSha true elapsed [
      ("verdict", audited.verdict),
      ("olean_sha256", toJson oleanSha),
      ("overlay_size", toJson audited.overlaySize),
      ("elab_ns", toJson elabNs),
      ("kernel_ns", toJson kernelNs),
      ("emit_ns", toJson emitNs)
    ]

private def handleRecheckBatch (baseKE : Kernel.Environment) (baseElabEnv : Environment)
    (cacheRef : IO.Ref OleanCache) (pinnedRef : IO.Ref (Array CompactedRegion)) (req : Json)
    (nonce binarySha manifestSha : String) (reqStart : Nat) : IO Json := do
  let authorized ← match getOptStoredRefs req "authorized_stored" with
    | .ok a => pure a
    | .error e =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))] (some e)
  let keys ← match getOptStrArray req "keys" with
    | .ok ks => pure ks
    | .error e =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))] (some e)
  let held := nameSetOfStrings ((getOptStrArray req "held").toOption.getD #[])
  let retiredArr := (getOptStrArray req "retired").toOption.getD #[]
  let retired := nameSetOfStrings retiredArr
  let permittedPrefix := nameSetOfStrings ((getOptStrArray req "permitted_prefix").toOption.getD #[])
  let permittedPrefixPrefixes := (getOptStrArray req "permitted_prefix_prefixes").toOption.getD #[]
  let enableCaseSupport := (getOptBool req "enable_case_support" false).toOption.getD false
  let mut authorizedNames : NameSet := {}
  for ref in authorized do
    if retired.contains ref.constName then
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))]
        (some s!"retired theorem in authorized_stored: {ref.constName}")
    authorizedNames := authorizedNames.insert ref.constName
  -- Load every authorized_stored .olean fresh from disk (bypassing cache, verifying SHA-256).
  let viewEnv ← match ← (buildViewEnv baseElabEnv cacheRef authorized true (some pinnedRef)).toBaseIO with
    | .ok env => pure env
    | .error err =>
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))] (some err.toString)
  for r in retired do
    if (viewEnv.find? r).isSome then
      let elapsed := (← IO.monoNanosNow) - reqStart
      return mkBaseReply nonce binarySha manifestSha false elapsed [("results", toJson (#[] : Array Json))]
        (some s!"retired theorem still in scope {r}")
  let src := viewEnv.checked.get
  let mut results : Array Json := #[]
  let mut allOk := true
  for key in keys do
    let itemStart ← IO.monoNanosNow
    let resJ ← match src.find? key.toName with
      | none =>
        allOk := false
        let kNs := (← IO.monoNanosNow) - itemStart
        pure <| Json.mkObj [
          ("ok", toJson false),
          ("key", toJson key),
          ("error", toJson s!"missing persistent block {key}"),
          ("kernel_ns", toJson kNs)
        ]
      | some c =>
        match c.value? true with
        | none =>
          allOk := false
          let kNs := (← IO.monoNanosNow) - itemStart
          pure <| Json.mkObj [
            ("ok", toJson false),
            ("key", toJson key),
            ("error", toJson s!"proof inaccessible {key}"),
            ("kernel_ns", toJson kNs)
          ]
        | some p =>
          match ← (auditAgainstBase baseKE src c.name c.type p c.levelParams held retired
            permittedPrefix permittedPrefixPrefixes authorizedNames enableCaseSupport).toBaseIO with
          | .ok audited =>
            let kNs := (← IO.monoNanosNow) - itemStart
            pure <| Json.mkObj [
              ("ok", toJson true),
              ("key", toJson key),
              ("verdict", audited.verdict),
              ("overlay_size", toJson audited.overlaySize),
              ("kernel_ns", toJson kNs)
            ]
          | .error err =>
            allOk := false
            let kNs := (← IO.monoNanosNow) - itemStart
            pure <| Json.mkObj [
              ("ok", toJson false),
              ("key", toJson key),
              ("error", toJson err.toString),
              ("kernel_ns", toJson kNs)
            ]
    results := results.push resJ
  let elapsed := (← IO.monoNanosNow) - reqStart
  let absentSorted := retiredArr.toList.mergeSort
  return mkBaseReply nonce binarySha manifestSha allOk elapsed [
    ("results", toJson results),
    ("absent", toJson absentSorted)
  ] (if allOk then none else some "one or more keys failed recheck")

end VbmV8.AuditDaemon

open VbmV8.AuditDaemon in
unsafe def main (args : List String) : IO Unit := do
  let stdinS ← IO.getStdin
  let stdoutS ← IO.getStdout
  let stderrS ← IO.getStderr
  let failFatal (msg : String) : IO Unit := do
    stderrS.putStr (msg ++ "\n")
    stderrS.flush
    IO.Process.exit 1
  let (posArgs, prunedHeldArr) ← match splitPruneHeldFlag args with
    | .ok p => pure p
    | .error e =>
      failFatal e
      unreachable!
  let [elabModStr, kernelBaseCsv, expectedCommit, manifestSha, binarySha] := posArgs
    | failFatal "usage: vbm-audit-daemon <elabMod> <kernelBaseModsCsv> <expectedCommit> <manifestSha> <binarySha> [--prune-held <heldCsv>]"
  unless Lean.githash == expectedCommit do
    failFatal s!"lean commit mismatch: expected {expectedCommit}, got {Lean.githash}"
  let elabMods := parseNameCsv elabModStr
  let kernelBaseMods := parseNameCsv kernelBaseCsv
  if elabMods.isEmpty then
    failFatal "empty elabMod"
  if kernelBaseMods.isEmpty then
    failFatal "empty kernelBaseModsCsv"
  try
    initSearchPath (← findSysroot)
  catch ex =>
    failFatal s!"startup init failed: {ex.toString}"
  let opts := defaultElabOpts
  let baseKE ← try
    let upstreamEnv ← importModules (kernelBaseMods.map fun m => { module := m }) opts
      (trustLevel := 0) (leakEnv := true) (loadExts := false)
    let ke := upstreamEnv.toKernelEnv
    if prunedHeldArr.isEmpty then
      pure ke
    else
      let prunedSet := prunedHeldArr.foldl (init := ({} : NameSet)) fun s n => s.insert n
      pruneHeldFromBaseKE ke prunedSet
  catch ex =>
    failFatal s!"failed to build baseKE from {kernelBaseCsv}: {ex.toString}"
    unreachable!
  let baseElabEnv ← try
    -- `importModules` calls `withImporting` which resets `runInitializersRef := false` in `finally`.
    -- Enable initializers immediately before the `loadExts := true` import.
    enableInitializersExecution
    let env ← importModules (elabMods.map fun m => { module := m }) opts
      (trustLevel := 0) (leakEnv := true) (loadExts := true)
    let env := env.setMainModule `AuditDaemon
    pure (ensureVbmTactics env)
  catch ex =>
    failFatal s!"failed to import elabMod {elabModStr}: {ex.toString}"
    unreachable!
  let baseConstCount := countConsts baseKE.constants
  let elabConstCount := countConsts baseElabEnv.constants
  let cacheRef ← IO.mkRef ({} : OleanCache)
  let pinnedRef ← IO.mkRef (#[] : Array CompactedRegion)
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
          ("base_const_count", toJson baseConstCount),
          ("elab_const_count", toJson elabConstCount)
        ]
      | "AUDIT_AND_EMIT" =>
        handleAuditAndEmit baseKE baseElabEnv opts cacheRef req nonce binarySha manifestSha reqStart
      | "RECHECK_BATCH" =>
        handleRecheckBatch baseKE baseElabEnv cacheRef pinnedRef req nonce binarySha manifestSha reqStart
      | _ =>
        let elapsed := (← IO.monoNanosNow) - reqStart
        pure <| mkBaseReply nonce binarySha manifestSha false elapsed [] (some s!"unsupported audit op: {op}")
    try
      writeFrame stdoutS reply.compress.toUTF8
    catch ex =>
      failFatal s!"frame write error: {ex.toString}"
