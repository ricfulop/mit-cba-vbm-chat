import Lean
import VbmV8.Common
import VbmV8.AuditCore

open Lean Elab VbmV8

namespace VbmChat

private structure Request where
  ident : String
  code : String
  authorized_stored : Array StoredRef
  retired : Array String
  max_heartbeats : Nat
  emit : Bool
  mod_name : String
  base_import : String
  direct_stored_mods : Array String
  out_olean : String

private def parseRequest (j : Json) : Except String Request := do
  let limit : Int ← match j.getObjVal? "max_heartbeats" with
    | .ok .null | .error _ => pure 8000000
    | .ok v => fromJson? v
  return {
    ident := ← getStrField j "ident"
    code := ← getStrField j "code"
    authorized_stored := ← getOptStoredRefs j "authorized_stored"
    retired := ← getOptStrArray j "retired"
    max_heartbeats := min 24000000 (max 500000 limit.toNat)
    emit := ← getOptBool j "emit" true
    mod_name := ← getOptStr j "mod_name"
    base_import := ← getOptStr j "base_import"
    direct_stored_mods := ← getOptStrArray j "direct_stored_mods"
    out_olean := ← getOptStr j "out_olean"
  }

private def forbiddenSubstrings := [
  "implemented_by", "run_cmd", "run_meta", "by_elab", "run_tac", "evalTactic",
  "#eval", "#check", "#print", "#reduce", "#guard", "set_option", "dbg_trace",
  "native_decide", "+native", "ofReduceBool", "trustCompiler", "skipKernelTC",
  "local instance", "attribute [", "IO.", "System."
]

private def forbiddenWords := [
  "sorry", "admit", "axiom", "opaque", "unsafe", "partial", "extern",
  "macro", "syntax", "elab", "import"
]

private def isWordChar (c : Char) : Bool :=
  c.isAlphanum || c == '_' || c == '\''

private def findForbiddenWord (code : String) : Option String := Id.run do
  let mut cur : List Char := []
  let mut found : Option String := none
  for c in code.toList do
    if isWordChar c then
      cur := c :: cur
    else if !cur.isEmpty then
      let w := String.ofList cur.reverse
      if forbiddenWords.contains w then
        found := some w
        break
      cur := []
  if found.isNone && !cur.isEmpty then
    let w := String.ofList cur.reverse
    if forbiddenWords.contains w then
      found := some w
  return found

private def validName (s : String) : Bool :=
  s.startsWith "Stored." && (s.splitOn ".").all fun part =>
    !part.isEmpty && part.toList.all fun c => c.isAlphanum || c == '_'

private def bannedNames : List Name := [
  `Lean, `IO, `System, `Lean.Elab, `Lean.Meta, `Lean.Core, `Lean.ofReduceBool,
  `Lean.trustCompiler, `sorryAx, `native_decide, `dbg_trace, `run_tac, `by_elab, `evalTactic
]

private partial def inspectSyntax (s : Syntax) : Except String Unit := do
  if s.isIdent then
    let n := s.getId.eraseMacroScopes
    if bannedNames.any (fun b => b.isPrefixOf n || (`_root_ ++ b).isPrefixOf n) then
      throw s!"forbidden identifier {n}"
  if s.isOfKind ``Parser.Term.attributes then throw "attributes are forbidden"
  for arg in s.getArgs do inspectSyntax arg

private def checkCommand (s : Syntax) (target : Name) : Except String Bool := do
  inspectSyntax s
  match s.getKind with
  | ``Parser.Command.open | ``Parser.Command.universe | ``Parser.Command.variable => return false
  | ``Parser.Command.declaration =>
    unless s[1].isOfKind ``Parser.Command.theorem do throw "only theorem declarations are allowed"
    if s[0].getArgs.any (fun arg => !arg.getArgs.isEmpty) then
      throw "declaration modifiers are forbidden"
    unless s[1][1][0].getId == target do throw s!"expected theorem {target}"
    return true
  | _ => throw s!"forbidden command {s.getKind}"

private def diagnostic (msgs : MessageLog) : IO String := do
  for m in msgs.toList do
    if m.severity == .error then return ← m.toString
  return "Lean reported an error"

private abbrev VerifyM := ExceptT (String × String) IO

private def atStage (stage : String) (action : IO α) : VerifyM α := do
  match ← action.toBaseIO with
  | .ok v => return v
  | .error err => throw (stage, err.toString)

-- Parse and check the whole input before executing any command.
private def parseAll (ctx : Parser.InputContext) (env : Environment) (opts : Options)
    (target : Name) : VerifyM (Array Syntax) := do
  let mut commands := #[]
  let mut state : Parser.ModuleParserState := {}
  let mut found := false
  repeat
    let (cmd, next, msgs) := Parser.parseCommand ctx { env, options := opts } state {}
    if msgs.hasErrors then throw ("syntax", ← diagnostic msgs)
    if cmd.isOfKind ``Parser.Command.eoi then break
    if found then throw ("firewall", "expected exactly one theorem as the last command")
    match checkCommand cmd target with
    | .error msg => throw ("firewall", msg)
    | .ok isThm => found := isThm
    commands := commands.push cmd
    state := next
  unless found do throw ("firewall", "expected one theorem")
  return commands

private def elaborate (ctx : Parser.InputContext) (env : Environment) (opts : Options)
    (commands : Array Syntax) : IO Kernel.Environment := do
  let mut state := Command.mkState env {} opts
  for cmd in commands do
    let c : Command.Context := {
      fileName := ctx.fileName, fileMap := ctx.fileMap, cmdPos := cmd.getPos?.getD 0
      snap? := none, cancelTk? := none
    }
    match ← EIO.toIO' <| (Command.elabCommand cmd c).run state with
    | .error ex => throw <| IO.userError (← ex.toMessageData.toString)
    | .ok (_, next) => state := next
    if state.messages.hasErrors then throw <| IO.userError (← diagnostic state.messages)
  return state.env.checked.get

-- Preserve authorized declarations as references. Only local, non-recursive
-- helpers may disappear into the single constant saved by emitStoredOlean.
private def inlineFresh (target : Name) (view : Environment) (src : Kernel.Environment) (e : Expr) :
    IO Expr := do
  let mut result := e
  for _ in [:256] do
    let some n := result.getUsedConstants.toList.find? (fun n => !view.contains n)
      | return result
    let some c := src.find? n | throw <| IO.userError s!"missing helper {n}"
    -- Command elaboration can name omega/match lemmas Stored.X._proof_1 or Stored.X.match_1.
    let auxProof := match n with
      | .str parent suffix => parent == target && (suffix.startsWith "_proof_" || suffix.startsWith "match_")
      | _ => false
    unless (n.getRoot == `_private || auxProof) && (c.isTheorem || c.isDefinition) do
      throw <| IO.userError s!"unexpected fresh declaration {n}"
    let some body := c.value? true | throw <| IO.userError s!"missing body for {n}"
    if body.getUsedConstants.contains n then throw <| IO.userError s!"recursive helper {n}"
    result := result.replace fun
      | .const k us => if k == n then some (body.instantiateLevelParams c.levelParams us) else none
      | _ => none
  throw <| IO.userError "helper expansion budget exceeded"

private def verify (base : Kernel.Environment) (elabEnv : Environment) (cache : IO.Ref OleanCache)
    (req : Json) (nonce : String) : VerifyM (List (String × Json)) := do
  let r ← match parseRequest req with
    | .ok r => pure r
    | .error msg => throw ("firewall", msg)
  unless validName r.ident do throw ("firewall", "expected a Stored.* identifier")
  if r.code.utf8ByteSize > 65536 then throw ("firewall", "code exceeds 65536 bytes")
  if let some word := forbiddenSubstrings.find? (fun word => r.code.contains word) then
    throw ("firewall", s!"forbidden source token {word}")
  if let some word := findForbiddenWord r.code then
    throw ("firewall", s!"forbidden keyword {word}")
  let target := r.ident.toName
  let retired := nameSetOfStrings r.retired
  let authorized := r.authorized_stored.foldl (init := ({} : NameSet)) fun a b => a.insert b.constName
  for n in retired do
    if n == target || authorized.contains n || elabEnv.contains n then
      throw ("firewall", s!"retired constant in scope {n}")
  let view ← atStage "audit" (buildViewEnv elabEnv cache r.authorized_stored false none)
  if view.contains target then throw ("firewall", s!"already declared {target}")
  let opts := defaultElabOpts.set `maxRecDepth (4096 : Nat)
    |>.set `maxHeartbeats r.max_heartbeats
  let ctx := Parser.mkInputContext r.code "<chat>"
  let cmds ← parseAll ctx view opts target
  let start ← IO.monoNanosNow
  let src ← atStage "elab" (elaborate ctx view opts cmds)
  let some (.thmInfo thm) := src.find? target | throw ("elab", s!"missing theorem {target}")
  let ty ← atStage "audit" (inlineFresh target view src thm.type)
  let proof ← atStage "audit" (inlineFresh target view src thm.value)
  let elabNs := (← IO.monoNanosNow) - start
  let kStart ← IO.monoNanosNow
  let audited ← atStage "audit" (auditAgainstBase base src target ty proof thm.levelParams
    {} retired {} #[] authorized false)
  let kernelNs := (← IO.monoNanosNow) - kStart
  let pretty ← match ← runTermElabM view opts (do return (← Meta.ppExpr ty).pretty) with
    | .ok str => pure str
    | .error msg => throw ("elab", msg)
  let eStart ← IO.monoNanosNow
  let mut sha := ""
  if r.emit then
    unless validName r.mod_name && !r.out_olean.isEmpty do
      throw ("emit", "expected Stored.* mod_name and out_olean")
    let baseImport := if r.base_import.isEmpty then none else some r.base_import.toName
    sha ← atStage "emit" (emitStoredOlean r.mod_name.toName baseImport
      (r.direct_stored_mods.map String.toName) audited.certified (System.FilePath.mk r.out_olean) nonce)
  let endTime ← IO.monoNanosNow
  let emitNs := if r.emit then endTime - eStart else 0
  return [("verdict", audited.verdict), ("pretty_type", toJson pretty), ("olean_sha256", toJson sha),
    ("overlay_size", toJson audited.overlaySize), ("elab_ns", toJson elabNs),
    ("kernel_ns", toJson kernelNs), ("emit_ns", toJson emitNs)]

end VbmChat

open VbmChat in
unsafe def main (args : List String) : IO Unit := do
  let [csv, expected, manifestSha, binarySha] := args
    | throw <| IO.userError "usage: vbm-chat-verifier <baseModsCsv> <expectedCommit> <manifestSha> <binarySha>"
  unless Lean.githash == expected do throw <| IO.userError s!"Lean commit mismatch: {Lean.githash}"
  let mods := parseNameCsv csv
  if mods.isEmpty then throw <| IO.userError "missing base modules"
  initSearchPath (← findSysroot)
  let imports : Array Import := mods.map fun m => { module := m }
  let base ← importModules imports defaultElabOpts (trustLevel := 0) (leakEnv := true) (loadExts := false)
  let baseKE := base.toKernelEnv
  enableInitializersExecution
  let elabEnv ← importModules imports defaultElabOpts (trustLevel := 0) (leakEnv := true) (loadExts := true)
  let elabEnv := elabEnv.setMainModule `VbmChatSession
  let health := [("base_const_count", toJson (countConsts baseKE.constants)),
    ("elab_const_count", toJson (countConsts elabEnv.constants)), ("base_mods", toJson (mods.map Name.toString)),
    ("mathlib_loaded", toJson (mods.any fun n => n.getRoot == `Mathlib))]
  let cache ← IO.mkRef ({} : OleanCache)
  let inp ← IO.getStdin
  let out ← IO.getStdout
  repeat
    let some frame ← readFrame inp | break
    let start ← IO.monoNanosNow
    let req ← IO.ofExcept (Json.parse ((String.fromUTF8? frame).getD ""))
    let nonce := (getStrField req "nonce").toOption.getD ""
    let result ← match (getStrField req "op").toOption with
      | some "HEALTH_CHECK" => pure (.ok (("cached_oleans", toJson (← cache.get).size) :: health))
      | some "VERIFY_THEOREM" =>
        let (_, res) ← IO.FS.withIsolatedStreams (isolateStderr := true)
          (verify baseKE elabEnv cache req nonce).run
        pure res
      | _ => pure (.error ("firewall", "unsupported operation"))
    let elapsed := (← IO.monoNanosNow) - start
    let reply := match result with
      | .ok fields => mkBaseReply nonce binarySha manifestSha true elapsed fields
      | .error (stage, msg) => mkBaseReply nonce binarySha manifestSha false elapsed
          [("stage", toJson stage)] (some (msg.take 2400).copy)
    writeFrame out reply.compress.toUTF8
