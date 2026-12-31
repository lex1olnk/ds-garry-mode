# Dead Mute — мут в Discord, пока ты мёртв в Garry's Mod

Клиентский аддон GMod шлёт боту «умер / жив», бот ставит **server mute** в Discord на время смерти
и снимает мут после возрождения. Живые перестают слышать мёртвого; сам мёртвый живых слышит.

- Хост игры может меняться — аддон ставится каждый игрок себе, а не на сервер игры.
- Голос в Discord; бот в голосовой канал не заходит, нужно только право «Mute Members».
- Бот — один Python-скрипт, работает на VPS через `systemd`, HTTPS даёт `nginx`.

## Структура

```
gmod-dead-mute/
├─ bot/
│  ├─ bot.py
│  └─ requirements.txt
├─ addon/dead_mute/lua/autorun/client/dead_mute.lua
├─ deploy/
│  ├─ dead-mute-bot.service
│  ├─ nginx.dead-mute.conf
│  └─ .env.example
└─ scripts/
   ├─ test_event.ps1
   └─ test_event.sh
```

## Как работает

1. Аддон раз в 0.5 с проверяет `LocalPlayer():Alive()`. При смене состояния и раз в 10 секунд шлёт
   POST `{token, discord_id, alive}` на `BOT_URL`.
2. Бот на `alive=false` мутит игрока (если тот в голосовом канале), на `alive=true` снимает мут.
3. Если события не приходят дольше `STALE_SECONDS` (игра закрылась, вылет, дисконнект) — мут снимается.
   При старте бот снимает муты, оставшиеся с прошлого запуска.

## Шаг 1. Бот в Discord

1. <https://discord.com/developers/applications> → **New Application** → вкладка **Bot** → **Reset Token**
   → это `DISCORD_TOKEN`. Privileged intents включать не нужно.
2. Пригласи бота на сервер (подставь `CLIENT_ID` из General Information):
   `https://discord.com/api/oauth2/authorize?client_id=CLIENT_ID&permissions=4195328&scope=bot`
   Права: View Channels + Mute Members. Роль бота должна быть выше роли участника.
3. Включи Режим разработчика (Настройки → Дополнительно) и скопируй ID сервера (`GUILD_ID`)
   и ID пользователей (каждый игрок — свой).

## Шаг 2. VPS (Ubuntu/Debian)

1. DNS: A-запись `bot.example.com` → IP VPS. Открой порты 80 и 443
   (`sudo ufw allow 'Nginx Full'`, если используется ufw).
2. Установка и настройка:

   ```bash
   sudo apt update
   sudo apt install -y python3 python3-venv git nginx certbot python3-certbot-nginx

   sudo git clone https://github.com/lex1olnk/ds-garry-mode.git /opt/gmod-dead-mute
   sudo useradd --system --home /opt/gmod-dead-mute --shell /usr/sbin/nologin deadmute
   sudo mkdir -p /opt/gmod-dead-mute/data
   sudo chown -R deadmute:deadmute /opt/gmod-dead-mute

   sudo python3 -m venv /opt/gmod-dead-mute/.venv
   sudo /opt/gmod-dead-mute/.venv/bin/pip install -r /opt/gmod-dead-mute/bot/requirements.txt

   sudo cp /opt/gmod-dead-mute/deploy/.env.example /opt/gmod-dead-mute/deploy/.env
   sudo nano /opt/gmod-dead-mute/deploy/.env   # DISCORD_TOKEN, GUILD_ID, AUTH_TOKEN
   sudo chown deadmute:deadmute /opt/gmod-dead-mute/deploy/.env
   sudo chmod 600 /opt/gmod-dead-mute/deploy/.env
   ```

3. nginx и HTTPS (замени `bot.example.com` на свой поддомен в конфиге):

   ```bash
   sudo cp /opt/gmod-dead-mute/deploy/nginx.dead-mute.conf /etc/nginx/sites-available/dead-mute
   sudo nano /etc/nginx/sites-available/dead-mute
   sudo ln -sf /etc/nginx/sites-available/dead-mute /etc/nginx/sites-enabled/dead-mute
   sudo nginx -t && sudo systemctl reload nginx
   sudo certbot --nginx -d bot.example.com
   ```

4. Сервис бота:

   ```bash
   sudo cp /opt/gmod-dead-mute/deploy/dead-mute-bot.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now dead-mute-bot
   journalctl -u dead-mute-bot -f
   ```

   В логе: `Discord ready as ...` и `HTTP listening on 127.0.0.1:8080`.

5. Проверка: `curl https://bot.example.com/health` → `{"ok": true, "ready": true, "muted": 0}`.

Обновление бота: `cd /opt/gmod-dead-mute && sudo git pull && sudo systemctl restart dead-mute-bot`.

## Шаг 3. Аддон каждому игроку

1. В `addon/dead_mute/lua/autorun/client/dead_mute.lua` заполни `CONFIG`:
   `BOT_URL = "https://bot.example.com/event"`, `AUTH_TOKEN` (как в `.env`), свой `DISCORD_ID`.
2. Скопируй папку `addon/dead_mute` в `garrysmod/addons/`
   (Steam → ПКМ по Garry's Mod → Управление → Просмотреть локальные файлы → `garrysmod/addons`).
3. Перезапусти GMod, зайди на сервер и в голосовой канал Discord.

## Проверка без игры

Поставь в `deploy/.env` `DRY_RUN=1` и выполни `sudo systemctl restart dead-mute-bot` (бот будет только
писать в лог). Затем с ПК:

```powershell
.\scripts\test_event.ps1 -Url https://bot.example.com/event -Token "AUTH_TOKEN" -DiscordId "ID" -State dead
.\scripts\test_event.ps1 -Url https://bot.example.com/event -Token "AUTH_TOKEN" -DiscordId "ID" -State alive
```

В `journalctl -u dead-mute-bot -f` увидишь `[dry-run] would mute ...`. Верни `DRY_RUN=0` и перезапусти сервис.

## Переменные `.env`

| Переменная | Обязательна | Что это |
|---|---|---|
| `DISCORD_TOKEN` | да | Токен бота |
| `GUILD_ID` | да | ID Discord-сервера |
| `AUTH_TOKEN` | да | Общий секрет бота и аддона |
| `STALE_SECONDS` | нет (30) | Через сколько секунд без heartbeat снять мут |
| `DRY_RUN` | нет (0) | `1` — только логировать, не мутить |

## Заметки

- Server mute действует на всём Discord-сервере, сам игрок снять его не может. Бот снимает мут при
  возрождении, пропаже heartbeat, своём перезапуске и повторном входе игрока в голосовой канал.
- Если игрок сам себя замутил — бот это не трогает.
- Мут ставится только тем, кто в голосовом канале; зашёл в голос уже мёртвым — замутит при входе.
- Клиентский Lua может не работать на серверах с его запретом; на listen-сервере друга обычно работает.
- `AUTH_TOKEN` лежит в аддоне у каждого игрока — не публикуй его.
