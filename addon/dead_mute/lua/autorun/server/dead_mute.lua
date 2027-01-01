--[[
    Dead Mute — серверный аддон Garry's Mod.

    Ставится ТОЛЬКО у хоста (кого создаёт карту/сервер): папка dead_mute кладётся в
    garrysmod/addons/ на его компьютере. Игрокам ничего ставить не нужно.

    Итоговый путь: garrysmod/addons/dead_mute/lua/autorun/server/dead_mute.lua

    Аддон отправляет боту снимок сервера:
      dead    — текущие мёртвые игроки (SteamID64 + ник);
      players — все игроки на сервере (для списка в админке).
    Снимок уходит при смерти / возрождении / входе / выходе игрока и каждые HEARTBEAT секунд,
    чтобы бот снял мут, если сервер закрылся или упал.
]]

if not SERVER then return end

local CONFIG = {
    -- Адрес приёма событий на твоём сервере:
    BOT_URL = "https://bot.ulmixcup.online/event",

    -- Тот же секрет, что AUTH_TOKEN в deploy/.env
    AUTH_TOKEN = "change-me-to-a-long-random-string",

    -- Как часто отправлять полный снимок, пока сервер запущен (секунды).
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

local function validSid(sid)
    return type(sid) == "string" and #sid == 17 and sid:match("^%d+$") ~= nil
end

local function sendState()
    local deadList = {}
    for sid, name in pairs(dead) do
        deadList[#deadList + 1] = { steamid = sid, name = name }
    end

    local players = {}
    for _, ply in ipairs(player.GetAll()) do
        if IsValid(ply) and not ply:IsBot() then
            local sid = ply:SteamID64()
            if validSid(sid) then
                players[#players + 1] = { steamid = sid, name = ply:Nick() }
            end
        end
    end

    local payload = util.TableToJSON({
        token = CONFIG.AUTH_TOKEN,
        dead = deadList,
        players = players,
    })

    -- В GMod http.Post вторым аргументом идёт таблица POST-параметров (form-urlencoded),
    -- а не строка, поэтому JSON кладём в поле payload.
    http.Post(CONFIG.BOT_URL, { payload = payload }, function(response, size, headers, code)
        if code and code >= 400 then
            print(string.format("[dead_mute] Бот ответил %s: %s", tostring(code), tostring(response)))
        end
    end, function(err)
        print("[dead_mute] Бот недоступен: " .. tostring(err))
    end)
end

hook.Add("PostPlayerDeath", "DeadMute", function(ply)
    if not IsValid(ply) or ply:IsBot() then return end
    local sid = ply:SteamID64()
    if not validSid(sid) then return end
    dead[sid] = ply:Nick()
    print(string.format("[dead_mute] %s died (SteamID64 %s)", ply:Nick(), sid))
    sendState()
end)

hook.Add("PlayerSpawn", "DeadMute", function(ply)
    if not IsValid(ply) or ply:IsBot() then return end
    local sid = ply:SteamID64()
    if validSid(sid) and dead[sid] ~= nil then
        dead[sid] = nil
        sendState()
    end
end)

hook.Add("PlayerInitialSpawn", "DeadMute", function(ply)
    -- новый игрок зашёл на сервер: обновим список в админке
    timer.Simple(1, function()
        if IsValid(ply) then
            sendState()
        end
    end)
end)

hook.Add("PlayerDisconnected", "DeadMute", function(ply)
    if not IsValid(ply) or ply:IsBot() then return end
    local sid = ply:SteamID64()
    if validSid(sid) then
        dead[sid] = nil
    end
    sendState()
end)

timer.Create("DeadMute_Heartbeat", CONFIG.HEARTBEAT, 0, sendState)

print("[dead_mute] Серверный аддон загружен, события уходят на " .. CONFIG.BOT_URL)
