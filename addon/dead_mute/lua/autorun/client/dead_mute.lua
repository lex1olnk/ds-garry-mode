--[[
    Dead Mute — клиентский аддон Garry's Mod.

    Пока игрок мёртв, аддон шлёт боту "alive = false", после возрождения — "alive = true".
    Также раз в HEARTBEAT секунд отправляет текущее состояние (heartbeat), чтобы бот снял мут,
    если игра закрылась или вылетела.

    Установка: заполни CONFIG ниже и положи папку dead_mute в garrysmod/addons/
    Итоговый путь: garrysmod/addons/dead_mute/lua/autorun/client/dead_mute.lua
]]

if not CLIENT then return end

local CONFIG = {
    -- Полный адрес приёма событий на твоём сервере:
    BOT_URL = "https://bot.example.com/event",

    -- Тот же секрет, что AUTH_TOKEN в deploy/.env
    AUTH_TOKEN = "change-me",

    -- Твой Discord ID (число). Включи в Discord: Настройки -> Дополнительно -> Режим разработчика,
    -- затем правый клик по себе -> "Копировать ID пользователя".
    DISCORD_ID = "0",

    -- Как часто отправлять состояние, пока игра запущена (секунды).
    HEARTBEAT = 10,
}

local function isConfigured()
    return CONFIG.BOT_URL ~= ""
        and CONFIG.BOT_URL ~= "https://bot.example.com/event"
        and CONFIG.AUTH_TOKEN ~= ""
        and CONFIG.AUTH_TOKEN ~= "change-me"
        and CONFIG.DISCORD_ID ~= ""
        and CONFIG.DISCORD_ID ~= "0"
end

local lastAlive = nil
local lastSentAt = -1

local function sendState(alive)
    if not isConfigured() then return end

    local body = util.TableToJSON({
        token = CONFIG.AUTH_TOKEN,
        discord_id = CONFIG.DISCORD_ID,
        alive = alive,
    })

    http.Post(CONFIG.BOT_URL, body, function(result)
        if not result then
            print("[dead_mute] Бот недоступен: " .. CONFIG.BOT_URL)
        end
    end)

    lastSentAt = RealTime()
end

local function think()
    local ply = LocalPlayer()
    if not IsValid(ply) then
        lastAlive = nil
        return
    end

    local alive = ply:Alive()

    if lastAlive ~= alive then
        lastAlive = alive
        sendState(alive)
    elseif RealTime() - lastSentAt >= CONFIG.HEARTBEAT then
        sendState(alive)
    end
end

if isConfigured() then
    timer.Create("DeadMute_Think", 0.5, 0, think)
else
    print("[dead_mute] Аддон не настроен: заполни CONFIG в lua/autorun/client/dead_mute.lua")
end
