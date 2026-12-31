"""Dead Mute Discord bot.

Endpoints:
    POST /event   - snapshot of dead players from the GMod server addon (host-side).
                    {"token": "...", "dead": [{"steamid": "7656...", "name": "Nick"}]}
                    The addon resends it as a heartbeat every ~10 seconds.
    GET  /health  - status JSON.
    GET  /admin   - web page (HTTP Basic Auth) for linking SteamID64 -> Discord user.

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
DRY_RUN = os.getenv("DRY_RUN", "0").strip().lower() in {"1", "true", "yes", "on"}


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


class Coordinator:
    """Applies snapshots from the GMod server to Discord voice mutes."""

    def __init__(self, client: discord.Client, guild_id: int, links: LinkStore) -> None:
        self.client = client
        self.guild_id = guild_id
        self.links = links
        self.muted: set[int] = set()  # Discord IDs the bot has server-muted
        self.dead: dict[str, str] = {}  # SteamID64 -> nickname (from the latest snapshot)
        self.online: dict[str, str] = {}  # SteamID64 -> nickname of everyone on the game server
        self.last_seen = 0.0  # monotonic time of the latest snapshot; 0 = none yet
        self._retry_at: dict[int, float] = {}
        self._lock = asyncio.Lock()
        self._reconciled = False
        self._warned_channel = False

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
        if not lines or CHANNEL_ID is None:
            return
        channel = self.client.get_channel(CHANNEL_ID)
        if channel is None:
            if not self._warned_channel:
                self._warned_channel = True
                log.warning("Announce channel %s not found (check CHANNEL_ID and bot access)", CHANNEL_ID)
            return
        try:
            await channel.send("\n".join(lines), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as exc:
            log.warning("Could not post to channel %s: %s", CHANNEL_ID, exc)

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

    async def handle_voice_state(self, member: discord.Member, after: discord.VoiceState) -> None:
        if member.bot or after.channel is None:
            return
        async with self._lock:
            if member.id in self._target_ids():
                await self._mute(member.id)  # joined voice while dead
            elif member.id in self.muted:
                await self._unmute(member.id)  # re-joined voice after respawn / failed offline unmute

    async def links_changed(self) -> None:
        async with self._lock:
            await self._sync_mutes(self._target_ids())

    async def cleanup_once(self) -> None:
        async with self._lock:
            now = time.monotonic()
            if (self.dead or self.online) and not self._is_fresh(now):
                log.info("No snapshot for %.0f s: server considered offline, releasing mutes", STALE_SECONDS)
                self.dead = {}
                self.online = {}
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


def render_admin(
    links: LinkStore,
    guild: discord.Guild | None,
    coordinator: Coordinator,
    ok: str = "",
    error: str = "",
) -> str:
    fresh = coordinator._is_fresh()
    dead = coordinator.dead if fresh else {}
    online = coordinator.online if fresh else {}
    uid_to_sid = {uid: sid for sid, uid in links.links.items()}

    def member_name(uid: int) -> str:
        member = guild.get_member(uid) if guild is not None else None
        return html.escape(str(member)) if member is not None else "—"

    # --- Discord voice participants (live from voice states)
    voice: list[tuple[str, str, int, str | None]] = []
    if guild is not None:
        for channel in getattr(guild, "voice_channels", []):
            for member in getattr(channel, "members", []):
                if getattr(member, "bot", False):
                    continue
                uid = int(member.id)
                voice.append((str(channel), str(member), uid, uid_to_sid.get(uid)))
    voice.sort(key=lambda item: (item[0].lower(), item[1].lower()))

    voice_rows = []
    for channel, mname, uid, sid in voice:
        if sid:
            link_cell = f"<code>{html.escape(sid)}</code>"
            sid_attr = html.escape(sid)
        else:
            link_cell = '<span class="dim">не привязан</span>'
            sid_attr = ""
        voice_rows.append(
            "<tr>"
            f"<td>{html.escape(channel)}</td>"
            f"<td>{html.escape(mname)}</td>"
            f"<td><code>{uid}</code></td>"
            f"<td>{link_cell}</td>"
            f'<td><button type="button" class="pick" data-sid="{sid_attr}" data-uid="{uid}">В форму</button></td>'
            "</tr>"
        )
    if not voice_rows:
        text = "Бот не подключён к Discord" if guild is None else "В голосовом канале никого"
        voice_rows.append(f'<tr><td colspan="5">{text}</td></tr>')
    datalist = "".join(
        f'<option value="{uid}">{html.escape(mname)} — {html.escape(channel)}</option>'
        for channel, mname, uid, _sid in voice
    )

    # --- players currently on the game server (from the addon snapshot)
    online_rows = []
    sids = sorted(
        set(online) | set(dead),
        key=lambda s: (online.get(s) or dead.get(s) or s).lower(),
    )
    for sid in sids:
        name = online.get(sid) or dead.get(sid) or sid
        uid = links.links.get(sid)
        if sid in dead:
            status = '<span class="dead">☠️ мёртв</span>'
        else:
            status = '<span class="alive">жив</span>'
        if uid is not None:
            discord_cell = f"{member_name(uid)}<br><code>{uid}</code>"
            if uid in coordinator.muted:
                discord_cell += ' <span class="muted">мут</span>'
        else:
            discord_cell = '<span class="dim">не привязан</span>'
        online_rows.append(
            "<tr>"
            f"<td>{html.escape(name)}</td>"
            f"<td><code>{html.escape(sid)}</code></td>"
            f"<td>{status}</td>"
            f"<td>{discord_cell}</td>"
            f'<td><button type="button" class="pick" data-sid="{html.escape(sid)}" '
            f'data-uid="{uid if uid is not None else ""}">В форму</button></td>'
            "</tr>"
        )
    if not fresh:
        online_rows.append(
            f'<tr><td colspan="5">Сервер игры не на связи (нет событий дольше {STALE_SECONDS:g} с)</td></tr>'
        )
    elif not online_rows:
        online_rows.append('<tr><td colspan="5">На сервере никого</td></tr>')

    # --- saved links
    rows = []
    for sid, uid in sorted(links.links.items()):
        rows.append(
            "<tr>"
            f"<td><code>{html.escape(sid)}</code></td>"
            f"<td>{member_name(uid)}<br><code>{uid}</code></td>"
            '<td><form method="post" action="/admin/links/delete">'
            f'<input type="hidden" name="steamid" value="{html.escape(sid)}">'
            '<button class="del" type="submit">Удалить</button></form></td>'
            "</tr>"
        )
    if not rows:
        rows.append('<tr><td colspan="3">Пока нет привязок</td></tr>')

    notices = ""
    if ok:
        notices += f'<div class="ok">{html.escape(ok)}</div>'
    if error:
        notices += f'<div class="err">{html.escape(error)}</div>'

    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dead Mute — привязки</title>
<style>
body{{font-family:system-ui,Segoe UI,Arial,sans-serif;background:#1e1f22;color:#e6e6e6;max-width:900px;margin:32px auto;padding:0 16px}}
h1{{font-size:22px}} h2{{font-size:17px;margin-top:28px}}
table{{width:100%;border-collapse:collapse;margin-top:8px}}
th,td{{padding:8px;border-bottom:1px solid #3a3c42;text-align:left;vertical-align:middle}}
code{{background:#2b2d31;padding:2px 5px;border-radius:4px}}
input{{background:#2b2d31;border:1px solid #4a4d55;color:#e6e6e6;padding:8px;border-radius:6px;width:100%;box-sizing:border-box}}
label{{display:block;margin:10px 0 4px;font-size:14px;color:#b5bac1}}
button{{background:#5865f2;border:0;color:#fff;padding:9px 14px;border-radius:6px;cursor:pointer}}
button.del{{background:#da373c;padding:4px 10px}}
button.pick{{background:#3b3d44;padding:4px 10px;font-size:13px}}
.ok{{background:#1f3d2b;border:1px solid #2d7a4f;padding:8px 12px;border-radius:6px;margin:12px 0}}
.err{{background:#43222a;border:1px solid #a13c4e;padding:8px 12px;border-radius:6px;margin:12px 0}}
form.add{{display:grid;grid-template-columns:1fr 1fr auto;gap:10px;align-items:end}}
.note{{color:#b5bac1;font-size:13px}}
.dim{{color:#8b8f98}} .alive{{color:#57f287}} .dead{{color:#ed4245}} .muted{{color:#faa61a}}
</style>
</head>
<body>
<h1>Dead Mute — привязки SteamID → Discord</h1>
{notices}
<h2>Игроки на сервере</h2>
<table>
<thead><tr><th>Ник</th><th>SteamID64</th><th>Статус</th><th>Discord</th><th></th></tr></thead>
<tbody>{''.join(online_rows)}</tbody>
</table>
<h2>В голосовом канале Discord</h2>
<table>
<thead><tr><th>Канал</th><th>Участник</th><th>Discord ID</th><th>SteamID64</th><th></th></tr></thead>
<tbody>{''.join(voice_rows)}</tbody>
</table>
<h2>Добавить привязку</h2>
<form class="add" method="post" action="/admin/links">
  <div><label>SteamID64 (или STEAM_0:X:Y)</label><input name="steamid" required placeholder="76561198..."></div>
  <div><label>Discord ID, &lt;@упоминание&gt; или выбор из голоса</label><input name="discord_id" list="voice-members" required placeholder="123456789012345678"></div>
  <div><button type="submit">Привязать</button></div>
</form>
<datalist id="voice-members">{datalist}</datalist>
<p class="note">Кнопка «В форму» подставляет SteamID и Discord ID в форму выше. Страница сама обновляется раз в 10 секунд.</p>
<h2>Текущие привязки</h2>
<table>
<thead><tr><th>SteamID64</th><th>Discord</th><th></th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>
<script>
(function () {{
  var form = document.querySelector("form.add");
  document.addEventListener("click", function (e) {{
    var btn = e.target.closest ? e.target.closest(".pick") : null;
    if (!btn || !form) return;
    form.querySelector('input[name="steamid"]').value = btn.dataset.sid || "";
    form.querySelector('input[name="discord_id"]').value = btn.dataset.uid || "";
    form.querySelector('input[name="steamid"]').focus();
    window.scrollTo({{ top: 0, behavior: "smooth" }});
  }});
  setInterval(function () {{
    var a = document.activeElement;
    if (!a || (a.tagName !== "INPUT" && a.tagName !== "TEXTAREA")) location.reload();
  }}, 10000);
}})();
</script>
</body>
</html>"""


def create_app(client: discord.Client, coordinator: Coordinator, links: LinkStore) -> web.Application:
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
            links,
            client.get_guild(GUILD_ID),
            coordinator,
            ok=request.query.get("ok", ""),
            error=request.query.get("error", ""),
        )
        return web.Response(text=page, content_type="text/html")

    async def admin_add(request: web.Request) -> web.Response:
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

        links.set(sid, uid)
        await coordinator.links_changed()
        log.info("Linked SteamID %s -> Discord %s (%s)", sid, uid, member)
        return _redirect(ok=f"Привязано: {sid} → {member} ({uid})")

    async def admin_delete(request: web.Request) -> web.Response:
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

    app = web.Application(client_max_size=MAX_BODY)
    app.router.add_get("/health", health_handler)
    app.router.add_post("/event", event_handler)
    app.router.add_get("/admin", admin_page)
    app.router.add_post("/admin/links", admin_add)
    app.router.add_post("/admin/links/delete", admin_delete)
    return app


async def main() -> None:
    intents = discord.Intents.none()
    intents.guilds = True
    intents.voice_states = True

    client = discord.Client(intents=intents)
    links = LinkStore(LINKS_FILE)
    coordinator = Coordinator(client, GUILD_ID, links)

    @client.event
    async def on_ready() -> None:
        log.info(
            "Discord ready as %s (guild %s%s%s)",
            client.user,
            GUILD_ID,
            ", DRY_RUN" if DRY_RUN else "",
            f", announce channel {CHANNEL_ID}" if CHANNEL_ID else "",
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
