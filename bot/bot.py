"""Discord bot that server-mutes a player in voice chat while they are dead in Garry's Mod.

The GMod client addon sends JSON to POST /event:

    {"token": "<AUTH_TOKEN>", "discord_id": "123456789012345678", "alive": false}

The addon sends the event on every alive/dead change and as a heartbeat every ~10 seconds.
If heartbeats stop (game closed, crash, disconnect), the mute is released after STALE_SECONDS.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import time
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

MAX_BODY = 4096


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Environment variable {name} is required (see deploy/.env.example)")
    return value


DISCORD_TOKEN = _require("DISCORD_TOKEN")
GUILD_ID = int(_require("GUILD_ID"))
AUTH_TOKEN = _require("AUTH_TOKEN")
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8080"))
STALE_SECONDS = float(os.getenv("STALE_SECONDS", "30"))
STATE_FILE = Path(os.getenv("STATE_FILE", "data/state.json"))
DRY_RUN = os.getenv("DRY_RUN", "0").strip().lower() in {"1", "true", "yes", "on"}


class Coordinator:
    """Keeps track of deaths and of the mutes the bot has applied."""

    def __init__(self, client: discord.Client, guild_id: int) -> None:
        self.client = client
        self.guild_id = guild_id
        self.muted: set[int] = set()
        # discord_id -> {"alive": bool, "last_seen": monotonic seconds}
        self.tracked: dict[int, dict] = {}
        self._retry_at: dict[int, float] = {}
        self._lock = asyncio.Lock()
        self._reconciled = False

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
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_FILE.with_suffix(STATE_FILE.suffix + ".tmp")
            tmp.write_text(json.dumps({"muted": sorted(self.muted)}, indent=2), encoding="utf-8")
            tmp.replace(STATE_FILE)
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
            return  # not in a voice channel right now; a heartbeat/voice event will retry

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

    async def _unmute(self, uid: int) -> None:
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
                    await member.edit(mute=False, reason="Garry's Mod: player respawned")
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

    # --- event handling ----------------------------------------------------------------------

    async def handle_event(self, uid: int, alive: bool) -> None:
        async with self._lock:
            self.tracked[uid] = {"alive": alive, "last_seen": time.monotonic()}
            if alive:
                await self._unmute(uid)
            else:
                await self._mute(uid)

    async def handle_voice_state(self, member: discord.Member, after: discord.VoiceState) -> None:
        if member.bot or after.channel is None:
            return
        async with self._lock:
            st = self.tracked.get(member.id)
            fresh_dead = (
                st is not None
                and not st["alive"]
                and time.monotonic() - st["last_seen"] <= STALE_SECONDS
            )
            if member.id in self.muted:
                # Re-joined voice after respawn or after a failed/offline unmute.
                if not fresh_dead:
                    await self._unmute(member.id)
            elif fresh_dead:
                # Joined voice while already dead.
                await self._mute(member.id)

    async def cleanup_once(self) -> None:
        async with self._lock:
            now = time.monotonic()
            for uid in list(self.muted):
                st = self.tracked.get(uid)
                if st is None or st["alive"] or now - st["last_seen"] > STALE_SECONDS:
                    await self._unmute(uid)
            for uid in [
                u
                for u, st in self.tracked.items()
                if now - st["last_seen"] > 600 and u not in self.muted
            ]:
                del self.tracked[uid]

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
            now = time.monotonic()
            for uid in loaded:
                self.tracked.setdefault(uid, {"alive": True, "last_seen": now})
                await self._unmute(uid)
            self._save()


async def handle_event(
    request: web.Request, client: discord.Client, coordinator: Coordinator
) -> web.Response:
    try:
        raw = await request.text()
        if len(raw) > MAX_BODY:
            raise ValueError("body too large")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("JSON object expected")
        token = str(data.get("token", ""))
        if not hmac.compare_digest(token.encode(), AUTH_TOKEN.encode()):
            return web.json_response({"ok": False, "error": "bad token"}, status=403)
        uid = int(str(data["discord_id"]).strip())
        alive = data["alive"]
        if not isinstance(alive, bool):
            raise ValueError("'alive' must be a boolean")
    except (ValueError, KeyError, TypeError) as exc:
        return web.json_response({"ok": False, "error": f"bad request: {exc}"}, status=400)

    if not client.is_ready():
        return web.json_response({"ok": False, "error": "bot not ready"}, status=503)

    await coordinator.handle_event(uid, alive)
    return web.json_response({"ok": True})


async def main() -> None:
    intents = discord.Intents.none()
    intents.guilds = True
    intents.voice_states = True

    client = discord.Client(intents=intents)
    coordinator = Coordinator(client, GUILD_ID)

    @client.event
    async def on_ready() -> None:
        log.info(
            "Discord ready as %s (guild %s%s)",
            client.user,
            GUILD_ID,
            ", DRY_RUN" if DRY_RUN else "",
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

    async def health_handler(request: web.Request) -> web.Response:
        return web.json_response(
            {"ok": True, "ready": client.is_ready(), "muted": len(coordinator.muted)}
        )

    async def event_handler(request: web.Request) -> web.Response:
        return await handle_event(request, client, coordinator)

    app = web.Application(client_max_size=MAX_BODY)
    app.router.add_get("/health", health_handler)
    app.router.add_post("/event", event_handler)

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
