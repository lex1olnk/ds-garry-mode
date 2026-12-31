--[[
    Dead Mute — серверный аддон Garry's Mod.

    Ставится ТОЛЬКО у хоста (кого создаёт карту/сервер): папка dead_mute кладётся в
    garrysmod/addons/ на его компьютере. Игрокам ничего ставить не нужно.

    Итоговый путь: garrysmod/addons/dead_mute/lua/autorun/server/dead_mute.lua

    Аддон отправляет боту список текущих мёртвых игроков (SteamID64 + ник):
      - сразу при смерти / возрождении / выходе игрока;
      - и каждые HEARTBEAT секунд, чтобы бот снял мут, если сервер закрылся или упал.
]]

if not SERVER then return end

local CONFIG = {
    -- Адрес приёма событий на твоём сервере:
    BOT_URL = "https://bot.example.com/event",

    -- Тот же секрет, что AUTH_TOKEN в deploy/.env
    AUTH_TOKEN = "change-me",

    -- Как часто отправлять полный список мёртвых, пока сервер запущен (секунды).
    HEARTBEAT = 10,
}

local function isConfigured()
    return CONFIG.BOT_URL ~= ""
        and CONFIG.BOT_URL ~= "https://bot.example.com/event"
        and CONFIG.AUTH_TOKEN ~= ""
        and CONFIG.AUTH_TOKEN ~= "change-me"
end

if not isConfigured() then
    print("[dead_mute] Аддон не настроен: заполни CONFIG в lua/autorun/server/dead_mute.lua")
    return
end

local dead = {} -- SteamID64 -> ник

local function sendState()
    local list = {}
    for sid, name in pairs(dead) do
        list[#list + 1] = { steamid = sid, name = name }
    end

    local body = util.TableToJSON({
        token = CONFIG.AUTH_TOKEN,
        dead = list,
    })

    http.Post(CONFIG.BOT_URL, body, function(result)
        if not result then
            print("[dead_mute] Бот недоступен: " .. CONFIG.BOT_URL)
        end
    end)
end

hook.Add("PostPlayerDeath", "DeadMute", function(ply)
    if not IsValid(ply) then return end
    local sid = ply:SteamID64()
    dead[sid] = ply:Nick()
    print(string.format("[dead_mute] %s died (SteamID64 %s)", ply:Nick(), sid))
    sendState()
end)

hook.Add("PlayerSpawn", "DeadMute", function(ply)
    if not IsValid(ply) then return end
    local sid = ply:SteamID64()
    if dead[sid] ~= nil then
        dead[sid] = nil
        sendState()
    end
end)

hook.Add("PlayerDisconnected", "DeadMute", function(ply)
    if not IsValid(ply) then return end
    local sid = ply:SteamID64()
    if dead[sid] ~= nil then
        dead[sid] = nil
        sendState()
    end
end)

timer.Create("DeadMute_Heartbeat", CONFIG.HEARTBEAT, 0, sendState)

print("[dead_mute] Серверный аддон загружен, события уходят на " .. CONFIG.BOT_URL)
