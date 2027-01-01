# Dead Mute — мут в Discord, пока ты мёртв в Garry's Mod

Серверный аддон GMod шлёт боту список мёртвых игроков. Бот мутит в Discord тех, кто привязан
к SteamID и сидит в голосовом канале, и снимает мут после возрождения.
Живые перестают слышать мёртвого; сам мёртвый живых слышит.

- **Аддон ставит только хост** (кто создаёт карту). Игрокам ничего ставить не нужно.
  Если хосты меняются — папку один раз кладёт каждый, кто может хостить.
- **Привязка SteamID → Discord** — через веб-админку на твоём домене: `https://bot.example.com/admin`.
- **Канал `#garrysmod`** — бот пишет туда смерти и возрождения.
- Бот — один Python-скрипт на VPS (`systemd`), HTTPS и проксирование — через уже стоящий на VPS `Caddy`.

## Структура

```
gmod-dead-mute/
├─ bot/
│  ├─ bot.py
│  ├─ admin.html
│  ├─ admin.css
│  ├─ admin.js
│  └─ requirements.txt
├─ addon/dead_mute/lua/autorun/server/dead_mute.lua   # ставится только у хоста
├─ deploy/
│  ├─ dead-mute-bot.service
│  ├─ Caddyfile.snippet
│  └─ .env.example
└─ scripts/
   ├─ test_event.ps1
   └─ test_event.sh
```

## Как работает

1. Аддон на сервере игры ловит смерть / возрождение / вход / выход игрока и раз в 10 секунд шлёт POST
   на `BOT_URL` (GMod `http.Post` передаёт параметры формой): `payload={"token": "...", "dead": [...], "players": [...]}`.
   `dead` — мёртвые, `players` — все игроки на сервере (для списка в админке). Бот принимает и обычный
   JSON в теле запроса (удобно для `curl` и скриптов из `scripts/`).
2. Бот смотрит привязки: если мёртвый SteamID привязан к пользователю Discord, который сейчас в
   голосовом канале, — ставит ему server mute. После возрождения (или если сервер замолчал дольше
   `STALE_SECONDS`) мут снимается.
3. В канал `#garrysmod` бот пишет `☠️ Nick умер` и `✅ Nick возродился`.

## Шаг 1. Бот в Discord

1. <https://discord.com/developers/applications> → **New Application** → **Bot** → **Reset Token**
   → это `DISCORD_TOKEN`. Privileged intents включать не нужно.
2. Пригласи бота на сервер (подставь `CLIENT_ID` из General Information):
   `https://discord.com/api/oauth2/authorize?client_id=CLIENT_ID&permissions=4197376&scope=bot`
   Права: View Channels, Send Messages, Mute Members. Роль бота должна быть выше роли участника.
3. Создай текстовый канал `garrysmod` и скопируй его ID — это `CHANNEL_ID`
   (не нужны уведомления — оставь `CHANNEL_ID` пустым).
4. Включи Режим разработчика (Настройки → Дополнительно), скопируй ID сервера — это `GUILD_ID`.

## Шаг 2. VPS (Ubuntu/Debian)

1. DNS: A-запись `bot.example.com` → IP VPS. Порты 80 и 443 должны быть открыты
   (`sudo ufw allow 'Caddy'`, если используется ufw).
2. Установка и настройка (nginx не нужен — 80/443 уже занимает Caddy основного проекта):

   ```bash
   sudo apt update
   sudo apt install -y python3 python3-venv git

   sudo git clone https://github.com/lex1olnk/ds-garry-mode.git /opt/gmod-dead-mute
   sudo useradd --system --home /opt/gmod-dead-mute --shell /usr/sbin/nologin deadmute
   sudo mkdir -p /opt/gmod-dead-mute/data
   sudo chown -R deadmute:deadmute /opt/gmod-dead-mute

   sudo python3 -m venv /opt/gmod-dead-mute/.venv
   sudo /opt/gmod-dead-mute/.venv/bin/pip install -r /opt/gmod-dead-mute/bot/requirements.txt

   sudo cp /opt/gmod-dead-mute/deploy/.env.example /opt/gmod-dead-mute/deploy/.env
   sudo nano /opt/gmod-dead-mute/deploy/.env   # DISCORD_TOKEN, GUILD_ID, CHANNEL_ID, AUTH_TOKEN, ADMIN_PASSWORD
   sudo chown deadmute:deadmute /opt/gmod-dead-mute/deploy/.env
   sudo chmod 600 /opt/gmod-dead-mute/deploy/.env
   ```

3. Caddy и HTTPS — добавь блок в конец `/etc/caddy/Caddyfile` (замени `bot.example.com` на свой поддомен):

   ```
   bot.example.com {
       reverse_proxy 127.0.0.1:8080
   }
   ```

   И примени:

   ```bash
   sudo caddy validate --config /etc/caddy/Caddyfile
   sudo systemctl reload caddy
   ```

   Сертификат Caddy получит сам. Если Caddy ещё не установлен — сначала `apt install caddy`
   (он один занимает 80/443), nginx-вариант не нужен.

4. Сервис бота:

   ```bash
   sudo cp /opt/gmod-dead-mute/deploy/dead-mute-bot.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now dead-mute-bot
   journalctl -u dead-mute-bot -f
   ```

   В логе: `Discord ready as ...` и `HTTP listening on 127.0.0.1:8080`.

5. Проверка: `curl https://bot.example.com/health` → `{"ok": true, "ready": true, ...}`.

Обновление бота: `cd /opt/gmod-dead-mute && sudo git pull && sudo systemctl restart dead-mute-bot`.

## Шаг 3. Привязка SteamID → Discord (админка)

1. Открой `https://bot.example.com/admin` — браузер спросит логин и пароль
   (`ADMIN_USER` и `ADMIN_PASSWORD` из `deploy/.env`).
2. Вкладка **«Связывание»** показывает два столбца: **Лобби GMod** (кто сейчас на сервере,
   жив/мёртв) и **Голос Discord** (кто сейчас в голосовом канале, можно выбрать канал в списке
   или искать по нику/ID). Данные приходят вживую по SSE и обновляются без перезагрузки страницы;
   если поток недоступен, админка сама переходит на резервный опрос раз в 5 секунд.
3. Как связать:
   - **Перетащи провод** от розетки игрока к розетке участника голоса (на телефоне и узких
     экранах перетаскивание выключено — работает клик);
   - или **нажми на карточку игрока**, затем на карточку участника в Discord;
   - для тех, кого сейчас нет в списках, — кнопка **«Ввести вручную»**: SteamID64
     (или `STEAM_0:X:Y`) и Discord ID (или упоминание `<@123...>`).
4. Привязка всегда **один к одному**: один SteamID ↔ один Discord-пользователь. Если у игрока
   или пользователя уже есть другая привязка, админка покажет, что именно заменится, и попросит
   подтверждение. Мут пересчитывается сразу: если игрок сейчас мёртв и в голосе — Discord-пользователь
   сразу получит мут.
5. Удалить привязку: клик по проводу, крестик на карточке или кнопка «Удалить» на вкладке
   **«Привязки»** (с подтверждением). На вкладке **«Настройки»** можно выбрать текстовый канал для
   уведомлений о смертях/возрождениях — он сохраняется в `data/settings.json` и применяется сразу.
   Пустой выбор возвращает канал из `CHANNEL_ID` (или выключает уведомления, если он не задан).
6. Если сервер игры не шлёт события дольше `STALE_SECONDS`, в столбце GMod будет «Сервер игры не на
   связи», а мут с игроков снимется. Если аддон старой версии (не шлёт `players`), список игроков
   будет пуст — SteamID64 можно взять из консоли сервера GMod при смерти:
   `[dead_mute] Nick died (SteamID64 7656...)`.

## Шаг 4. Аддон у хоста

1. В `addon/dead_mute/lua/autorun/server/dead_mute.lua` заполни `CONFIG`:
   `BOT_URL = "https://bot.example.com/event"`, `AUTH_TOKEN` (как в `deploy/.env`).
2. Скопируй папку `addon/dead_mute` в `garrysmod/addons/` на ПК того, кто создаёт карту
   (Steam → ПКМ по Garry's Mod → Управление → Просмотреть локальные файлы → `garrysmod/addons`).
   Должно получиться: `garrysmod/addons/dead_mute/lua/autorun/server/dead_mute.lua`.
3. Перезапусти GMod и создай карту. В консоли сервера: `[dead_mute] Серверный аддон загружен...`.

## Проверка без игры

Поставь в `deploy/.env` `DRY_RUN=1` и выполни `sudo systemctl restart dead-mute-bot` (бот будет только
писать в лог; аддон игры на время теста лучше не запускать). Затем с ПК:

```powershell
.\scripts\test_event.ps1 -Url https://bot.example.com/event -Token "AUTH_TOKEN" -SteamId "76561198000000000" -State dead
.\scripts\test_event.ps1 -Url https://bot.example.com/event -Token "AUTH_TOKEN" -SteamId "76561198000000000" -State alive
```

В `journalctl -u dead-mute-bot -f` увидишь `[dry-run] would mute ...`. Верни `DRY_RUN=0` и перезапусти сервис.

## Переменные `.env`

| Переменная | Обязательна | Что это |
|---|---|---|
| `DISCORD_TOKEN` | да | Токен бота |
| `GUILD_ID` | да | ID Discord-сервера |
| `CHANNEL_ID` | нет | ID канала `#garrysmod` для уведомлений |
| `AUTH_TOKEN` | да | Общий секрет бота и аддона |
| `ADMIN_USER` | нет (admin) | Логин в админку |
| `ADMIN_PASSWORD` | да для админки | Пароль в админку |
| `STALE_SECONDS` | нет (30) | Через сколько секунд без событий от сервера снять мут |
| `DRY_RUN` | нет (0) | `1` — только логировать, не мутить |
| `SETTINGS_FILE` | нет | Путь к `settings.json` (по умолчанию рядом с `LINKS_FILE`) |

## Заметки

- Server mute действует на всём Discord-сервере, сам игрок снять его не может. Бот снимает мут при
  возрождении, пропаже событий от сервера, своём перезапуске, удалении привязки и повторном входе
  игрока в голосовой канал.
- Если игрок сам себя замутил — бот это не трогает.
- Мут ставится только тем, кто в голосовом канале; зашёл в голос уже мёртвым — замутит при входе.
- `AUTH_TOKEN` лежит в аддоне у хоста — не публикуй его.
