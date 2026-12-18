import Lean
import VbmV8.Common
import VbmV8.AuditCore

open Lean VbmV8

namespace VbmV8.Recheck

private def parseExpectedReceipts (spec : Json) : Except String (Std.HashMap String Json) := do
  match spec.getObjVal? "expected_receipts" with
  | .error _ => return {}
  | .ok .null => return {}
  | .ok (.obj kvs) =>
    let mut m : Std.HashMap String Json := {}
    for (k, v) in kvs.toList do
      m := m.insert k v
    return m
  | .ok (.arr arr) =>
    let mut m : Std.HashMap String Json := {}
    for item in arr do
      let k ← getStrField item "key"
      m := m.insert k item
    return m
  | .ok other => throw s!"invalid expected_receipts: {other.compress}"

private def verifyReceiptMatch (expected actual : Json) : Except String Unit := do
  for field in ["type_hash", "body_hash"] do
    if let .ok (.str expVal) := expected.getObjVal? field then
      let actVal ← getStrField actual field
      unless actVal == expVal do
        throw s!"receipt mismatch on {field}: expected {expVal}, got {actVal}"
  for field in ["deps", "transitive", "axioms", "direct"] do
    if let .ok (.arr _) := expected.getObjVal? field then
      let expArr : Array String ← fromJson? (expected.getObjValD field)
      let actArr : Array String ← fromJson? (actual.getObjValD field)
      let expSorted := expArr.toList.mergeSort
      let actSorted := actArr.toList.mergeSort
      unless actSorted == expSorted do
        throw s!"receipt mismatch on {field}: expected {expSorted}, got {actSorted}"
  if let .ok (.num _) := expected.getObjVal? "closure" then
    let expN : Nat ← fromJson? (expected.getObjValD "closure")
    let actN : Nat ← fromJson? (actual.getObjValD "closure")
    unless actN == expN do
      throw s!"receipt mismatch on closure: expected {expN}, got {actN}"
  return ()

end VbmV8.Recheck

open VbmV8.Recheck in
unsafe def main (args : List String) : IO Unit := do
  let stdoutS ← IO.getStdout
  let stderrS ← IO.getStderr
  let failFatal (msg : String) : IO Unit := do
    stderrS.putStr (msg ++ "\n")
    stderrS.flush
    IO.Process.exit 1
  let totalStart ← IO.monoNanosNow
  let (posArgs, cliPruned) ← match splitPruneHeldFlag args with
    | .ok p => pure p
    | .error e =>
      failFatal e
      unreachable!
  let [elabModStr, kernelBaseCsv, expectedCommit, manifestSha, specJsonPath] := posArgs
    | failFatal "usage: vbm-recheck <elabMod> <kernelBaseModsCsv> <expectedCommit> <manifestSha> <specJsonPath> [--prune-held <heldCsv>]"
  unless Lean.githash == expectedCommit do
    failFatal s!"lean commit mismatch: expected {expectedCommit}, got {Lean.githash}"
  let specText ← try
    IO.FS.readFile (System.FilePath.mk specJsonPath)
  catch ex =>
    failFatal s!"failed to read spec {specJsonPath}: {ex.toString}"
    unreachable!
  let spec ← match Json.parse specText with
    | .ok j => pure j
    | .error e =>
      failFatal s!"malformed spec json: {e}"
      unreachable!
  let authorized ← match getOptStoredRefs spec "authorized_stored" with
    | .ok a => pure a
    | .error e => failFatal e; unreachable!
  let keys ← match getOptStrArray spec "keys" with
    | .ok ks => pure ks
    | .error e => failFatal e; unreachable!
  let heldArr ← match getOptStrArray spec "held" with
    | .ok hs => pure hs
    | .error e => failFatal e; unreachable!
  let retiredArr ← match getOptStrArray spec "retired" with
    | .ok rs => pure rs
    | .error e => failFatal e; unreachable!
  let permArr ← match getOptStrArray spec "permitted_prefix" with
    | .ok ps => pure ps
    | .error e => failFatal e; unreachable!
  let permPrefixes ← match getOptStrArray spec "permitted_prefix_prefixes" with
    | .ok ps => pure ps
    | .error e => failFatal e; unreachable!
  let enableCaseSupport ← match getOptBool spec "enable_case_support" false with
    | .ok b => pure b
    | .error e => failFatal e; unreachable!
  let specPrunedArr ← match getOptStrArray spec "prune_held" with
    | .ok ps => pure (ps.map String.toName)
    | .error e => failFatal e; unreachable!
  let expectedMap ← match parseExpectedReceipts spec with
    | .ok m => pure m
    | .error e => failFatal e; unreachable!
  let elabMods := parseNameCsv elabModStr
  let kernelBaseMods := parseNameCsv kernelBaseCsv
  if elabMods.isEmpty then failFatal "empty elabMod"
  if kernelBaseMods.isEmpty then failFatal "empty kernelBaseModsCsv"
  try
    initSearchPath (← findSysroot)
  catch ex =>
    failFatal s!"initSearchPath failed: {ex.toString}"
  let opts := defaultElabOpts
  let allPruned := cliPruned ++ specPrunedArr
  let baseKE ← try
    let upstreamEnv ← importModules (kernelBaseMods.map fun m => { module := m }) opts
      (trustLevel := 0) (leakEnv := true) (loadExts := false)
    let ke := upstreamEnv.toKernelEnv
    if allPruned.isEmpty then
      pure ke
    else
      let prunedSet := allPruned.foldl (init := ({} : NameSet)) fun s n => s.insert n
      pruneHeldFromBaseKE ke prunedSet
  catch ex =>
    failFatal s!"failed to load baseKE from {kernelBaseCsv}: {ex.toString}"
    unreachable!
  let baseElabEnv ← try
    importModules (elabMods.map fun m => { module := m }) opts
      (trustLevel := 0) (leakEnv := true) (loadExts := false)
  catch ex =>
    failFatal s!"failed to load elabMod {elabModStr}: {ex.toString}"
    unreachable!
  let baseConstCount := countConsts baseKE.constants
  let elabConstCount := countConsts baseElabEnv.constants
  let held := nameSetOfStrings heldArr
  let retired := nameSetOfStrings retiredArr
  let permittedPrefix := nameSetOfStrings permArr
  let mut authorizedNames : NameSet := {}
  let mut topErr? : Option String := none
  for ref in authorized do
    if retired.contains ref.constName then
      topErr? := some s!"retired theorem in authorized_stored: {ref.constName}"
    authorizedNames := authorizedNames.insert ref.constName
  let cacheRef ← IO.mkRef ({} : OleanCache)
  let pinnedRef ← IO.mkRef (#[] : Array CompactedRegion)
  let mut results : Array Json := #[]
  let mut allOk := topErr?.isNone
  if allOk then
    match ← (buildViewEnv baseElabEnv cacheRef authorized true (some pinnedRef)).toBaseIO with
    | .error err =>
      allOk := false
      topErr? := some err.toString
    | .ok viewEnv =>
      for r in retired do
        if (viewEnv.find? r).isSome then
          allOk := false
          topErr? := some s!"retired theorem still in scope {r}"
      if allOk then
        let src := viewEnv.checked.get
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
                  permittedPrefix permPrefixes authorizedNames enableCaseSupport).toBaseIO with
                | .error err =>
                  allOk := false
                  let kNs := (← IO.monoNanosNow) - itemStart
                  pure <| Json.mkObj [
                    ("ok", toJson false),
                    ("key", toJson key),
                    ("error", toJson err.toString),
                    ("kernel_ns", toJson kNs)
                  ]
                | .ok audited =>
                  let kNs := (← IO.monoNanosNow) - itemStart
                  match expectedMap[key]? with
                  | none =>
                    pure <| Json.mkObj [
                      ("ok", toJson true),
                      ("key", toJson key),
                      ("verdict", audited.verdict),
                      ("overlay_size", toJson audited.overlaySize),
                      ("kernel_ns", toJson kNs)
                    ]
                  | some expReceipt =>
                    match verifyReceiptMatch expReceipt audited.verdict with
                    | .ok () =>
                      pure <| Json.mkObj [
                        ("ok", toJson true),
                        ("key", toJson key),
                        ("verdict", audited.verdict),
                        ("overlay_size", toJson audited.overlaySize),
                        ("kernel_ns", toJson kNs)
                      ]
                    | .error msg =>
                      allOk := false
                      pure <| Json.mkObj [
                        ("ok", toJson false),
                        ("key", toJson key),
                        ("verdict", audited.verdict),
                        ("error", toJson msg),
                        ("overlay_size", toJson audited.overlaySize),
                        ("kernel_ns", toJson kNs)
                      ]
          results := results.push resJ
  let elapsed := (← IO.monoNanosNow) - totalStart
  let absentSorted := retiredArr.toList.mergeSort
  let mut fields : List (String × Json) := [
    ("lean_commit", toJson Lean.githash),
    ("base_manifest_sha256", toJson manifestSha),
    ("ok", toJson allOk),
    ("elapsed_ns", toJson elapsed),
    ("base_const_count", toJson baseConstCount),
    ("elab_const_count", toJson elabConstCount),
    ("results", toJson results),
    ("absent", toJson absentSorted)
  ]
  if let some e := topErr? then
    fields := fields ++ [("error", toJson e)]
  else if !allOk then
    fields := fields ++ [("error", toJson "one or more keys failed recheck")]
  stdoutS.putStr ((Json.mkObj fields).compress ++ "\n")
  stdoutS.flush
  if !allOk then
    IO.Process.exit 1
