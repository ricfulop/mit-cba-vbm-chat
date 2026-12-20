"""Real-time multiplayer collaboration hub (WebSocket rooms, presence, drafts, cursors, OT co-editing).

Designed for single-process FastAPI/Uvicorn deployment with zero external broker
dependencies. Supports:
- Presence & GigaLean avatar sync per chat / VBM session / project / team scope
- Live turn streaming broadcast (LLM deltas, Lean T0 badges, DAG updates & withdrawals)
- Per-user live composer draft previews ("@handle is drafting: ...")
- Figma-style anchor-relative cursors across Chat panes and VBM DAG SVGs
- Follow-teammate view synchronization
- Operational-Transformation (OT) collaborative editing for shared Project Instructions
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
import hashlib
import logging
import secrets
import time
from typing import Any

from fastapi import WebSocket

log = logging.getLogger("vbm_chat.collab")

# High-contrast, colorblind-friendly Figma-style collaborator palette
_PALETTE = (
    "#10b981",  # emerald
    "#38bdf8",  # sky
    "#f59e0b",  # amber
    "#a78bfa",  # violet
    "#f43f5e",  # rose
    "#06b6d4",  # cyan
    "#84cc16",  # lime
    "#fb7185",  # pink
    "#818cf8",  # indigo
    "#f97316",  # orange
)

MAX_DRAFT_CHARS = 500
MAX_INSTRUCTIONS_CHARS = 8000
MAX_OT_HISTORY = 200
CURSOR_MIN_INTERVAL_S = 0.03  # ~33 Hz server-side throttle cap


def color_for_handle(handle: str) -> str:
    h = (handle or "guest").strip().lower().encode("utf-8")
    digest = hashlib.sha256(h).digest()
    return _PALETTE[digest[0] % len(_PALETTE)]


# ------------------------------------------------------------------ Operational Transformation (Phase 3)
@dataclass(frozen=True)
class TextOp:
    """Single atomic splice on a UTF-16/codepoint string: replace [pos : pos + del_len] with ins_text."""

    rev: int
    pos: int
    del_len: int
    ins_text: str


def transform_index(idx: int, op: TextOp) -> int:
    """Shift a caret index ``idx`` across an already-applied ``op``."""
    if idx <= op.pos:
        return idx
    del_end = op.pos + op.del_len
    if idx <= del_end:
        return op.pos + len(op.ins_text)
    return idx - op.del_len + len(op.ins_text)


def transform_op(incoming: TextOp, against: TextOp) -> TextOp:
    """Transform ``incoming`` so it can be applied *after* ``against`` (same base revision)."""
    a_start, a_end = against.pos, against.pos + against.del_len
    a_ins = len(against.ins_text)
    b_start, b_end = incoming.pos, incoming.pos + incoming.del_len

    # Case 1: incoming strictly before against
    if b_end <= a_start:
        return incoming

    # Case 2: incoming strictly after against
    if b_start >= a_end:
        return TextOp(
            rev=incoming.rev,
            pos=b_start - against.del_len + a_ins,
            del_len=incoming.del_len,
            ins_text=incoming.ins_text,
        )

    # Case 3: overlapping deletions / insertions
    if incoming.del_len == 0:
        # Pure insertion inside against's deleted range -> land at end of against's insertion
        new_pos = a_start + a_ins if b_start >= a_start else b_start
        return TextOp(rev=incoming.rev, pos=new_pos, del_len=0, ins_text=incoming.ins_text)

    # Overlapping delete ranges: delete only the non-overlapping remainder
    overlap_start = max(a_start, b_start)
    overlap_end = min(a_end, b_end)
    overlap = max(0, overlap_end - overlap_start)
    new_del = max(0, incoming.del_len - overlap)
    if b_start < a_start:
        new_pos = b_start
    else:
        new_pos = a_start + a_ins
    return TextOp(rev=incoming.rev, pos=new_pos, del_len=new_del, ins_text=incoming.ins_text)


def apply_op(text: str, op: TextOp) -> str:
    pos = max(0, min(op.pos, len(text)))
    end = max(pos, min(pos + max(0, op.del_len), len(text)))
    merged = text[:pos] + op.ins_text + text[end:]
    return merged[:MAX_INSTRUCTIONS_CHARS]


@dataclass
class SharedDocState:
    project_id: str
    scope_key: str
    text: str
    rev: int
    history: deque[TextOp] = field(default_factory=lambda: deque(maxlen=MAX_OT_HISTORY))
    carets: dict[str, dict[str, Any]] = field(default_factory=dict)


# ------------------------------------------------------------------ Peer & Room Hub
@dataclass
class PeerConnection:
    peer_id: str
    ws: WebSocket
    handle: str
    display_name: str
    avatar_url: str
    color: str
    role: str = "owner"
    authenticated: bool = False
    scope_key: str = ""
    team_id: str = ""
    chat_id: str = ""
    session_id: str = ""
    project_id: str = ""
    active_view: str = "chat"
    selected_dag_node_id: str = ""
    scroll_anchor: dict[str, Any] | None = None
    draft_text: str = ""
    draft_updated_at: float = 0.0
    cursor: dict[str, Any] | None = None
    last_cursor_ts: float = 0.0
    following_peer_id: str | None = None
    connected_at: float = field(default_factory=time.time)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def public_dict(self) -> dict[str, Any]:
        return {
            "peer_id": self.peer_id,
            "handle": self.handle,
            "display_name": self.display_name,
            "avatar_url": self.avatar_url,
            "color": self.color,
            "role": self.role,
            "authenticated": self.authenticated,
            "chat_id": self.chat_id,
            "session_id": self.session_id,
            "project_id": self.project_id,
            "active_view": self.active_view,
            "selected_dag_node_id": self.selected_dag_node_id,
            "following_peer_id": self.following_peer_id,
            "is_typing": bool(self.draft_text.strip()),
            "draft_text": self.draft_text,
        }

    def author_dict(self) -> dict[str, Any]:
        return {
            "handle": self.handle,
            "display_name": self.display_name,
            "avatar_url": self.avatar_url,
            "color": self.color,
            "authenticated": self.authenticated,
        }


class CollabHub:
    """In-process WebSocket room hub for real-time lab collaboration."""

    def __init__(self) -> None:
        self._peers: dict[str, PeerConnection] = {}
        self._chat_rooms: dict[str, set[str]] = {}
        self._session_rooms: dict[str, set[str]] = {}
        self._project_rooms: dict[str, set[str]] = {}
        self._scope_rooms: dict[str, set[str]] = {}
        self._docs: dict[str, SharedDocState] = {}
        self._doc_locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def new_peer_id() -> str:
        return f"peer_{secrets.token_hex(6)}"

    # ------------------------------------------------------------------ membership
    def _index_add(self, peer: PeerConnection) -> None:
        if peer.chat_id:
            self._chat_rooms.setdefault(peer.chat_id, set()).add(peer.peer_id)
        if peer.session_id:
            self._session_rooms.setdefault(peer.session_id, set()).add(peer.peer_id)
        if peer.project_id:
            self._project_rooms.setdefault(peer.project_id, set()).add(peer.peer_id)
        if peer.scope_key:
            self._scope_rooms.setdefault(peer.scope_key, set()).add(peer.peer_id)

    def _index_remove(self, peer: PeerConnection) -> None:
        for table, key in (
            (self._chat_rooms, peer.chat_id),
            (self._session_rooms, peer.session_id),
            (self._project_rooms, peer.project_id),
            (self._scope_rooms, peer.scope_key),
        ):
            if key and key in table:
                table[key].discard(peer.peer_id)
                if not table[key]:
                    table.pop(key, None)
        if peer.project_id and peer.project_id in self._docs:
            self._docs[peer.project_id].carets.pop(peer.peer_id, None)

    async def register(self, peer: PeerConnection) -> list[dict[str, Any]]:
        self._peers[peer.peer_id] = peer
        self._index_add(peer)
        peers = self.peers_for_peer(peer)
        await self._broadcast_presence_event(peer, "presence.join")
        return peers

    async def unregister(self, peer_id: str) -> None:
        peer = self._peers.pop(peer_id, None)
        if peer is None:
            return
        old_chat, old_session, old_project, old_scope = (
            peer.chat_id,
            peer.session_id,
            peer.project_id,
            peer.scope_key,
        )
        self._index_remove(peer)
        payload = {
            "type": "presence.leave",
            "peer_id": peer.peer_id,
            "handle": peer.handle,
            "chat_id": old_chat,
            "session_id": old_session,
            "project_id": old_project,
        }
        await self._broadcast_to_union(
            chat_id=old_chat,
            session_id=old_session,
            project_id=old_project,
            scope_key=old_scope,
            message=payload,
            exclude_peer_id=peer.peer_id,
        )

    async def switch_room(
        self,
        peer: PeerConnection,
        *,
        scope_key: str,
        team_id: str,
        role: str,
        chat_id: str,
        session_id: str,
        project_id: str,
    ) -> list[dict[str, Any]]:
        old_chat, old_session, old_project, old_scope = (
            peer.chat_id,
            peer.session_id,
            peer.project_id,
            peer.scope_key,
        )
        self._index_remove(peer)
        if (old_chat, old_session, old_project, old_scope) != (
            chat_id,
            session_id,
            project_id,
            scope_key,
        ):
            await self._broadcast_to_union(
                chat_id=old_chat,
                session_id=old_session,
                project_id=old_project,
                scope_key=old_scope,
                message={
                    "type": "presence.leave",
                    "peer_id": peer.peer_id,
                    "handle": peer.handle,
                    "chat_id": old_chat,
                    "session_id": old_session,
                    "project_id": old_project,
                },
                exclude_peer_id=peer.peer_id,
            )
        peer.scope_key = scope_key
        peer.team_id = team_id
        peer.role = role
        peer.chat_id = chat_id
        peer.session_id = session_id
        peer.project_id = project_id
        peer.draft_text = ""
        peer.cursor = None
        peer.following_peer_id = None
        self._index_add(peer)
        await self._broadcast_presence_event(peer, "presence.join")
        return self.peers_for_peer(peer)

    def get_peer(self, peer_id: str) -> PeerConnection | None:
        return self._peers.get(peer_id)

    def peers_for_peer(self, peer: PeerConnection) -> list[dict[str, Any]]:
        """All peers sharing the same active chat, session, project, or team scope."""
        ids: set[str] = set()
        if peer.chat_id:
            ids.update(self._chat_rooms.get(peer.chat_id, ()))
        if peer.session_id:
            ids.update(self._session_rooms.get(peer.session_id, ()))
        if peer.project_id:
            ids.update(self._project_rooms.get(peer.project_id, ()))
        if peer.scope_key.startswith("team:"):
            ids.update(self._scope_rooms.get(peer.scope_key, ()))
        return [
            self._peers[pid].public_dict()
            for pid in ids
            if pid in self._peers
        ]

    # ------------------------------------------------------------------ sending
    async def send_to_peer(self, peer: PeerConnection, message: dict[str, Any]) -> bool:
        try:
            async with peer.send_lock:
                await peer.ws.send_json(message)
            return True
        except Exception:
            return False

    async def _broadcast_ids(
        self, peer_ids: set[str], message: dict[str, Any], exclude_peer_id: str = ""
    ) -> int:
        targets = [
            self._peers[pid]
            for pid in list(peer_ids)
            if pid != exclude_peer_id and pid in self._peers
        ]
        if not targets:
            return 0
        results = await asyncio.gather(
            *(self.send_to_peer(p, message) for p in targets), return_exceptions=True
        )
        return sum(1 for r in results if r is True)

    async def _broadcast_to_union(
        self,
        *,
        chat_id: str = "",
        session_id: str = "",
        project_id: str = "",
        scope_key: str = "",
        message: dict[str, Any],
        exclude_peer_id: str = "",
    ) -> int:
        ids: set[str] = set()
        if chat_id:
            ids.update(self._chat_rooms.get(chat_id, ()))
        if session_id:
            ids.update(self._session_rooms.get(session_id, ()))
        if project_id:
            ids.update(self._project_rooms.get(project_id, ()))
        if scope_key.startswith("team:"):
            ids.update(self._scope_rooms.get(scope_key, ()))
        return await self._broadcast_ids(ids, message, exclude_peer_id=exclude_peer_id)

    async def _broadcast_presence_event(self, peer: PeerConnection, ev_type: str) -> None:
        await self._broadcast_to_union(
            chat_id=peer.chat_id,
            session_id=peer.session_id,
            project_id=peer.project_id,
            scope_key=peer.scope_key,
            message={"type": ev_type, "peer": peer.public_dict()},
            exclude_peer_id=peer.peer_id,
        )

    async def broadcast_chat(
        self, chat_id: str, message: dict[str, Any], *, exclude_peer_id: str = ""
    ) -> int:
        if not chat_id:
            return 0
        ids = set(self._chat_rooms.get(chat_id, ()))
        return await self._broadcast_ids(ids, message, exclude_peer_id=exclude_peer_id)

    async def broadcast_session(
        self, session_id: str, message: dict[str, Any], *, exclude_peer_id: str = ""
    ) -> int:
        if not session_id:
            return 0
        ids = set(self._session_rooms.get(session_id, ()))
        return await self._broadcast_ids(ids, message, exclude_peer_id=exclude_peer_id)

    async def broadcast_project(
        self, project_id: str, message: dict[str, Any], *, exclude_peer_id: str = ""
    ) -> int:
        if not project_id:
            return 0
        ids = set(self._project_rooms.get(project_id, ()))
        return await self._broadcast_ids(ids, message, exclude_peer_id=exclude_peer_id)

    async def broadcast_scope(
        self, scope_key: str, message: dict[str, Any], *, exclude_peer_id: str = ""
    ) -> int:
        if not scope_key:
            return 0
        ids = set(self._scope_rooms.get(scope_key, ()))
        return await self._broadcast_ids(ids, message, exclude_peer_id=exclude_peer_id)

    # ------------------------------------------------------------------ interactive handlers
    async def handle_typing(self, peer: PeerConnection, data: dict[str, Any]) -> None:
        if peer.role == "viewer" or not peer.chat_id:
            return
        raw = str(data.get("text") or "")
        text = raw[:MAX_DRAFT_CHARS]
        is_typing = bool(data.get("is_typing")) and bool(text.strip())
        peer.draft_text = text if is_typing else ""
        peer.draft_updated_at = time.time()
        await self.broadcast_chat(
            peer.chat_id,
            {
                "type": "typing.update",
                "chat_id": peer.chat_id,
                "peer_id": peer.peer_id,
                "handle": peer.handle,
                "display_name": peer.display_name,
                "avatar_url": peer.avatar_url,
                "color": peer.color,
                "is_typing": is_typing,
                "text": peer.draft_text,
            },
            exclude_peer_id=peer.peer_id,
        )

    async def handle_cursor_move(self, peer: PeerConnection, data: dict[str, Any]) -> None:
        now = time.monotonic()
        if now - peer.last_cursor_ts < CURSOR_MIN_INTERVAL_S:
            return
        peer.last_cursor_ts = now
        surface = str(data.get("surface") or "right")
        if surface not in ("left", "right", "dag", "instructions"):
            surface = "right"
        try:
            rx = max(0.0, min(1.0, float(data.get("rx", 0.0))))
            ry = max(0.0, min(1.0, float(data.get("ry", 0.0))))
        except (TypeError, ValueError):
            rx, ry = 0.0, 0.0
        cursor = {
            "surface": surface,
            "anchor_id": str(data.get("anchor_id") or "")[:96],
            "sub_anchor": str(data.get("sub_anchor") or "")[:96],
            "rx": round(rx, 4),
            "ry": round(ry, 4),
            "label": str(data.get("label") or "")[:64],
        }
        peer.cursor = cursor
        msg = {
            "type": "cursor.move",
            "chat_id": peer.chat_id,
            "session_id": peer.session_id,
            "project_id": peer.project_id,
            "peer_id": peer.peer_id,
            "handle": peer.handle,
            "display_name": peer.display_name,
            "avatar_url": peer.avatar_url,
            "color": peer.color,
            "cursor": cursor,
        }
        if surface == "dag" and peer.session_id:
            await self.broadcast_session(peer.session_id, msg, exclude_peer_id=peer.peer_id)
        elif surface == "instructions" and peer.project_id:
            await self.broadcast_project(peer.project_id, msg, exclude_peer_id=peer.peer_id)
        elif peer.chat_id:
            await self.broadcast_chat(peer.chat_id, msg, exclude_peer_id=peer.peer_id)

    async def handle_cursor_leave(self, peer: PeerConnection) -> None:
        peer.cursor = None
        msg = {"type": "cursor.leave", "peer_id": peer.peer_id}
        await self._broadcast_to_union(
            chat_id=peer.chat_id,
            session_id=peer.session_id,
            project_id=peer.project_id,
            message=msg,
            exclude_peer_id=peer.peer_id,
        )

    async def handle_view_state(self, peer: PeerConnection, data: dict[str, Any]) -> None:
        active_view = str(data.get("active_view") or peer.active_view)
        if active_view in ("chat", "dag", "instructions"):
            peer.active_view = active_view
        if "selected_dag_node_id" in data:
            peer.selected_dag_node_id = str(data.get("selected_dag_node_id") or "")[:96]
        if "scroll_anchor" in data and isinstance(data["scroll_anchor"], dict):
            peer.scroll_anchor = {
                "pane": str(data["scroll_anchor"].get("pane") or "right")[:16],
                "turn_id": str(data["scroll_anchor"].get("turn_id") or "")[:96],
                "ratio": max(0.0, min(1.0, float(data["scroll_anchor"].get("ratio") or 0.0))),
            }
        await self._broadcast_to_union(
            chat_id=peer.chat_id,
            session_id=peer.session_id,
            project_id=peer.project_id,
            scope_key=peer.scope_key,
            message={
                "type": "presence.update",
                "peer": peer.public_dict(),
                "scroll_anchor": peer.scroll_anchor,
            },
            exclude_peer_id=peer.peer_id,
        )

    async def handle_follow(self, peer: PeerConnection, data: dict[str, Any]) -> None:
        target_id = str(data.get("target_peer_id") or "").strip() or None
        if target_id == peer.peer_id:
            target_id = None
        peer.following_peer_id = target_id
        await self._broadcast_presence_event(peer, "presence.update")
        # Immediately send target's latest view state to the new follower
        if target_id and target_id in self._peers:
            target = self._peers[target_id]
            await self.send_to_peer(
                peer,
                {
                    "type": "presence.update",
                    "peer": target.public_dict(),
                    "scroll_anchor": target.scroll_anchor,
                },
            )

    # ------------------------------------------------------------------ Phase 3: OT Collaborative Instructions
    def _doc_lock(self, project_id: str) -> asyncio.Lock:
        lock = self._doc_locks.get(project_id)
        if lock is None:
            lock = self._doc_locks[project_id] = asyncio.Lock()
        return lock

    async def get_doc_snapshot(self, project_id: str, workspace_store: Any) -> dict[str, Any] | None:
        if not project_id:
            return None
        async with self._doc_lock(project_id):
            doc = self._docs.get(project_id)
            if doc is None:
                proj = await asyncio.to_thread(workspace_store.get_project_by_id, project_id)
                if proj is None:
                    return None
                doc = SharedDocState(
                    project_id=project_id,
                    scope_key=str(proj["scope_key"]),
                    text=str(proj.get("instructions") or ""),
                    rev=int(proj.get("instructions_rev") or 0),
                )
                self._docs[project_id] = doc
            return {
                "project_id": doc.project_id,
                "text": doc.text,
                "rev": doc.rev,
                "carets": list(doc.carets.values()),
            }

    async def handle_instructions_patch(
        self, peer: PeerConnection, data: dict[str, Any], workspace_store: Any
    ) -> None:
        project_id = str(data.get("project_id") or peer.project_id or "").strip()
        if not project_id or peer.role == "viewer":
            return
        async with self._doc_lock(project_id):
            doc = self._docs.get(project_id)
            if doc is None:
                proj = await asyncio.to_thread(workspace_store.get_project_by_id, project_id)
                if proj is None:
                    return
                if str(proj["scope_key"]) != peer.scope_key:
                    return
                doc = SharedDocState(
                    project_id=project_id,
                    scope_key=str(proj["scope_key"]),
                    text=str(proj.get("instructions") or ""),
                    rev=int(proj.get("instructions_rev") or 0),
                )
                self._docs[project_id] = doc
            elif doc.scope_key != peer.scope_key:
                return

            # Caret-only selection movement (no text edit)
            if data.get("caret_only"):
                start = max(0, min(len(doc.text), int(data.get("caret_start") or 0)))
                end = max(start, min(len(doc.text), int(data.get("caret_end") or start)))
                doc.carets[peer.peer_id] = {
                    "peer_id": peer.peer_id,
                    "handle": peer.handle,
                    "display_name": peer.display_name,
                    "color": peer.color,
                    "start": start,
                    "end": end,
                }
                await self.broadcast_project(
                    project_id,
                    {
                        "type": "instructions.caret",
                        "project_id": project_id,
                        "caret": doc.carets[peer.peer_id],
                    },
                    exclude_peer_id=peer.peer_id,
                )
                return

            base_rev = int(data.get("base_rev", doc.rev))
            pos = max(0, int(data.get("pos", 0)))
            del_len = max(0, int(data.get("del_len", 0)))
            ins_text = str(data.get("ins_text") or "")

            # If client is too stale for our OT buffer, send full resync
            oldest_rev = doc.history[0].rev if doc.history else doc.rev + 1
            if base_rev < doc.rev and base_rev < oldest_rev - 1:
                await self.send_to_peer(
                    peer,
                    {
                        "type": "instructions.resync",
                        "project_id": project_id,
                        "text": doc.text,
                        "rev": doc.rev,
                        "carets": list(doc.carets.values()),
                    },
                )
                return

            op = TextOp(rev=base_rev, pos=pos, del_len=del_len, ins_text=ins_text)
            if base_rev < doc.rev:
                for past in doc.history:
                    if past.rev > base_rev:
                        op = transform_op(op, past)

            next_rev = doc.rev + 1
            applied = TextOp(
                rev=next_rev,
                pos=max(0, min(op.pos, len(doc.text))),
                del_len=max(0, min(op.del_len, len(doc.text) - max(0, min(op.pos, len(doc.text))))),
                ins_text=op.ins_text,
            )
            doc.text = apply_op(doc.text, applied)
            doc.rev = next_rev
            doc.history.append(applied)

            # Transform all other peers' stored carets across the applied op
            for pid, caret in list(doc.carets.items()):
                if pid == peer.peer_id:
                    continue
                caret["start"] = transform_index(int(caret.get("start", 0)), applied)
                caret["end"] = transform_index(int(caret.get("end", 0)), applied)

            raw_caret_start = data.get("caret_start")
            raw_caret_end = data.get("caret_end")
            c_start = (
                max(0, min(len(doc.text), int(raw_caret_start)))
                if raw_caret_start is not None
                else min(len(doc.text), applied.pos + len(applied.ins_text))
            )
            c_end = (
                max(c_start, min(len(doc.text), int(raw_caret_end)))
                if raw_caret_end is not None
                else c_start
            )
            doc.carets[peer.peer_id] = {
                "peer_id": peer.peer_id,
                "handle": peer.handle,
                "display_name": peer.display_name,
                "color": peer.color,
                "start": c_start,
                "end": c_end,
            }

            await asyncio.to_thread(
                workspace_store.save_project_instructions,
                project_id,
                doc.scope_key,
                doc.text,
                doc.rev,
            )

            # Ack to sender + broadcast transformed op to all peers in project
            payload = {
                "type": "instructions.update",
                "project_id": project_id,
                "rev": doc.rev,
                "op": {
                    "pos": applied.pos,
                    "del_len": applied.del_len,
                    "ins_text": applied.ins_text,
                },
                "text": doc.text,
                "editor": {
                    "peer_id": peer.peer_id,
                    "handle": peer.handle,
                    "display_name": peer.display_name,
                    "color": peer.color,
                },
                "carets": list(doc.carets.values()),
            }
            await self.broadcast_project(project_id, payload)

    async def sync_external_instructions(
        self, project_id: str, scope_key: str, text: str, rev: int
    ) -> None:
        """Keep in-memory OT doc coherent when instructions are updated via REST PATCH."""
        async with self._doc_lock(project_id):
            doc = SharedDocState(project_id=project_id, scope_key=scope_key, text=text, rev=rev)
            self._docs[project_id] = doc
            await self.broadcast_project(
                project_id,
                {
                    "type": "instructions.resync",
                    "project_id": project_id,
                    "text": doc.text,
                    "rev": doc.rev,
                    "carets": [],
                },
            )
