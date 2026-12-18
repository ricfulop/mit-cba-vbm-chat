import Lean

namespace VbmV8
open Lean Meta Elab

def maxFrameBytes : Nat := 4194304

private def sha256K : Array UInt32 := #[
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
]

@[inline] private def rotr32 (x : UInt32) (n : UInt32) : UInt32 :=
  (x >>> n) ||| (x <<< (32 - n))

private def hexChar (n : UInt32) : Char :=
  let v := (n &&& 0xF).toNat
  if v < 10 then Char.ofNat (48 + v) else Char.ofNat (87 + v)

private def u32ToHex (x : UInt32) : String :=
  String.ofList [
    hexChar (x >>> 28), hexChar (x >>> 24), hexChar (x >>> 20), hexChar (x >>> 16),
    hexChar (x >>> 12), hexChar (x >>> 8),  hexChar (x >>> 4),  hexChar x
  ]

def sha256Bytes (bytes : ByteArray) : String := Id.run do
  let bitLen : UInt64 := bytes.size.toUInt64 * 8
  let rem := (bytes.size + 1) % 64
  let zeroPad := if rem <= 56 then 56 - rem else 120 - rem
  let totalLen := bytes.size + 1 + zeroPad + 8
  let mut padded := ByteArray.emptyWithCapacity totalLen
  padded := padded.append bytes
  padded := padded.push 0x80
  for _ in [:zeroPad] do
    padded := padded.push 0x00
  padded := padded.push ((bitLen >>> 56) &&& 0xFF).toUInt8
  padded := padded.push ((bitLen >>> 48) &&& 0xFF).toUInt8
  padded := padded.push ((bitLen >>> 40) &&& 0xFF).toUInt8
  padded := padded.push ((bitLen >>> 32) &&& 0xFF).toUInt8
  padded := padded.push ((bitLen >>> 24) &&& 0xFF).toUInt8
  padded := padded.push ((bitLen >>> 16) &&& 0xFF).toUInt8
  padded := padded.push ((bitLen >>> 8) &&& 0xFF).toUInt8
  padded := padded.push (bitLen &&& 0xFF).toUInt8
  let mut h0 : UInt32 := 0x6a09e667
  let mut h1 : UInt32 := 0xbb67ae85
  let mut h2 : UInt32 := 0x3c6ef372
  let mut h3 : UInt32 := 0xa54ff53a
  let mut h4 : UInt32 := 0x510e527f
  let mut h5 : UInt32 := 0x9b05688c
  let mut h6 : UInt32 := 0x1f83d9ab
  let mut h7 : UInt32 := 0x5be0cd19
  let numBlocks := padded.size / 64
  let mut w : Array UInt32 := Array.replicate 64 0
  for blk in [:numBlocks] do
    let base := blk * 64
    for i in [:16] do
      let idx := base + i * 4
      let v : UInt32 :=
        (padded[idx]!.toUInt32 <<< 24) |||
        (padded[idx + 1]!.toUInt32 <<< 16) |||
        (padded[idx + 2]!.toUInt32 <<< 8) |||
        padded[idx + 3]!.toUInt32
      w := w.set! i v
    for i in [16:64] do
      let w15 := w[i - 15]!
      let w2 := w[i - 2]!
      let s0 := rotr32 w15 7 ^^^ rotr32 w15 18 ^^^ (w15 >>> 3)
      let s1 := rotr32 w2 17 ^^^ rotr32 w2 19 ^^^ (w2 >>> 10)
      w := w.set! i (w[i - 16]! + s0 + w[i - 7]! + s1)
    let mut a := h0
    let mut b := h1
    let mut c := h2
    let mut d := h3
    let mut e := h4
    let mut f := h5
    let mut g := h6
    let mut hh := h7
    for i in [:64] do
      let s1 := rotr32 e 6 ^^^ rotr32 e 11 ^^^ rotr32 e 25
      let ch := (e &&& f) ^^^ ((~~~e) &&& g)
      let temp1 := hh + s1 + ch + sha256K[i]! + w[i]!
      let s0 := rotr32 a 2 ^^^ rotr32 a 13 ^^^ rotr32 a 22
      let maj := (a &&& b) ^^^ (a &&& c) ^^^ (b &&& c)
      let temp2 := s0 + maj
      hh := g
      g := f
      f := e
      e := d + temp1
      d := c
      c := b
      b := a
      a := temp1 + temp2
    h0 := h0 + a
    h1 := h1 + b
    h2 := h2 + c
    h3 := h3 + d
    h4 := h4 + e
    h5 := h5 + f
    h6 := h6 + g
    h7 := h7 + hh
  return u32ToHex h0 ++ u32ToHex h1 ++ u32ToHex h2 ++ u32ToHex h3 ++
         u32ToHex h4 ++ u32ToHex h5 ++ u32ToHex h6 ++ u32ToHex h7

def sha256File (path : System.FilePath) : IO String := do
  let bytes ← IO.FS.readBinFile path
  return sha256Bytes bytes

private partial def readExactAux (s : IO.FS.Stream) (remaining : Nat) (acc : ByteArray)
    (allowInitialEof : Bool) : IO (Option ByteArray) := do
  if remaining == 0 then
    return some acc
  let chunk ← s.read (USize.ofNat remaining)
  if chunk.isEmpty then
    if allowInitialEof && acc.isEmpty then
      return none
    else
      throw <| IO.userError "truncated frame"
  let nextAcc := acc.append chunk
  readExactAux s (remaining - chunk.size) nextAcc false

def readFrame (s : IO.FS.Stream) : IO (Option ByteArray) := do
  let some hdr ← readExactAux s 4 (ByteArray.emptyWithCapacity 4) true
    | return none
  let len : Nat :=
    (hdr[0]!.toNat <<< 24) |||
    (hdr[1]!.toNat <<< 16) |||
    (hdr[2]!.toNat <<< 8) |||
    hdr[3]!.toNat
  if len == 0 then
    throw <| IO.userError "empty frame"
  if len > maxFrameBytes then
    throw <| IO.userError s!"frame size {len} exceeds limit {maxFrameBytes}"
  let some payload ← readExactAux s len (ByteArray.emptyWithCapacity len) false
    | throw <| IO.userError "truncated frame payload"
  return some payload

def writeFrame (s : IO.FS.Stream) (payload : ByteArray) : IO Unit := do
  let len := payload.size
  if len > maxFrameBytes then
    throw <| IO.userError s!"outgoing frame size {len} exceeds limit {maxFrameBytes}"
  let mut out := ByteArray.emptyWithCapacity (4 + len)
  out := out.push ((len >>> 24) &&& 0xFF).toUInt8
  out := out.push ((len >>> 16) &&& 0xFF).toUInt8
  out := out.push ((len >>> 8) &&& 0xFF).toUInt8
  out := out.push (len &&& 0xFF).toUInt8
  out := out.append payload
  s.write out
  s.flush

structure StoredRef where
  blockId   : String
  modName   : Name
  constName : Name
  oleanPath : System.FilePath
  sha256    : String
  deriving Inhabited

def getStrField (j : Json) (primary : String) (fallback? : Option String := none) : Except String String := do
  match j.getObjVal? primary with
  | .ok v => fromJson? v
  | .error e =>
    match fallback? with
    | some fb =>
      match j.getObjVal? fb with
      | .ok v => fromJson? v
      | .error _ => .error e
    | none => .error e

instance : FromJson StoredRef where
  fromJson? j := do
    let blockId ← getStrField j "block_id" (some "blockId")
    let modNameStr ← getStrField j "mod_name" (some "modName")
    let constNameStr ← getStrField j "const_name" (some "constName")
    let oleanPathStr ← getStrField j "olean_path" (some "oleanPath")
    let sha256 ← getStrField j "sha256" none
    return {
      blockId
      modName := modNameStr.toName
      constName := constNameStr.toName
      oleanPath := System.FilePath.mk oleanPathStr
      sha256
    }

instance : ToJson StoredRef where
  toJson r := Json.mkObj [
    ("block_id", toJson r.blockId),
    ("mod_name", toJson r.modName.toString),
    ("const_name", toJson r.constName.toString),
    ("olean_path", toJson r.oleanPath.toString),
    ("sha256", toJson r.sha256)
  ]

structure CachedOlean where
  sha256 : String
  data   : ModuleData
  region : CompactedRegion

abbrev OleanCache := Std.HashMap Name CachedOlean

def loadStoredOlean (cacheRef : IO.Ref OleanCache) (ref : StoredRef)
    (bypassCache : Bool := false)
    (pinnedRef? : Option (IO.Ref (Array CompactedRegion)) := none) : IO ConstantInfo := do
  if !bypassCache then
    let cache ← cacheRef.get
    if let some entry := cache[ref.modName]? then
      if entry.sha256 == ref.sha256 then
        let cinfo := entry.data.constants[0]!
        unless cinfo.isTheorem && cinfo.name == ref.constName do
          throw <| IO.userError s!"unexpected cached stored declaration {cinfo.name} expected {ref.constName}"
        return cinfo
      throw <| IO.userError s!"stale olean digest for {ref.modName}"
  let actualSha ← sha256File ref.oleanPath
  unless actualSha == ref.sha256 do
    throw <| IO.userError s!"olean sha256 mismatch for {ref.modName}: expected {ref.sha256}, got {actualSha}"
  let (data, region) ← readModuleData ref.oleanPath
  if let some pinnedRef := pinnedRef? then
    pinnedRef.modify (·.push region)
  if data.isModule || data.constNames.size != 1 || data.constants.size != 1 || !data.entries.isEmpty then
    throw <| IO.userError s!"malformed stored module {ref.modName}"
  let cinfo := data.constants[0]!
  unless cinfo.isTheorem && cinfo.name == ref.constName do
    throw <| IO.userError s!"unexpected stored declaration {cinfo.name} expected {ref.constName}"
  if !bypassCache then
    cacheRef.modify (·.insert ref.modName { sha256 := actualSha, data, region })
  return cinfo

def buildViewEnv (baseElabEnv : Environment) (cacheRef : IO.Ref OleanCache)
    (authorized : Array StoredRef) (bypassCache : Bool := false)
    (pinnedRef? : Option (IO.Ref (Array CompactedRegion)) := none) : IO Environment := do
  let mut env := baseElabEnv
  for ref in authorized do
    let cinfo ← loadStoredOlean cacheRef ref bypassCache pinnedRef?
    if env.contains cinfo.name then
      throw <| IO.userError s!"duplicate stored constant {cinfo.name}"
    let .thmInfo val := cinfo | throw <| IO.userError s!"non-theorem stored block {cinfo.name}"
    match env.addDeclCore 0 0 (.thmDecl val) none (doCheck := false) with
    | .ok next => env := next
    | .error ex =>
      let msg ← (ex.toMessageData {}).toString
      throw <| IO.userError s!"overlay load failed for {cinfo.name}: {msg}"
  return env

def parseNameCsv (csv : String) : Array Name :=
  (csv.splitOn ",").foldl (init := #[]) fun acc part =>
    let trimmed := part.trimAscii.copy
    if trimmed.isEmpty then acc else acc.push trimmed.toName

def nameSetOfStrings (xs : Array String) : NameSet :=
  xs.foldl (init := {}) fun s x => s.insert x.toName

def getOptStr (j : Json) (k : String) (defaultVal : String := "") : Except String String := do
  match j.getObjVal? k with
  | .ok .null => return defaultVal
  | .ok v => fromJson? v
  | .error _ => return defaultVal

def getOptStr? (j : Json) (k : String) : Except String (Option String) := do
  match j.getObjVal? k with
  | .ok .null => return none
  | .ok v => return some (← fromJson? v)
  | .error _ => return none

def getOptBool (j : Json) (k : String) (defaultVal : Bool := false) : Except String Bool := do
  match j.getObjVal? k with
  | .ok .null => return defaultVal
  | .ok v => fromJson? v
  | .error _ => return defaultVal

def getOptStrArray (j : Json) (k : String) : Except String (Array String) := do
  match j.getObjVal? k with
  | .ok .null => return #[]
  | .ok v => fromJson? v
  | .error _ => return #[]

def getOptStrArray? (j : Json) (k : String) : Except String (Option (Array String)) := do
  match j.getObjVal? k with
  | .ok .null => return none
  | .ok v => return some (← fromJson? v)
  | .error _ => return none

def getOptStoredRefs (j : Json) (k : String) : Except String (Array StoredRef) := do
  match j.getObjVal? k with
  | .ok .null => return #[]
  | .ok v => fromJson? v
  | .error _ => return #[]

def parseRoute (j : Json) (k : String) : Except String (List (String × Nat)) := do
  match j.getObjVal? k with
  | .ok .null => return []
  | .error _ => return []
  | .ok (.arr elems) =>
    let mut out : Array (String × Nat) := #[]
    for elem in elems do
      match elem with
      | .arr #[preJ, idxJ] =>
        let pre : String ← fromJson? preJ
        let idx : Nat ← fromJson? idxJ
        out := out.push (pre, idx)
      | _ => throw s!"invalid route element: {elem.compress}"
    return out.toList
  | .ok other => throw s!"invalid route array: {other.compress}"

def parseRename (j : Json) (k : String) : Except String (List (String × String × Bool)) := do
  match j.getObjVal? k with
  | .ok .null => return []
  | .error _ => return []
  | .ok (.arr elems) =>
    let mut out : Array (String × String × Bool) := #[]
    for elem in elems do
      match elem with
      | .arr #[oldJ, freshJ, extraJ] =>
        let old : String ← fromJson? oldJ
        let fresh : String ← fromJson? freshJ
        let extra : Bool ← fromJson? extraJ
        out := out.push (old, fresh, extra)
      | _ => throw s!"invalid rename element: {elem.compress}"
    return out.toList
  | .ok other => throw s!"invalid rename array: {other.compress}"

def countConsts (m : ConstMap) : Nat :=
  m.map₁.size + m.foldStage2 (fun acc _ _ => acc + 1) 0

def mkBaseReply (nonce binarySha manifestSha : String) (ok : Bool) (elapsedNs : Nat)
    (extra : List (String × Json) := []) (err? : Option String := none) : Json :=
  let base : List (String × Json) := [
    ("nonce", toJson nonce),
    ("lean_commit", toJson Lean.githash),
    ("binary_sha256", toJson binarySha),
    ("base_manifest_sha256", toJson manifestSha),
    ("ok", toJson ok),
    ("elapsed_ns", toJson elapsedNs)
  ]
  let withErr := match err? with
    | some e => base ++ [("error", toJson e)]
    | none => base
  Json.mkObj (withErr ++ extra)

def defaultElabOpts : Options :=
  ({} : Options)
    |>.setBool `Elab.async false
    |>.set `maxRecDepth (8192 : Nat)

def runTermElabM (env : Environment) (opts : Options) (x : TermElabM α) : IO (Except String α) := do
  let (_, res) ← IO.FS.withIsolatedStreams (isolateStderr := true) do
    let coreCtx : Core.Context := {
      fileName := "<vbm>"
      fileMap := default
      options := opts
      maxRecDepth := 8192
      maxHeartbeats := 24000000
    }
    let coreState : Core.State := {
      env := env
      auxDeclNGen := DeclNameGenerator.ofPrefix (mkPrivateName env `vbm)
    }
    let action : CoreM α :=
      Core.withCurrHeartbeats do
        Meta.MetaM.run' do
          Term.TermElabM.run' do
            withoutModifyingState x
    let eioRes ← (action.run' coreCtx coreState).toBaseIO
    match eioRes with
    | .ok v => return Except.ok v
    | .error ex =>
      let msg ← try
        ex.toMessageData.toString
      catch _ =>
        pure "elaboration exception"
      return Except.error msg
  return res

def splitPruneHeldFlag (args : List String) : Except String (List String × Array Name) := do
  let rec go (rest : List String) (pos : Array String) (pruned : Array Name) :
      Except String (List String × Array Name) :=
    match rest with
    | [] => .ok (pos.toList, pruned)
    | "--prune-held" :: csv :: tail =>
      go tail pos (pruned ++ parseNameCsv csv)
    | ["--prune-held"] =>
      .error "missing value for --prune-held"
    | a :: tail =>
      go tail (pos.push a) pruned
  go args #[] #[]

end VbmV8
