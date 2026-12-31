# Dead Mute — мут в Discord, пока ты мёртв в Garry's Mod

Клиентский аддон GMod следит за состоянием игрока (жив / мёртв) и отправляет события боту на VPS.
Бот ставит **server mute** в Discord, пока игрок мёртв, и снимает мут после возрождения.
Живые перестают слышать мёртвого; сам мёртвый живых слышит.

- Хост игры может меняться: аддон ставится каждый игрок себе, а не на сервер игры.
- Голос — в Discord. Бот не заходит в голосовой канал, ему нужно только право «Mute Members».
- Бот — один Python-скрипт (около 60 МБ RAM). Docker не обязателен: на VPS его держит `systemd`,
  а HTTPS даёт `nginx`. Docker-вариант оставлен как альтернатива.

## Структура

```
gmod-dead-mute/
├─ bot/                        # Discord-бот + HTTP-приёмник (Python)
│  ├─ bot.py
│  ├─ requirements.txt
│  ├─ Dockerfile               # необязательно (только для Docker-варианта)
│  └─ .dockerignore
├─ addon/dead_mute/            # клиентский аддон GMod
│  └─ lua/autorun/client/dead_mute.lua
├─ deploy/
│  ├─ dead-mute-bot.service    # systemd-сервис (основной способ)
│  ├─ nginx.dead-mute.conf     # reverse proxy + HTTPS
│  ├─ .env.example
│  ├─ docker-compose.yml       # альтернатива: Docker + Caddy
│  └─ Caddyfile
└─ scripts/
   ├─ test_event.ps1           # проверка события вручную (Windows)
   └─ test_event.sh            # то же для bash
```

## Как работает

1. Аддон раз в 0.5 с проверяет `LocalPlayer():Alive()`.
2. При смене «жив/мёртв» и раз в 10 секунд (heartbeat) шлёт POST на `BOT_URL`:
   `{"token": "...", "discord_id": "...", "alive": false}`.
3. Бот на `alive=false`: если человек в голосовом канале — ставит server mute.
   На `alive=true`: снимает мут, если ставил его он.
4. Если события не приходят дольше `STALE_SECONDS` (игра закрыта, вылетела, дисконнект) — мут снимается.
   При старте бот снимает муты, оставшиеся с прошлого запуска.

## Шаг 1. Бот в Discord

1. Открой <https://discord.com/developers/applications> → **New Application**.
2. Вкладка **Bot** → **Reset Token** → скопируй токен. Это `DISCORD_TOKEN`.
   Privileged intents (Message Content, Server Members, Presence) включать **не нужно**.
3. Пригласи бота на свой сервер (подставь `CLIENT_ID` из вкладки General Information):
   `https://discord.com/api/oauth2/authorize?client_id=CLIENT_ID&permissions=4195328&scope=bot`
   Права: View Channels + Mute Members.
   Если бот не может мутить — подними его роль выше роли участника.
4. Скопируй ID сервера (правый клик по серверу → «Копировать ID сервера») — это `GUILD_ID`.
   Для этого включи Режим разработчика: Настройки Discord → Дополнительно → Режим разработчика.
5. Каждый игрок копирует свой ID пользователя (правый клик по себе → «Копировать ID пользователя»).

## Шаг 2. VPS без Docker (systemd + nginx)

Команды для Ubuntu/Debian. Нужны права `sudo` на VPS.

1. В DNS добавь A-запись, например `bot.example.com` → IP твоего VPS.
   На VPS открой порты **80** и **443** (если включён ufw: `sudo ufw allow 'Nginx Full'`).
2. Подключись к VPS по SSH и выполни:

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
   sudo nano /opt/gmod-dead-mute/deploy/.env   # DISCORD_TOKEN, GUILD_ID, AUTH_TOKEN, DOMAIN
   sudo chown deadmute:deadmute /opt/gmod-dead-mute/deploy/.env
   sudo chmod 600 /opt/gmod-dead-mute/deploy/.env
   ```

3. nginx (если на VPS уже есть сайт — просто добавь этот server-блок рядом):

   ```bash
   sudo cp /opt/gmod-dead-mute/deploy/nginx.dead-mute.conf /etc/nginx/sites-available/dead-mute
   sudo nano /etc/nginx/sites-available/dead-mute   # замени bot.example.com на свой поддомен
   sudo ln -sf /etc/nginx/sites-available/dead-mute /etc/nginx/sites-enabled/dead-mute
   sudo nginx -t && sudo systemctl reload nginx
   sudo certbot --nginx -d bot.example.com
   ```

4. Запусти бота как сервис (он будет сам подниматься после перезагрузки VPS и падений):

   ```bash
   sudo cp /opt/gmod-dead-mute/deploy/dead-mute-bot.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now dead-mute-bot
   sudo systemctl status dead-mute-bot --no-pager
   journalctl -u dead-mute-bot -f
   ```

   В логе должно появиться `Discord ready as ...` и `HTTP listening on 127.0.0.1:8080`.

5. Проверка:

   ```bash
   curl https://bot.example.com/health
   # {"ok": true, "ready": true, "muted": 0}
   ```

   Адрес для аддона: `https://bot.example.com/event`.

Обновление бота в будущем:

```bash
cd /opt/gmod-dead-mute
sudo git pull
sudo systemctl restart dead-mute-bot
```

### Альтернатива: Docker + Caddy

Если Docker уже есть и хочется «одной командой» (Caddy сам получит HTTPS, нужны свободные 80/443):

```bash
cd deploy
cp .env.example .env
nano .env          # DISCORD_TOKEN, GUILD_ID, AUTH_TOKEN, DOMAIN
docker compose up -d --build
docker compose logs -f bot
```

## Шаг 3. Аддон каждому игроку

1. Открой `addon/dead_mute/lua/autorun/client/dead_mute.lua` и заполни `CONFIG`:
   - `BOT_URL` = `https://bot.example.com/event`
   - `AUTH_TOKEN` = тот же секрет, что в `deploy/.env`
   - `DISCORD_ID` = свой ID пользователя Discord
2. Скопируй папку `addon/dead_mute` в `garrysmod/addons/`
   (Steam → ПКМ по Garry's Mod → Управление → Просмотреть локальные файлы → `garrysmod/addons`).
   Должно получиться: `garrysmod/addons/dead_mute/lua/autorun/client/dead_mute.lua`.
3. Полностью перезапусти Garry's Mod, зайди на сервер и в голосовой канал Discord.

`DISCORD_ID` у каждого свой, поэтому аддон настраивает каждый себе сам.

## Проверка без игры

Поставь в `deploy/.env` `DRY_RUN=1` и перезапусти бота:
`sudo systemctl restart dead-mute-bot` (или `docker compose up -d` для Docker).
Бот будет только писать в лог. Затем с ПК:

```powershell
.\scripts\test_event.ps1 -Url https://bot.example.com/event -Token "ТВОЙ_AUTH_TOKEN" -DiscordId "ТВОЙ_ID" -State dead
.\scripts\test_event.ps1 -Url https://bot.example.com/event -Token "ТВОЙ_AUTH_TOKEN" -DiscordId "ТВОЙ_ID" -State alive
```

В логе (`journalctl -u dead-mute-bot -f` или `docker compose logs -f bot`) увидишь
`[dry-run] would mute ...`. После проверки верни `DRY_RUN=0` и снова перезапусти бота.

## Переменные `.env`

| Переменная | Обязательна | Что это |
|---|---|---|
| `DISCORD_TOKEN` | да | Токен бота из Developer Portal |
| `GUILD_ID` | да | ID Discord-сервера |
| `AUTH_TOKEN` | да | Общий секрет бота и аддона |
| `DOMAIN` | да (для Caddy) | Поддомен, указывающий на VPS |
| `STALE_SECONDS` | нет (30) | Через сколько секунд без heartbeat снять мут |
| `DRY_RUN` | нет (0) | `1` — только логировать, не мутить |
| `HOST` | нет (127.0.0.1) | Адрес, на котором слушает бот; в Docker задан `0.0.0.0` |
| `PORT` | нет (8080) | Порт HTTP-приёмника (наружу не публикуется, только через nginx) |
| `STATE_FILE` | нет | Файл состояния; systemd использует `/opt/gmod-dead-mute/data/state.json` |

## Ограничения и заметки

- Server mute действует на всём Discord-сервере, и снять его сам игрок не может. Бот снимает мут при
  возрождении, пропаже heartbeat, своём перезапуске и при повторном входе в голосовой канал.
- Если игрок сам себя замутил, бот это не трогает: снятие server mute не снимает self mute.
- Мут ставится только тем, кто сейчас в голосовом канале. Если человек зашёл в голос уже мёртвым —
  бот замутит его при входе.
- Аддон клиентский: на серверах с запретом клиентских Lua-скриптов он может не работать.
  На listen-сервере друга (кто-то создал карту, остальные подключились) обычно работает.
- `AUTH_TOKEN` лежит в аддоне у каждого игрока — не публикуй его.

## Локальный запуск бота без VPS (опционально)

```powershell
cd bot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy ..\deploy\.env.example .env   # заполнить .env; DOMAIN не нужен
python bot.py
```
