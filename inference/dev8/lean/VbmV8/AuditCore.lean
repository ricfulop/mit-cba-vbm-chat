import Lean
import VbmV8.Common

namespace VbmV8
open Lean

def allowedAxioms : List Name := [`propext, `Classical.choice, `Quot.sound]

def closureExact (src : Kernel.Environment) (roots : List Name) :
    IO (Std.HashMap Name ConstantInfo) := do
  let mut acc : Std.HashMap Name ConstantInfo := {}
  let mut stack := roots
  while !stack.isEmpty do
    let n := stack.head!
    stack := stack.tail!
    if acc.contains n then continue
    let some v := src.find? n | throw <| IO.userError s!"unknown {n}"
    acc := acc.insert n v
    stack := v.getUsedConstantsAsSet.toList ++ stack
    match v with
    | .inductInfo i => stack := i.all ++ stack
    | .quotInfo _   => stack := `Eq :: stack
    | _             => pure ()
  return acc

def onlyInCaseInstance (deps : Std.HashMap Name ConstantInfo)
    (roots : List Name) (ty : Expr) : Bool := Id.run do
  if !(deps.contains `Classical.propDecidable) then return false
  if [294043310, 1857147643].contains (hash ty) then return false
  for (n, t, b) in [(`Classical.propDecidable, 1208147282, 2348968908),
                    (`Classical.em, 294043310, 4078598877), (`mt, 1857147643, 598723558)] do
    let some info := deps[n]? | return false
    let some proof := info.value? true | return false
    if hash info.type != t || hash proof != b then return false
  let mut seen : NameSet := {}
  let mut stack := roots
  while !stack.isEmpty do
    let n := stack.head!
    stack := stack.tail!
    if n == `Classical.em || n == `mt then return false
    if n == `Classical.propDecidable || seen.contains n then continue
    let some c := deps[n]? | return false
    seen := seen.insert n
    stack := c.getUsedConstantsAsSet.toList ++ stack
    match c with
    | .inductInfo i => stack := i.all ++ stack
    | .quotInfo _ => stack := `Eq :: stack
    | _ => pure ()
  return true

def matchesAnyPrefix (k : Name) (prefixes : Array String) : Bool :=
  if prefixes.isEmpty then false
  else
    let s := k.toString
    prefixes.any fun p => !p.isEmpty && s.startsWith p

def completeOverlay (baseKE src : Kernel.Environment)
    (seed : Std.HashMap Name ConstantInfo)
    (held retired : NameSet) (caseSupport : Bool) : IO (Std.HashMap Name ConstantInfo) := do
  let mut overlay : Std.HashMap Name ConstantInfo := {}
  let mut stack : List Name := seed.fold (init := []) fun acc k _ => k :: acc
  while !stack.isEmpty do
    let n := stack.head!
    stack := stack.tail!
    if overlay.contains n then continue
    let some c := src.find? n | throw <| IO.userError s!"unknown overlay constant {n}"
    if let some cBase := baseKE.find? n then
      unless c == cBase do throw <| IO.userError s!"base constant tampered {n}"
      let exceptionForCase := caseSupport && (n == `Classical.em || n == `mt)
      if held.contains n && !exceptionForCase then
        throw <| IO.userError s!"excluded dependency {n}"
      if retired.contains n then
        throw <| IO.userError s!"retired dependency {n}"
      if cBase.isAxiom && !allowedAxioms.contains n then
        throw <| IO.userError s!"axiom rejected {n}"
      continue
    overlay := overlay.insert n c
    stack := c.getUsedConstantsAsSet.toList ++ stack
    match c with
    | .inductInfo i => stack := i.all ++ i.ctors ++ stack
    | .ctorInfo k   => stack := k.induct :: stack
    | .recInfo r    => stack := r.all ++ stack
    | _             => pure ()
  return overlay

def pruneHeldFromBaseKE (baseKE : Kernel.Environment) (held : NameSet) : IO Kernel.Environment := do
  if held.isEmpty then
    return baseKE
  let mut hasAny := false
  for h in held do
    if (baseKE.find? h).isSome then
      hasAny := true
      break
  if !hasAny then
    return baseKE
  -- Reverse adjacency graph over baseKE so we find all constants depending on `held` in O(|V|+|E|).
  let mut revEdges : Std.HashMap Name (Array Name) := {}
  let addRev (m : Std.HashMap Name (Array Name)) (dep user : Name) : Std.HashMap Name (Array Name) :=
    match m[dep]? with
    | some arr => m.insert dep (arr.push user)
    | none => m.insert dep #[user]
  for (n, c) in baseKE.constants do
    let mut deps := c.getUsedConstantsAsSet
    match c with
    | .inductInfo i =>
      for a in i.all do deps := deps.insert a
      for ct in i.ctors do deps := deps.insert ct
    | .ctorInfo ci => deps := deps.insert ci.induct
    | .recInfo r =>
      for a in r.all do deps := deps.insert a
    | .quotInfo _ => deps := deps.insert `Eq
    | _ => pure ()
    for d in deps do
      revEdges := addRev revEdges d n
  let mut bad : NameSet := {}
  let mut queue : List Name := held.toList
  while !queue.isEmpty do
    let cur := queue.head!
    queue := queue.tail!
    if bad.contains cur then continue
    bad := bad.insert cur
    if let some users := revEdges[cur]? then
      for u in users do
        if !bad.contains u then
          queue := u :: queue
  let mut kept : Std.HashMap Name ConstantInfo := {}
  for (n, c) in baseKE.constants do
    if bad.contains n then continue
    if c.isUnsafe || c.isPartial then continue
    if let .quotInfo _ := c then
      if n != `Quot then continue
    kept := kept.insert n c
  let empty ← mkEmptyEnvironment 0
  empty.toKernelEnv.replay kept

def probeAuditFast (src : Kernel.Environment) (n : Name) (ty p : Expr)
    (held retired : NameSet) (enableCaseSupport : Bool) : IO Json := do
  if p.hasFVar || p.hasMVar || p.hasSorry || ty.hasFVar || ty.hasMVar || ty.hasSorry then
    throw <| IO.userError "incomplete proof or type"
  let direct := p.getUsedConstants.toList
  let roots := ty.getUsedConstants.toList ++ direct
  let deps ← closureExact src roots
  let caseSupport := enableCaseSupport && held.contains `Classical.em && held.contains `mt &&
    onlyInCaseInstance deps roots ty
  let mut axs : List String := []
  let mut prior : List String := []
  for (k, c) in deps do
    let exceptionForCase := caseSupport && (k == `Classical.em || k == `mt)
    if k == n || (held.contains k && !exceptionForCase) then
      throw <| IO.userError s!"excluded dependency {k}"
    if retired.contains k then
      throw <| IO.userError s!"retired dependency {k}"
    if k.getRoot == `Stored then
      prior := k.toString :: prior
    if c.isAxiom then
      unless allowedAxioms.contains k do
        throw <| IO.userError s!"axiom rejected {k}"
      axs := k.toString :: axs
  let used := direct.filter (·.getRoot == `Stored)
  let extra := if caseSupport then [("classical_support", toJson true)] else []
  return Json.mkObj <| extra ++ [
    ("ok", toJson true),
    ("key", toJson n.toString),
    ("direct", toJson ((direct.map (·.toString)).mergeSort)),
    ("deps", toJson ((used.map (·.toString)).mergeSort)),
    ("transitive", toJson prior.mergeSort),
    ("axioms", toJson axs.mergeSort),
    ("closure", toJson deps.size),
    ("type_hash", toJson (toString (hash ty))),
    ("body_hash", toJson (toString (hash p)))
  ]

structure AuditResult where
  verdict     : Json
  certified   : ConstantInfo
  overlaySize : Nat
  typeHash    : String
  bodyHash    : String
  usedDeps    : List String

def auditAgainstBase (baseKE src : Kernel.Environment) (n : Name) (ty p : Expr)
    (pars : List Name) (held retired permittedPrefix : NameSet)
    (permittedPrefixPrefixes : Array String) (authorizedStored : NameSet)
    (enableCaseSupport : Bool) : IO AuditResult := do
  if p.hasFVar || p.hasMVar || p.hasSorry || ty.hasFVar || ty.hasMVar || ty.hasSorry then
    throw <| IO.userError "incomplete proof or type"
  let direct := p.getUsedConstants.toList
  let roots := ty.getUsedConstants.toList ++ direct
  let deps ← closureExact src roots
  let caseSupport := enableCaseSupport && held.contains `Classical.em && held.contains `mt &&
    onlyInCaseInstance deps roots ty
  let mut axs : List String := []
  let mut prior : List String := []
  let mut overlaySeed : Std.HashMap Name ConstantInfo := {}
  for (k, c) in deps do
    let exceptionForCase := caseSupport && (k == `Classical.em || k == `mt)
    if k == n || (held.contains k && !exceptionForCase) then
      throw <| IO.userError s!"excluded dependency {k}"
    if retired.contains k then
      throw <| IO.userError s!"retired dependency {k}"
    if k.getRoot == `Stored then
      unless authorizedStored.contains k do
        throw <| IO.userError s!"unauthorized stored dependency {k}"
      prior := k.toString :: prior
    if c.isAxiom then
      unless allowedAxioms.contains k do
        throw <| IO.userError s!"axiom rejected {k}"
      axs := k.toString :: axs
    if let some cBase := baseKE.find? k then
      unless c == cBase do
        throw <| IO.userError s!"base constant tampered {k}"
    else
      overlaySeed := overlaySeed.insert k c
  let overlay ← completeOverlay baseKE src overlaySeed held retired caseSupport
  for (k, c) in overlay do
    let exceptionForCase := caseSupport && (k == `Classical.em || k == `mt)
    if k == n || (held.contains k && !exceptionForCase) || retired.contains k then
      throw <| IO.userError s!"excluded overlay dependency {k}"
    if c.isAxiom && !allowedAxioms.contains k then
      throw <| IO.userError s!"axiom rejected in overlay {k}"
    if c.isUnsafe || c.isPartial then
      throw <| IO.userError s!"non-kernel overlay constant {k}"
    if let .quotInfo _ := c then
      throw <| IO.userError s!"unexpected quotient in overlay {k}"
    if k.getRoot == `Stored then
      unless authorizedStored.contains k do
        throw <| IO.userError s!"unauthorized stored overlay dependency {k}"
    else
      unless permittedPrefix.contains k || matchesAnyPrefix k permittedPrefixPrefixes do
        throw <| IO.userError s!"unpermitted non-base constant {k}"
  let ke ← if overlay.isEmpty then pure baseKE else baseKE.replay overlay
  let decl := Declaration.thmDecl { name := n, levelParams := pars, type := ty, value := p }
  let post ← match ke.addDeclCore 24000000 4096 decl none with
    | .ok env => pure env
    | .error ex =>
      let msg ← (ex.toMessageData {}).toString
      throw <| IO.userError s!"independent kernel rejection: {msg}"
  let some certified := post.find? n | throw <| IO.userError "undeclared"
  let used := direct.filter (·.getRoot == `Stored)
  let usedSorted := (used.map (·.toString)).mergeSort
  let directSorted := (direct.map (·.toString)).mergeSort
  let priorSorted := prior.mergeSort
  let axsSorted := axs.mergeSort
  let typeHash := toString (hash ty)
  let bodyHash := toString (hash p)
  let extra := if caseSupport then [("classical_support", toJson true)] else []
  let verdict := Json.mkObj <| extra ++ [
    ("ok", toJson true),
    ("key", toJson n.toString),
    ("direct", toJson directSorted),
    ("deps", toJson usedSorted),
    ("transitive", toJson priorSorted),
    ("axioms", toJson axsSorted),
    ("closure", toJson deps.size),
    ("type_hash", toJson typeHash),
    ("body_hash", toJson bodyHash)
  ]
  return {
    verdict
    certified
    overlaySize := overlay.size
    typeHash
    bodyHash
    usedDeps := usedSorted
  }

def emitStoredOlean (modName : Name) (baseImport? : Option Name) (directStoredMods : Array Name)
    (cinfo : ConstantInfo) (outPath : System.FilePath) (nonce : String) : IO String := do
  if let some parent := outPath.parent then
    IO.FS.createDirAll parent
  let baseImps : Array Import := match baseImport? with
    | some b => #[{ module := b }]
    | none => #[]
  let imports : Array Import :=
    baseImps ++ directStoredMods.map fun m => { module := m }
  let modData : ModuleData := {
    isModule        := false
    imports         := imports
    constNames      := #[cinfo.name]
    constants       := #[cinfo]
    extraConstNames := #[]
    entries         := #[]
  }
  let suffix := if nonce.isEmpty then "tmp" else s!"tmp.{nonce}"
  let tmpPath := System.FilePath.mk (outPath.toString ++ "." ++ suffix)
  try
    saveModuleData tmpPath modName modData
    IO.FS.rename tmpPath outPath
  catch ex =>
    try IO.FS.removeFile tmpPath catch _ => pure ()
    throw ex
  sha256File outPath

end VbmV8
