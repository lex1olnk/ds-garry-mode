"""Dead Mute Discord bot.

Endpoints:
    POST /event   - snapshot of dead players from the GMod server addon (host-side).
                    {"token": "...", "dead": [{"steamid": "7656...", "name": "Nick"}]}
                    The addon resends it as a heartbeat every ~10 seconds.
    GET  /health  - status JSON.
    GET  /admin   - admin page (HTTP Basic Auth): wire-style linking, links table, settings.
    GET  /admin/events             - SSE stream of the display state (game lobby + Discord voice).
    GET  /admin/api/state          - one-shot JSON state (fallback for SSE).
    POST /admin/api/links          - create/replace a SteamID <-> Discord link.
    DELETE /admin/api/links/{sid}  - remove a link.
    POST /admin/api/settings       - change the announce channel.

Mute logic: a linked player who is in a voice channel gets server-muted while present in `dead`.
Anything else (respawn, heartbeat lost, bot restart, link removed) releases the mute.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import html
import json
import logging
import os
import re
import time
import urllib.parse
from pathlib import Path

import discord
from aiohttp import web
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("dead-mute")

MAX_BODY = 16384
MAX_DEAD = 128
STEAM64_BASE = 76561197960265728
STEAMID64_RE = re.compile(r"^\d{17}$")
STEAM2_RE = re.compile(r"^STEAM_[0-5]:([01]):(\d+)$", re.IGNORECASE)
DISCORD_MENTION_RE = re.compile(r"^<@!?(\d{15,25})>$")
DISCORD_ID_RE = re.compile(r"^\d{15,25}$")


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Environment variable {name} is required (see deploy/.env.example)")
    return value


def _optional_int(name: str) -> int | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"Environment variable {name} must be a number") from None


DISCORD_TOKEN = _require("DISCORD_TOKEN")
GUILD_ID = int(_require("GUILD_ID"))
AUTH_TOKEN = _require("AUTH_TOKEN")
CHANNEL_ID = _optional_int("CHANNEL_ID")
ADMIN_USER = os.getenv("ADMIN_USER", "admin").strip() or "admin"
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()
if ADMIN_PASSWORD == "change-me-admin-password":
    ADMIN_PASSWORD = ""  # placeholder from .env.example: admin panel stays disabled
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8080"))
STALE_SECONDS = float(os.getenv("STALE_SECONDS", "30"))
STATE_FILE = Path(os.getenv("STATE_FILE", "data/state.json"))
LINKS_FILE = Path(os.getenv("LINKS_FILE", "data/links.json"))
SETTINGS_FILE = Path(os.getenv("SETTINGS_FILE", "") or LINKS_FILE.with_name("settings.json"))
DRY_RUN = os.getenv("DRY_RUN", "0").strip().lower() in {"1", "true", "yes", "on"}
SSE_PING_SECONDS = 20.0
SSE_DEBOUNCE = float(os.getenv("SSE_DEBOUNCE", "0.25"))


# --- input parsing ---------------------------------------------------------------------------


def parse_steamid(value: str) -> str | None:
    """Accepts SteamID64 or STEAM_0:X:Y; returns SteamID64 or None."""
    text = str(value).strip()
    if STEAMID64_RE.match(text):
        return text
    match = STEAM2_RE.match(text)
    if match:
        return str(STEAM64_BASE + int(match.group(2)) * 2 + int(match.group(1)))
    return None


def parse_discord_id(value: str) -> int | None:
    """Accepts a raw Discord ID or a mention like <@123...>."""
    text = str(value).strip()
    match = DISCORD_MENTION_RE.match(text)
    if match:
        text = match.group(1)
    if DISCORD_ID_RE.match(text):
        return int(text)
    return None


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class LinkStore:
    """SteamID64 -> Discord user ID mapping, stored in a JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.links: dict[str, int] = {}
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.links = {str(k): int(v) for k, v in data.get("links", {}).items()}
        except FileNotFoundError:
            self.links = {}
        except Exception:
            log.exception("Could not read %s, starting with empty links", self.path)
            self.links = {}

    def save(self) -> None:
        try:
            _write_json(self.path, {"links": {k: str(v) for k, v in self.links.items()}})
        except Exception:
            log.exception("Could not save links to %s", self.path)

    def set(self, steamid: str, discord_id: int) -> None:
        self.links[steamid] = discord_id
        self.save()

    def remove(self, steamid: str) -> None:
        self.links.pop(steamid, None)
        self.save()


class SettingsStore:
    """Runtime settings editable from the admin panel, stored in a JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.announce_channel_id: int | None = None
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            raw = data.get("announce_channel_id")
            self.announce_channel_id = int(raw) if raw not in (None, "") else None
        except FileNotFoundError:
            self.announce_channel_id = None
        except Exception:
            log.exception("Could not read %s, starting with default settings", self.path)
            self.announce_channel_id = None

    def set_announce_channel(self, channel_id: int | None) -> None:
        self.announce_channel_id = channel_id
        try:
            _write_json(self.path, {"announce_channel_id": channel_id})
        except Exception:
            log.exception("Could not save settings to %s", self.path)


class Coordinator:
    """Applies snapshots from the GMod server to Discord voice mutes."""

    def __init__(
        self,
        client: discord.Client,
        guild_id: int,
        links: LinkStore,
        settings: SettingsStore | None = None,
    ) -> None:
        self.client = client
        self.guild_id = guild_id
        self.links = links
        self.settings = settings
        self.on_change = None  # callable invoked whenever the displayed state may have changed
        self.muted: set[int] = set()  # Discord IDs the bot has server-muted
        self.dead: dict[str, str] = {}  # SteamID64 -> nickname (from the latest snapshot)
        self.online: dict[str, str] = {}  # SteamID64 -> nickname of everyone on the game server
        self.last_seen = 0.0  # monotonic time of the latest snapshot; 0 = none yet
        self._retry_at: dict[int, float] = {}
        self._lock = asyncio.Lock()
        self._reconciled = False
        self._warned_channel: int | None = None

    def announce_channel_id(self) -> int | None:
        if self.settings is not None and self.settings.announce_channel_id is not None:
            return self.settings.announce_channel_id
        return CHANNEL_ID

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:
                log.exception("State change callback failed")

    # --- persistence -------------------------------------------------------------------------

    def _load_muted(self) -> set[int]:
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            return {int(x) for x in data.get("muted", [])}
        except FileNotFoundError:
            return set()
        except Exception:
            log.exception("Could not read %s, starting with empty state", STATE_FILE)
            return set()

    def _save(self) -> None:
        try:
            _write_json(STATE_FILE, {"muted": sorted(self.muted)})
        except Exception:
            log.exception("Could not save state to %s", STATE_FILE)

    # --- Discord helpers ---------------------------------------------------------------------

    def guild(self) -> discord.Guild | None:
        return self.client.get_guild(self.guild_id)

    async def _get_member(self, uid: int) -> discord.Member | None:
        guild = self.guild()
        if guild is None:
            return None
        member = guild.get_member(uid)
        if member is not None:
            return member
        try:
            return await guild.fetch_member(uid)
        except discord.NotFound:
            return None

    # --- mute / unmute -----------------------------------------------------------------------

    async def _mute(self, uid: int) -> None:
        if uid in self.muted:
            return
        member = await self._get_member(uid)
        if member is None:
            log.info("Skip mute for %s: not a member of guild %s", uid, self.guild_id)
            return
        if member.voice is None or member.voice.channel is None:
            return  # not in voice right now; a voice event or the next heartbeat will retry

        if DRY_RUN:
            log.info("[dry-run] would mute %s (%s)", member, member.id)
        else:
            try:
                await member.edit(mute=True, reason="Garry's Mod: player died")
            except discord.Forbidden:
                log.error(
                    "No permission to mute %s. Give the bot 'Mute Members' and put its role above the member's.",
                    member,
                )
                return
            except discord.HTTPException:
                log.exception("Failed to mute %s", member)
                return

        self.muted.add(uid)
        self._retry_at.pop(uid, None)
        self._save()
        log.info("Muted %s (%s): dead in GMod", member, member.id)
        self._changed()

    async def _unmute(self, uid: int, reason: str = "Garry's Mod: player respawned") -> None:
        if uid not in self.muted:
            return
        now = time.monotonic()
        if now < self._retry_at.get(uid, 0.0):
            return

        member = await self._get_member(uid)
        if member is not None:
            if DRY_RUN:
                log.info("[dry-run] would unmute %s (%s)", member, member.id)
            else:
                try:
                    await member.edit(mute=False, reason=reason)
                except discord.NotFound:
                    member = None
                except discord.Forbidden:
                    log.error(
                        "No permission to unmute %s (%s). Fix bot permissions/role; it will retry.",
                        member,
                        uid,
                    )
                    self._retry_at[uid] = now + 15
                    return
                except discord.HTTPException as exc:
                    # e.g. 400 "not in a voice channel" — retry later or when the member joins voice
                    log.warning("Could not unmute %s yet (%s); will retry", uid, exc)
                    self._retry_at[uid] = now + 15
                    return

        # Unmuted, dry-run, or the member is no longer in the guild.
        self.muted.discard(uid)
        self._retry_at.pop(uid, None)
        self._save()
        log.info("Unmuted %s", uid)
        self._changed()

    # --- state -------------------------------------------------------------------------------

    def _is_fresh(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        return self.last_seen > 0 and (now - self.last_seen) <= STALE_SECONDS

    def _target_ids(self, now: float | None = None) -> set[int]:
        """Discord IDs that must be muted right now: linked and dead, with a fresh snapshot."""
        if not self._is_fresh(now):
            return set()
        return {self.links.links[sid] for sid in self.dead if sid in self.links.links}

    async def _sync_mutes(self, target: set[int]) -> None:
        for uid in target - self.muted:
            await self._mute(uid)
        for uid in list(self.muted - target):
            await self._unmute(uid)

    async def _announce(self, lines: list[str]) -> None:
        channel_id = self.announce_channel_id()
        if not lines or channel_id is None:
            return
        channel = self.client.get_channel(channel_id)
        if channel is None:
            if self._warned_channel != channel_id:
                self._warned_channel = channel_id
                log.warning(
                    "Announce channel %s not found (check the channel in admin settings / CHANNEL_ID and bot access)",
                    channel_id,
                )
            return
        try:
            await channel.send("\n".join(lines), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as exc:
            log.warning("Could not post to channel %s: %s", channel_id, exc)

    # --- event handling ----------------------------------------------------------------------

    async def handle_snapshot(
        self, dead: dict[str, str], online: dict[str, str] | None = None
    ) -> None:
        async with self._lock:
            now = time.monotonic()
            first = self.last_seen == 0.0
            old = self.dead
            self.dead = dict(dead)
            self.online = dict(online) if online is not None else {}
            self.last_seen = now

            lines: list[str] = []
            if not first:
                for sid, name in dead.items():
                    if sid not in old:
                        lines.append(f"☠️ **{discord.utils.escape_markdown(name)}** умер")
                for sid, name in old.items():
                    if sid not in dead:
                        lines.append(f"✅ **{discord.utils.escape_markdown(name)}** возродился")

            await self._sync_mutes(self._target_ids(now))
            if lines:
                await self._announce(lines)
            self._changed()

    async def handle_voice_state(self, member: discord.Member, after: discord.VoiceState) -> None:
        if member.bot:
            return
        try:
            if after.channel is None:
                return  # left voice: only the displayed state changes
            async with self._lock:
                if member.id in self._target_ids():
                    await self._mute(member.id)  # joined voice while dead
                elif member.id in self.muted:
                    await self._unmute(member.id)  # re-joined voice after respawn / failed offline unmute
        finally:
            self._changed()

    async def links_changed(self) -> None:
        async with self._lock:
            await self._sync_mutes(self._target_ids())
        self._changed()

    async def cleanup_once(self) -> None:
        async with self._lock:
            now = time.monotonic()
            if (self.dead or self.online) and not self._is_fresh(now):
                log.info("No snapshot for %.0f s: server considered offline, releasing mutes", STALE_SECONDS)
                self.dead = {}
                self.online = {}
                self._changed()
            await self._sync_mutes(self._target_ids(now))

    async def cleanup_loop(self) -> None:
        while True:
            await asyncio.sleep(5)
            try:
                await self.cleanup_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Cleanup iteration failed")

    async def reconcile_once(self) -> None:
        """Release mutes left over from a previous bot run."""
        if self._reconciled:
            return
        self._reconciled = True
        async with self._lock:
            loaded = self._load_muted()
            self.muted |= loaded
            if loaded:
                log.info("Found %d mute(s) from a previous run, releasing them", len(loaded))
            for uid in list(loaded):
                await self._unmute(uid, reason="Dead Mute: bot restarted")
            self._save()


# --- HTTP: addon events ----------------------------------------------------------------------


def _parse_people(raw: object, label: str) -> dict[str, str]:
    """Validates a list of {steamid, name} entries into SteamID64 -> nickname."""
    if isinstance(raw, dict) and not raw:
        raw = []  # Lua may encode an empty table as {} instead of []
    if not isinstance(raw, list) or len(raw) > MAX_DEAD:
        raise ValueError(f"'{label}' must be a list")
    people: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError(f"each {label} entry must be an object")
        sid = str(item.get("steamid", "")).strip()
        if not STEAMID64_RE.match(sid):
            raise ValueError(f"bad steamid: {sid!r}")
        name = str(item.get("name") or sid).strip()[:64] or sid
        people[sid] = name
    return people


async def handle_event(
    request: web.Request, client: discord.Client, coordinator: Coordinator
) -> web.Response:
    try:
        raw = await request.text()
        if len(raw) > MAX_BODY:
            raise ValueError("body too large")
        # GMod http.Post sends x-www-form-urlencoded (parameters table), so the JSON
        # travels in the "payload" field. Plain JSON bodies are accepted too (curl, tests).
        if not raw.lstrip().startswith("{"):
            form = urllib.parse.parse_qs(raw, keep_blank_values=True)
            raw = (form.get("payload") or [""])[0]
            if not raw:
                raise ValueError("empty payload: GMod addon must post { payload = json }")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("JSON object expected")
        token = str(data.get("token", ""))
        if not hmac.compare_digest(token.encode(), AUTH_TOKEN.encode()):
            return web.json_response({"ok": False, "error": "bad token"}, status=403)
        dead = _parse_people(data.get("dead"), "dead")
        online = None
        if data.get("players") is not None:
            online = _parse_people(data.get("players"), "players")
    except (ValueError, KeyError, TypeError) as exc:
        raw_preview = re.sub(
            r'("token"\s*:\s*")[^"]*(")', r"\1***\2", raw[:500] if "raw" in locals() else ""
        )
        log.warning(
            "Bad /event request: %s | body=%r | headers=%r",
            exc,
            raw_preview,
            {k: v for k, v in request.headers.items() if k.lower() != "authorization"},
        )
        return web.json_response({"ok": False, "error": f"bad request: {exc}"}, status=400)

    if not client.is_ready():
        return web.json_response({"ok": False, "error": "bot not ready"}, status=503)

    await coordinator.handle_snapshot(dead, online)
    return web.json_response({"ok": True})


# --- HTTP: admin panel -----------------------------------------------------------------------


def _check_admin(request: web.Request) -> web.Response | None:
    if not ADMIN_PASSWORD:
        return web.Response(
            status=503,
            text="Админка выключена: задай ADMIN_PASSWORD в deploy/.env и перезапусти бота.",
        )
    header = request.headers.get("Authorization", "")
    user = password = ""
    if header.startswith("Basic "):
        try:
            decoded = base64.b64decode(header[6:]).decode("utf-8")
            user, _, password = decoded.partition(":")
        except (ValueError, UnicodeDecodeError, binascii.Error):
            user = password = ""
    if hmac.compare_digest(user, ADMIN_USER) and hmac.compare_digest(password, ADMIN_PASSWORD):
        return None
    return web.Response(
        status=401,
        text="Нужен логин и пароль администратора",
        headers={"WWW-Authenticate": 'Basic realm="Dead Mute admin", charset="UTF-8"'},
    )


def _same_origin(request: web.Request) -> bool:
    origin = request.headers.get("Origin")
    if not origin:
        return True
    return urllib.parse.urlparse(origin).netloc == request.host


def _redirect(**params: str) -> web.HTTPSeeOther:
    return web.HTTPSeeOther("/admin?" + urllib.parse.urlencode(params))


# --- HTTP: display state for SSE / REST ------------------------------------------------------


def _member_avatar(member: object) -> str:
    asset = getattr(member, "display_avatar", None)
    if asset is None:
        return ""
    try:
        url = str(asset.replace(size=128))
    except Exception:
        url = str(asset)
    return url if url.startswith("https://") else ""


def _channel_position(channel: object) -> int:
    try:
        return int(getattr(channel, "position", 0) or 0)
    except (TypeError, ValueError):
        return 0


def build_display_state(
    client: discord.Client, links: LinkStore, coordinator: Coordinator
) -> dict:
    """One JSON-serialisable snapshot of everything the admin page displays."""
    fresh = coordinator._is_fresh()
    dead = coordinator.dead if fresh else {}
    online = coordinator.online if fresh else {}

    sids = sorted(
        set(online) | set(dead),
        key=lambda s: ((online.get(s) or dead.get(s) or s).casefold(), s),
    )
    players = [
        {
            "steamid": sid,
            "name": online.get(sid) or dead.get(sid) or sid,
            "dead": sid in dead,
        }
        for sid in sids
    ]

    guild = client.get_guild(GUILD_ID)
    members: dict[str, dict] = {}

    def remember_member(member: object) -> None:
        uid = str(getattr(member, "id", ""))
        if not uid:
            return
        members[uid] = {
            "id": uid,
            "name": str(member),
            "display_name": str(getattr(member, "display_name", None) or member),
            "avatar": _member_avatar(member),
        }

    voice_channels: list[dict] = []
    text_channels: list[dict] = []
    if guild is not None:
        for channel in getattr(guild, "voice_channels", []) or []:
            channel_members = []
            for member in getattr(channel, "members", []) or []:
                if getattr(member, "bot", False):
                    continue
                remember_member(member)
                channel_members.append(
                    {
                        "id": str(member.id),
                        "name": str(member),
                        "display_name": str(getattr(member, "display_name", None) or member),
                        "avatar": _member_avatar(member),
                        "mute": bool(getattr(member, "mute", False)),
                        "deaf": bool(getattr(member, "deaf", False)),
                    }
                )
            channel_members.sort(key=lambda m: (m["display_name"].casefold(), m["id"]))
            voice_channels.append(
                {
                    "id": str(getattr(channel, "id", "")),
                    "name": str(channel),
                    "position": _channel_position(channel),
                    "members": channel_members,
                }
            )
        voice_channels.sort(key=lambda c: (c["position"], c["name"].casefold(), c["id"]))

        for channel in getattr(guild, "text_channels", []) or []:
            text_channels.append(
                {
                    "id": str(channel.id),
                    "name": str(channel),
                    "position": _channel_position(channel),
                }
            )
        text_channels.sort(key=lambda c: (c["position"], c["name"].casefold(), c["id"]))

        for uid in links.links.values():
            member = guild.get_member(uid)
            if member is not None:
                remember_member(member)

    settings = coordinator.settings
    override = settings.announce_channel_id if settings is not None else None
    effective_announce = coordinator.announce_channel_id()

    return {
        "ready": bool(client.is_ready()),
        "guild": {
            "id": str(GUILD_ID),
            "name": str(guild) if guild is not None else "",
            "available": guild is not None,
        },
        "game": {
            "fresh": fresh,
            "stale_seconds": STALE_SECONDS,
            "players": players,
        },
        "discord": {"voice_channels": voice_channels},
        "members": members,
        "links": {str(sid): str(uid) for sid, uid in links.links.items()},
        "muted": [str(uid) for uid in sorted(coordinator.muted)],
        "settings": {
            "announce_channel_id": str(effective_announce) if effective_announce is not None else None,
            "announce_channel_override": str(override) if override is not None else None,
            "announce_channel_default": str(CHANNEL_ID) if CHANNEL_ID is not None else None,
            "text_channels": text_channels,
        },
    }


class StateHub:
    """Coalesces coordinator changes and fans the display state out to SSE clients."""

    def __init__(self, build_state, debounce: float = SSE_DEBOUNCE, ping: float = SSE_PING_SECONDS) -> None:
        self._build = build_state
        self._debounce = max(0.0, debounce)
        self.ping = ping
        self._subscribers: set[asyncio.Queue] = set()
        self._dirty = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._closed = False

    def start(self) -> None:
        if self._task is not None:
            return
        self._closed = False
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._closed = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        for queue in list(self._subscribers):
            self._push(queue, None)
        self._subscribers.clear()

    def snapshot_text(self) -> str:
        return self._encode(self._build())

    @staticmethod
    def _encode(state: dict) -> str:
        return json.dumps(state, ensure_ascii=False, separators=(",", ":"))

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=8)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def notify(self) -> None:
        if self._closed:
            return
        self._dirty.set()

    @staticmethod
    def _push(queue: asyncio.Queue, payload: str | None) -> None:
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            # Slow client: drop the oldest pending frame, the newest full state matters.
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    async def _run(self) -> None:
        while True:
            await self._dirty.wait()
            self._dirty.clear()
            if self._debounce:
                await asyncio.sleep(self._debounce)
            payload = self.snapshot_text()
            for queue in list(self._subscribers):
                self._push(queue, payload)


async def _send_sse_state(response: web.StreamResponse, payload: str) -> None:
    await response.write(f"event: state\ndata: {payload}\n\n".encode("utf-8"))


async def _handle_sse(request: web.Request, hub: StateHub) -> web.StreamResponse:
    response = web.StreamResponse(
        status=200,
        headers={
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
    await response.prepare(request)
    queue = hub.subscribe()
    try:
        await _send_sse_state(response, hub.snapshot_text())
        while True:
            try:
                payload = await asyncio.wait_for(queue.get(), timeout=hub.ping)
            except asyncio.TimeoutError:
                await response.write(b": ping\n\n")
                continue
            if payload is None:
                break
            await _send_sse_state(response, payload)
    except (ConnectionResetError, BrokenPipeError, RuntimeError):
        pass  # browser closed the tab / proxy dropped the stream
    except asyncio.CancelledError:
        raise
    finally:
        hub.unsubscribe(queue)
    return response


def _api_denied(request: web.Request) -> web.Response | None:
    denied = _check_admin(request)
    if denied is None:
        return None
    if denied.status == 503:
        return web.json_response(
            {
                "ok": False,
                "error": "admin_disabled",
                "message": "Админка выключена: задай ADMIN_PASSWORD в deploy/.env и перезапусти бота.",
            },
            status=503,
        )
    headers = {}
    if "WWW-Authenticate" in denied.headers:
        headers["WWW-Authenticate"] = denied.headers["WWW-Authenticate"]
    return web.json_response(
        {"ok": False, "error": "unauthorized", "message": "Нужен логин и пароль администратора"},
        status=401,
        headers=headers,
    )


def _api_error(message: str, status: int = 400, **extra) -> web.Response:
    payload = {"ok": False, "error": message, "message": message}
    payload.update(extra)
    return web.json_response(payload, status=status)


async def _read_json_object(request: web.Request) -> dict:
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise ValueError("Некорректный JSON в теле запроса") from None
    if not isinstance(data, dict):
        raise ValueError("Ожидался JSON-объект")
    return data


def _links_conflicts(links: LinkStore, sid: str, uid: int) -> dict:
    """Existing links that a new SteamID <-> Discord pair would break."""
    conflicts: dict = {}
    other_sid = next(
        (s for s, u in links.links.items() if u == uid and s != sid),
        None,
    )
    if other_sid is not None:
        conflicts["discord"] = {"steamid": other_sid, "discord_id": str(uid)}
    old_uid = links.links.get(sid)
    if old_uid is not None and old_uid != uid:
        conflicts["steamid"] = {"steamid": sid, "discord_id": str(old_uid)}
    return conflicts


def _set_exclusive_link(links: LinkStore, sid: str, uid: int) -> None:
    """Makes the pair the only link for both sides, then stores it."""
    for other_sid, other_uid in list(links.links.items()):
        if other_sid != sid and other_uid == uid:
            links.remove(other_sid)
    links.set(sid, uid)


def _admin_html() -> str:
    return (Path(__file__).resolve().parent / "admin.html").read_text(encoding="utf-8")


def render_admin(ok: str = "", error: str = "") -> str:
    notices = []
    if ok:
        notices.append(f'<div class="notice ok" role="status">{html.escape(ok)}</div>')
    if error:
        notices.append(f'<div class="notice err" role="alert">{html.escape(error)}</div>')
    return _admin_html().replace("<!--SERVER_NOTICES-->", "".join(notices))


def create_app(client: discord.Client, coordinator: Coordinator, links: LinkStore) -> web.Application:
    hub = StateHub(lambda: build_display_state(client, links, coordinator))
    coordinator.on_change = hub.notify
    assets_dir = Path(__file__).resolve().parent

    async def health_handler(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "ok": True,
                "ready": client.is_ready(),
                "muted": len(coordinator.muted),
                "dead": len(coordinator.dead),
                "online": len(coordinator.online),
                "links": len(links.links),
            }
        )

    async def event_handler(request: web.Request) -> web.Response:
        return await handle_event(request, client, coordinator)

    async def admin_page(request: web.Request) -> web.Response:
        denied = _check_admin(request)
        if denied is not None:
            return denied
        page = render_admin(
            ok=request.query.get("ok", ""),
            error=request.query.get("error", ""),
        )
        return web.Response(text=page, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def admin_css(request: web.Request) -> web.Response:
        return web.Response(
            text=(assets_dir / "admin.css").read_text(encoding="utf-8"),
            content_type="text/css",
            headers={"Cache-Control": "no-cache"},
        )

    async def admin_js(request: web.Request) -> web.Response:
        return web.Response(
            text=(assets_dir / "admin.js").read_text(encoding="utf-8"),
            content_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    async def admin_events(request: web.Request) -> web.StreamResponse:
        denied = _check_admin(request)
        if denied is not None:
            return denied
        return await _handle_sse(request, hub)

    def api_guard(request: web.Request) -> web.Response | None:
        denied = _api_denied(request)
        if denied is not None:
            return denied
        if not _same_origin(request):
            return _api_error("Запрос с чужого сайта запрещён", status=403)
        return None

    async def admin_api_state(request: web.Request) -> web.Response:
        denied = _api_denied(request)
        if denied is not None:
            return denied
        return web.Response(
            text=hub.snapshot_text(),
            content_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    async def admin_api_add(request: web.Request) -> web.Response:
        guard = api_guard(request)
        if guard is not None:
            return guard
        try:
            data = await _read_json_object(request)
        except ValueError as exc:
            return _api_error(str(exc), status=400)

        sid = parse_steamid(str(data.get("steamid", "")))
        if sid is None:
            return _api_error("Неверный SteamID: нужен SteamID64 (17 цифр) или STEAM_0:X:Y", status=400)
        raw_uid = data.get("discord_id", "")
        if isinstance(raw_uid, bool):
            raw_uid = ""
        uid = parse_discord_id(str(raw_uid))
        if uid is None:
            return _api_error("Неверный Discord ID: нужно число или упоминание <@123...>", status=400)
        replace = data.get("replace") is True or str(data.get("replace", "")).strip().lower() in {
            "1",
            "true",
            "yes",
        }

        if not client.is_ready():
            return _api_error("Бот ещё не подключился к Discord, попробуй через несколько секунд", status=503)
        guild = client.get_guild(GUILD_ID)
        if guild is None:
            return _api_error("Discord-сервер не найден: проверь GUILD_ID и что бот на сервере", status=503)

        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except discord.NotFound:
                member = None
            except discord.HTTPException as exc:
                log.warning("Could not check Discord member %s: %s", uid, exc)
                return _api_error("Не удалось проверить пользователя Discord, попробуй ещё раз", status=502)
        if member is None:
            return _api_error(f"Пользователь Discord {uid} не найден на сервере", status=404)

        conflicts = _links_conflicts(links, sid, uid)
        if conflicts and not replace:
            return web.json_response(
                {
                    "ok": False,
                    "error": "conflict",
                    "message": "Такая привязка уже существует",
                    "conflicts": conflicts,
                },
                status=409,
            )

        existed = links.links.get(sid) == uid
        _set_exclusive_link(links, sid, uid)
        await coordinator.links_changed()
        log.info(
            "Linked SteamID %s -> Discord %s (%s)%s",
            sid,
            uid,
            member,
            " [replaced existing links]" if conflicts else "",
        )
        return web.json_response(
            {
                "ok": True,
                "link": {"steamid": sid, "discord_id": str(uid)},
                "replaced": conflicts if conflicts else {},
            },
            status=200 if (existed or conflicts) else 201,
        )

    async def admin_api_delete(request: web.Request) -> web.Response:
        guard = api_guard(request)
        if guard is not None:
            return guard
        sid = parse_steamid(request.match_info.get("steamid", ""))
        if sid is None or sid not in links.links:
            return _api_error("Привязка не найдена", status=404)
        links.remove(sid)
        await coordinator.links_changed()
        log.info("Removed link for SteamID %s", sid)
        return web.json_response({"ok": True, "steamid": sid})

    async def admin_api_settings(request: web.Request) -> web.Response:
        guard = api_guard(request)
        if guard is not None:
            return guard
        try:
            data = await _read_json_object(request)
        except ValueError as exc:
            return _api_error(str(exc), status=400)
        if "announce_channel_id" not in data:
            return _api_error("Не передано поле announce_channel_id", status=400)

        raw = data.get("announce_channel_id")
        channel_id: int | None = None
        if raw not in (None, ""):
            if isinstance(raw, bool):
                return _api_error("Неверный ID канала", status=400)
            channel_id = parse_discord_id(str(raw))
            if channel_id is None:
                return _api_error("Неверный ID канала", status=400)
            if not client.is_ready():
                return _api_error("Бот ещё не подключился к Discord, попробуй через несколько секунд", status=503)
            guild = client.get_guild(GUILD_ID)
            if guild is None:
                return _api_error(
                    "Discord-сервер не найден: проверь GUILD_ID и что бот на сервере", status=503
                )
            channel = guild.get_channel(channel_id)
            listed_text = any(
                str(getattr(c, "id", "")) == str(channel_id)
                for c in (getattr(guild, "text_channels", []) or [])
            )
            if channel is None and not listed_text:
                return _api_error("Канал не найден на Discord-сервере", status=404)
            if not isinstance(channel, discord.TextChannel) and not listed_text:
                return _api_error(
                    "Этот канал не текстовый — уведомления можно отправлять только в текстовый канал",
                    status=400,
                )

        settings = coordinator.settings
        if settings is None:
            return _api_error("Настройки недоступны: перезапусти бота", status=503)
        settings.set_announce_channel(channel_id)
        coordinator._changed()
        effective = coordinator.announce_channel_id()
        log.info("Announce channel set to %s (effective %s)", channel_id, effective)
        return web.json_response(
            {
                "ok": True,
                "announce_channel_id": str(effective) if effective is not None else None,
            }
        )

    async def admin_add(request: web.Request) -> web.Response:
        """Form fallback (no JS): add/replace a link, then redirect back to /admin."""
        denied = _check_admin(request)
        if denied is not None:
            return denied
        if not _same_origin(request):
            return web.Response(status=403, text="Forbidden")
        form = await request.post()
        sid = parse_steamid(str(form.get("steamid", "")))
        if sid is None:
            return _redirect(error="Неверный SteamID: нужен SteamID64 (17 цифр) или STEAM_0:X:Y")
        uid = parse_discord_id(str(form.get("discord_id", "")))
        if uid is None:
            return _redirect(error="Неверный Discord ID: нужно число или упоминание <@123...>")

        guild = client.get_guild(GUILD_ID)
        if guild is None or not client.is_ready():
            return _redirect(error="Бот ещё не подключился к Discord, попробуй через несколько секунд")
        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except discord.NotFound:
                member = None
            except discord.HTTPException as exc:
                log.warning("Could not check Discord member %s: %s", uid, exc)
                member = None
        if member is None:
            return _redirect(error=f"Пользователь Discord {uid} не найден на сервере")

        conflicts = _links_conflicts(links, sid, uid)
        _set_exclusive_link(links, sid, uid)
        await coordinator.links_changed()
        log.info("Linked SteamID %s -> Discord %s (%s)", sid, uid, member)
        replaced = " (старые конфликтующие привязки заменены)" if conflicts else ""
        return _redirect(ok=f"Привязано: {sid} → {member} ({uid}){replaced}")

    async def admin_delete(request: web.Request) -> web.Response:
        """Form fallback (no JS): remove a link, then redirect back to /admin."""
        denied = _check_admin(request)
        if denied is not None:
            return denied
        if not _same_origin(request):
            return web.Response(status=403, text="Forbidden")
        form = await request.post()
        sid = parse_steamid(str(form.get("steamid", "")))
        if sid is None or sid not in links.links:
            return _redirect(error="Привязка не найдена")
        links.remove(sid)
        await coordinator.links_changed()
        log.info("Removed link for SteamID %s", sid)
        return _redirect(ok=f"Привязка удалена: {sid}")

    async def on_startup(app: web.Application) -> None:
        hub.start()

    async def on_shutdown(app: web.Application) -> None:
        await hub.stop()
        if coordinator.on_change == hub.notify:
            coordinator.on_change = None

    app = web.Application(client_max_size=MAX_BODY)
    app["hub"] = hub
    app.router.add_get("/health", health_handler)
    app.router.add_post("/event", event_handler)
    app.router.add_get("/admin", admin_page)
    app.router.add_get("/admin/assets/admin.css", admin_css)
    app.router.add_get("/admin/assets/admin.js", admin_js)
    app.router.add_get("/admin/events", admin_events)
    app.router.add_get("/admin/api/state", admin_api_state)
    app.router.add_post("/admin/api/links", admin_api_add)
    app.router.add_delete("/admin/api/links/{steamid}", admin_api_delete)
    app.router.add_post("/admin/api/settings", admin_api_settings)
    # Old form endpoints, kept as a no-JS fallback.
    app.router.add_post("/admin/links", admin_add)
    app.router.add_post("/admin/links/delete", admin_delete)
    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)
    return app


async def main() -> None:
    intents = discord.Intents.none()
    intents.guilds = True
    intents.voice_states = True

    client = discord.Client(intents=intents)
    links = LinkStore(LINKS_FILE)
    settings = SettingsStore(SETTINGS_FILE)
    coordinator = Coordinator(client, GUILD_ID, links, settings)

    @client.event
    async def on_ready() -> None:
        announce_channel = coordinator.announce_channel_id()
        log.info(
            "Discord ready as %s (guild %s%s%s)",
            client.user,
            GUILD_ID,
            ", DRY_RUN" if DRY_RUN else "",
            f", announce channel {announce_channel}" if announce_channel else "",
        )
        if coordinator.guild() is None:
            log.error("Guild %s not found: check GUILD_ID and that the bot is in the server", GUILD_ID)
            return
        await coordinator.reconcile_once()

    @client.event
    async def on_voice_state_update(
        member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        try:
            await coordinator.handle_voice_state(member, after)
        except Exception:
            log.exception("Voice state handling failed for %s", member)

    app = create_app(client, coordinator, links)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, HOST, PORT)
    await site.start()
    log.info("HTTP listening on %s:%s", HOST, PORT)

    cleanup_task = asyncio.create_task(coordinator.cleanup_loop())
    try:
        await client.start(DISCORD_TOKEN)
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        await runner.cleanup()
        if not client.is_closed():
            await client.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
