import Lean
import VbmV8.Common

namespace VbmV8
open Lean Meta Elab

def structural : List Name := [
  `Eq.refl, `Eq.symm, `Eq.trans, `Eq.mp, `Eq.mpr, `Eq.subst, `Eq.ndrec,
  `propext, `congrArg, `congrFun, `congr, `funext, `Iff.mp, `Iff.mpr, `Iff.rfl,
  `Iff.intro, `Iff.of_eq, `And.left, `And.right, `And.intro, `True.intro, `False.elim,
  `eq_self, `iff_self, `true_and, `and_true, `eq_true, `eq_true_of_decide,
  `of_eq_true, `of_eq_false, `eq_false, `not_false, `implies_true, `id
]

def omegaSupport : List (Name × Name) := [
  (`Decidable.byContradiction, `Init.Core),
  (`Int.add_one_le_of_lt, `Init.Data.Int.Order),
  (`Int.lt_or_gt_of_ne, `Init.Data.Int.Order),
  (`Int.natCast_add, `Init.Data.Int.Lemmas),
  (`Int.natCast_nonneg, `Init.Data.Int.Order),
  (`Int.sub_eq_zero_of_eq, `Init.Data.Int.Lemmas),
  (`Int.sub_nonneg_of_le, `Init.Data.Int.Order),
  (`Lean.Omega.Constraint.addEquality_sat, `Init.Omega.Constraint),
  (`Lean.Omega.Constraint.addInequality_sat, `Init.Omega.Constraint),
  (`Lean.Omega.Constraint.combine_sat', `Init.Omega.Constraint),
  (`Lean.Omega.Constraint.not_sat'_of_isImpossible, `Init.Omega.Constraint),
  (`Lean.Omega.Int.add_congr, `Init.Omega.Int),
  (`Lean.Omega.Int.lt_of_not_le, `Init.Omega.Int),
  (`Lean.Omega.Int.ofNat_congr, `Init.Omega.Int),
  (`Lean.Omega.Int.ofNat_le_of_le, `Init.Omega.Int),
  (`Lean.Omega.Int.ofNat_lt_of_lt, `Init.Omega.Int),
  (`Lean.Omega.Int.sub_congr, `Init.Omega.Int),
  (`Lean.Omega.LinearCombo.add_eval, `Init.Omega.LinearCombo),
  (`Lean.Omega.LinearCombo.coordinate_eval_0, `Init.Omega.LinearCombo),
  (`Lean.Omega.LinearCombo.coordinate_eval_1, `Init.Omega.LinearCombo),
  (`Lean.Omega.LinearCombo.sub_eval, `Init.Omega.LinearCombo),
  (`Lean.Omega.combo_sat', `Init.Omega.Constraint),
  (`Lean.Omega.tidy_sat, `Init.Omega.Constraint),
  (`Nat.lt_of_not_le, `Init.Prelude),
  (`Nat.lt_or_gt_of_ne, `Init.Data.Nat.Basic),
  (`Or.elim, `Init.Prelude),
  (`le_of_le_of_eq, `Init.Core),
  (`of_decide_eq_true, `Init.Prelude)
]

def checkOmegaOrigins : TermElabM Unit := do
  for (n, origin) in omegaSupport do
    unless (← findModuleOf? n) == some origin do throwError "omega support origin mismatch"
    let c ← getConstInfo n
    unless c.isTheorem do throwError "omega support is not a theorem"

def inlineOmegaFresh (before : Environment) (p : Expr) : TermElabM Expr := do
  let after ← getEnv
  let mut result := p
  for _ in [:128] do
    let fresh := result.getUsedConstants.toList.filter (fun n => !(before.contains n))
    if fresh.isEmpty then return result
    for n in fresh do
      let some c := after.find? n | throwError "unknown omega helper"
      unless c.isTheorem && n.getRoot == `_private do throwError "unexpected omega helper"
      let some value := c.value? true | throwError "omega helper has no body"
      result := result.replace fun e => match e with
        | .const k us => if k == n then some (value.instantiateLevelParams c.levelParams us) else none
        | _ => none
  throwError "omega helper expansion budget"

def safeOmega (g : MVarId) : TermElabM Unit := g.withContext do
  checkOmegaOrigins
  let before ← getEnv
  let result ← withoutModifyingState do
    let ty ← g.getType
    let fresh ← mkFreshExprSyntheticOpaqueMVar ty
    let .ok stx := Parser.runParserCategory (← getEnv) `tactic "omega"
      | throwError "omega parser unavailable"
    let rest ← Tactic.run fresh.mvarId! (Tactic.withoutRecover (Tactic.evalTactic stx))
    unless rest.isEmpty do throwError "omega left goals"
    Term.synthesizeSyntheticMVarsNoPostponing
    let result ← inlineOmegaFresh before (← instantiateMVars fresh)
    if result.hasMVar || result.hasSorry then throwError "incomplete omega term"
    let goalConstants := ty.getUsedConstants
    for n in result.getUsedConstants do
      let some c := before.find? n | throwError "omega generated unresolved helper"
      if c.isTheorem && !structural.contains n && !goalConstants.contains n &&
          !(omegaSupport.map Prod.fst).contains n then
        throwError "unsupported omega theorem"
    return result
  g.assign result

partial def guardSupportSyntax (stx : Syntax) (fuel : Nat) : TermElabM Unit := do
  if fuel == 0 then throwError "support source nesting budget"
  if stx.isIdent then
    let name := stx.getId.eraseMacroScopes.toString
    for (n, _) in omegaSupport do
      if n.toString == name || n.toString.endsWith ("." ++ name) then
        throwError "explicit tactic-support reference forbidden"
  if let some text := stx.isStrLit? then
    let .ok nested := Parser.runParserCategory (← getEnv) `tactic text
      | throwError "invalid nested tactic source"
    guardSupportSyntax nested (fuel - 1)
  else
    for arg in stx.getArgs do guardSupportSyntax arg (fuel - 1)

def guardSupportSource (text : String) : TermElabM Unit := do
  let .ok stx := Parser.runParserCategory (← getEnv) `tactic text
    | throwError "support source parse failure"
  guardSupportSyntax stx 128

partial def usesSafeOmega (stx : Syntax) : TermElabM Bool := do
  if stx.isAtom && stx.getAtomVal == "vbm_safe_omega" then return true
  if let some text := stx.isStrLit? then
    let .ok nested := Parser.runParserCategory (← getEnv) `tactic text
      | throwError "invalid nested tactic source"
    return ← usesSafeOmega nested
  for arg in stx.getArgs do
    if (← usesSafeOmega arg) then return true
  return false

def scriptUsesOmega (text : String) : TermElabM Bool := do
  let .ok stx := Parser.runParserCategory (← getEnv) `tactic text
    | throwError "support source parse failure"
  usesSafeOmega stx

def supportAllowed (allowed : List String) (enabled : Bool) : List String :=
  if enabled then (allowed ++ omegaSupport.map (fun p => p.1.toString)).mergeSort else allowed

def branchRun (g : MVarId) (script : String) : TermElabM (List MVarId) := do
  let .ok stx := Parser.runParserCategory (← getEnv) `tactic script
    | throwError "branch parse failure"
  Tactic.run g (Tactic.withoutRecover (Tactic.evalTactic stx))

def canonicalNames (g : MVarId) : TermElabM MVarId := g.withContext do
  let ctx ← getLCtx
  let mut current := g
  let mut seen : List String := []
  let mut i := 0
  for d in ctx do
    if d.isImplementationDetail then continue
    let s := d.userName.toString
    let valid := s.toList.head?.any Char.isAlpha &&
      s.toList.all (fun c => c.isAlphanum || c == '_' || c == '\'')
    if valid && !seen.contains s && !d.userName.hasMacroScopes then
      seen := s :: seen
    else
      i := i + 1
      let mut candidate := "vbmlocal" ++ toString i
      for _ in [:ctx.numIndices + 1] do
        if (ctx.findFromUserName? (Name.mkSimple candidate)).isNone then break
        i := i + 1
        candidate := "vbmlocal" ++ toString i
      current ← current.rename d.fvarId (Name.mkSimple candidate)
      seen := candidate :: seen
  return current

def branchView (g : MVarId) : TermElabM Json := g.withContext do
  let ty ← instantiateMVars (← g.getType)
  if ty.hasMVar then throwError "dependent unresolved child target"
  let mut locals : List String := []
  for d in (← getLCtx) do
    let t ← instantiateMVars d.type
    if t.hasMVar then throwError "dependent unresolved child context"
    if !d.isImplementationDetail then locals := locals ++ [d.userName.toString]
  let text := (← ppGoal g).pretty
  return Json.mkObj [("goal", toJson text), ("locals", toJson locals)]

def branchShape (g : MVarId) : TermElabM (Expr × List Expr) := g.withContext do
  let ty ← instantiateMVars (← g.getType)
  let mut xs := []
  for d in (← getLCtx) do xs := xs ++ [d.toExpr]
  return (ty, xs)

def branchGoals (g : MVarId) (prelude : String) : TermElabM (List MVarId) := do
  let before ← branchShape g
  let gs ← (← branchRun g prelude).mapM canonicalNames
  if gs.isEmpty || gs.length > 4 then throwError "branch requires 1 to 4 open goals"
  for child in gs do
    let _ ← branchView child
    if (← branchShape child) == before then throwError "branch made no progress"
  return gs

def branchSolve (g : MVarId) (prelude : String) (children : List String) : TermElabM Unit := do
  let gs ← branchGoals g prelude
  unless gs.length == children.length do throwError "child count mismatch"
  let mut required : List Name := []
  for (child, script) in gs.zip children do
    let rest ← branchRun child script
    unless rest.isEmpty do throwError "child has open goals"
    Term.synthesizeSyntheticMVarsNoPostponing
    let edges ← child.withContext do
      let p ← instantiateMVars (mkMVar child)
      let mut xs := #[]
      for d in (← getLCtx) do xs := xs.push d.toExpr
      let closed ← mkLambdaFVars xs p
      let ty ← inferType closed
      if closed.hasMVar || closed.hasFVar || closed.hasSorry || ty.hasMVar || ty.hasFVar || ty.hasSorry then
        throwError "incomplete child certificate"
      return closed.getUsedConstants.toList.filter (·.getRoot == `Stored)
    required := required ++ edges
  let parent ← instantiateMVars (mkMVar g)
  for edge in required do
    unless parent.getUsedConstants.contains edge do
      throwError "child dependency lost {edge}"

private partial def collectStrLits (stx : Syntax) (acc : Array String := #[]) : Array String :=
  if let some s := stx.isStrLit? then
    acc.push s
  else
    stx.getArgs.foldl (fun a arg => collectStrLits arg a) acc

def evalVbmBranch : Tactic.Tactic := fun stx => do
  let strs := collectStrLits stx
  if strs.isEmpty then
    throwError "vbm_branch syntax missing prelude"
  let prelude := strs[0]!
  let children := (strs.extract 1 strs.size).toList
  let g ← Tactic.getMainGoal
  liftM (branchSolve g prelude children)
  Tactic.replaceMainGoal []

def evalVbmSafeOmega : Tactic.Tactic := fun _ => do
  let g ← Tactic.getMainGoal
  liftM (safeOmega g)
  Tactic.replaceMainGoal []

private def vbmBranchKind : SyntaxNodeKind := `VbmV8.tacticVbmBranch
private def vbmSafeOmegaKind : SyntaxNodeKind := `VbmV8.tacticVbmSafeOmega

private def vbmBranchParser : Parser.Parser :=
  Parser.leadingNode vbmBranchKind Parser.maxPrec <|
    Parser.symbol "vbm_branch" >>
    Parser.strLit >>
    Parser.symbol "[" >>
    Parser.sepBy Parser.strLit "," (Parser.symbol ",") (allowTrailingSep := false) >>
    Parser.symbol "]"

private def vbmSafeOmegaParser : Parser.Parser :=
  Parser.leadingNode vbmSafeOmegaKind Parser.maxPrec <|
    Parser.symbol "vbm_safe_omega"

private def setTacticHandler (env : Environment) (kind declName : Name) (tac : Tactic.Tactic) : Environment :=
  Tactic.tacticElabAttribute.ext.modifyState env fun s =>
    let existing := s.table.findD kind []
    let erased := existing.foldl (init := s.erased) fun er e => er.insert e.declName
    let entry : KeyedDeclsAttribute.AttributeEntry Tactic.Tactic := {
      key := kind
      declName := declName
      isBuiltin := true
      value := tac
    }
    let table := SMap.insert s.table kind [entry]
    { s with
      table := table
      declNames := s.declNames.insert declName
      erased := erased.erase declName
    }

def ensureVbmTactics (env : Environment) : Environment := Id.run do
  let mut e := env
  match Parser.runParserCategory e `tactic "vbm_branch \"skip\" [\"skip\"]" with
  | .ok stx =>
    e := setTacticHandler e stx.getKind `VbmV8.evalVbmBranch evalVbmBranch
  | .error _ =>
    e := Parser.parserExtension.addLocalEntry e (.token "vbm_branch")
    e := Parser.parserExtension.addLocalEntry e (.token "[")
    e := Parser.parserExtension.addLocalEntry e (.token ",")
    e := Parser.parserExtension.addLocalEntry e (.token "]")
    e := Parser.parserExtension.addLocalEntry e (.kind vbmBranchKind)
    e := Parser.parserExtension.addLocalEntry e (.parser `tactic vbmBranchKind true vbmBranchParser 1000)
    e := setTacticHandler e vbmBranchKind `VbmV8.evalVbmBranch evalVbmBranch
  match Parser.runParserCategory e `tactic "vbm_safe_omega" with
  | .ok stx =>
    e := setTacticHandler e stx.getKind `VbmV8.evalVbmSafeOmega evalVbmSafeOmega
  | .error _ =>
    e := Parser.parserExtension.addLocalEntry e (.token "vbm_safe_omega")
    e := Parser.parserExtension.addLocalEntry e (.kind vbmSafeOmegaKind)
    e := Parser.parserExtension.addLocalEntry e (.parser `tactic vbmSafeOmegaKind true vbmSafeOmegaParser 1000)
    e := setTacticHandler e vbmSafeOmegaKind `VbmV8.evalVbmSafeOmega evalVbmSafeOmega
  return e

def prove (target : Expr) (script : String) : TermElabM Expr := do
  let .ok stx := Parser.runParserCategory (← getEnv) `tactic script
    | throwError "parse_failure"
  let mv ← mkFreshExprSyntheticOpaqueMVar target
  let rest ← Tactic.run mv.mvarId! (Tactic.withoutRecover (Tactic.evalTactic stx))
  unless rest.isEmpty do throwError "open_goals"
  Term.synthesizeSyntheticMVarsNoPostponing
  let proof ← instantiateMVars mv
  if proof.hasMVar || proof.hasFVar || proof.hasSorry then throwError "incomplete"
  return proof

def replayTerm (target : ConstantInfo) (rename : List (String × String × Bool))
    (expandAll : Bool) : TermElabM Expr := do
  let some proof := target.value? true | throwError "missing source body"
  let env := (← getEnv).checked.get
  let mut result := proof
  for (old, fresh, extra) in rename.reverse do
    let src := old.toName
    result := result.replace fun e =>
      match e with
      | .const n lvls =>
        if n != src then none else
          if expandAll then do
            let entry ← env.find? src
            let p ← entry.value? true
            return p.instantiateLevelParams entry.levelParams lvls
          else if fresh.isEmpty then none else
            let v := mkConst fresh.toName lvls
            some (if extra then mkApp v (mkConst ``True.intro) else v)
      | _ => none
  return result

def checkAllowedExposure (src : Kernel.Environment) (proof targetType : Expr)
    (effAllowed : List String) : TermElabM Unit := do
  let targetConsts := targetType.getUsedConstants
  for k in proof.getUsedConstants do
    if ((src.find? k).map (·.isTheorem)).getD false && !structural.contains k &&
       !effAllowed.contains k.toString && !targetConsts.contains k then
      throwError "theorem outside exposed set"

end VbmV8
