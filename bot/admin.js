(function () {
  "use strict";

  var byId = function (id) { return document.getElementById(id); };
  var els = {
    pillSse: byId("pill-sse"),
    pillGame: byId("pill-game"),
    pillDiscord: byId("pill-discord"),
    refreshBtn: byId("refresh-btn"),
    tabs: Array.prototype.slice.call(document.querySelectorAll(".tab")),
    tabCountLinks: byId("links-count"),
    panels: {
      link: byId("panel-link"),
      links: byId("panel-links"),
      settings: byId("panel-settings")
    },
    search: byId("search"),
    voiceFilter: byId("voice-filter"),
    manualOpen: byId("manual-open"),
    manualOpen2: byId("manual-open-2"),
    gameOffline: byId("game-offline"),
    gameOfflineText: byId("game-offline-text"),
    board: byId("board"),
    wires: byId("wires"),
    gameColSub: byId("game-col-sub"),
    gameCount: byId("game-count"),
    gameList: byId("game-list"),
    voiceColSub: byId("voice-col-sub"),
    voiceCount: byId("voice-count"),
    voiceList: byId("voice-list"),
    linkHint: byId("link-hint"),
    linksTableWrap: byId("links-table-wrap"),
    linksBody: byId("links-body"),
    linksEmpty: byId("links-empty"),
    settingsForm: byId("settings-form"),
    announceChannel: byId("announce-channel"),
    settingsSave: byId("settings-save"),
    settingsStatus: byId("settings-status"),
    footerState: byId("footer-state"),
    manualModal: byId("manual-modal"),
    manualForm: byId("manual-form"),
    manualSteamid: byId("manual-steamid"),
    manualDiscord: byId("manual-discord"),
    manualDiscordList: byId("manual-discord-list"),
    manualError: byId("manual-error"),
    manualSubmit: byId("manual-submit"),
    confirmModal: byId("confirm-modal"),
    confirmTitle: byId("confirm-title"),
    confirmText: byId("confirm-text"),
    confirmCancel: byId("confirm-cancel"),
    confirmOk: byId("confirm-ok"),
    toasts: byId("toasts")
  };

  var WIRE_COLORS = ["#ff6b6b", "#4fd1c5", "#ffd166", "#7aa2ff", "#c792ea", "#7ee787", "#ff9f6b", "#f472b6"];
  var MOBILE_QUERY = window.matchMedia ? window.matchMedia("(max-width: 700px)") : { matches: false };
  var STORAGE_KEY = "deadmute.voiceFilter";
  var TABS = ["link", "links", "settings"];
  var DEFAULT_HINT = "Потяни провод от розетки игрока к розетке участника голоса. Или нажми на карточку игрока, затем на карточку в Discord. Клик по проводу убирает привязку.";
  var WIRE_TTL_MS = 2000;

  var ICONS = {
    offline: '<svg viewBox="0 0 48 48" aria-hidden="true"><path d="M10 20a20 20 0 0 1 28 0M15.5 26a13 13 0 0 1 17 0M21 32a5 5 0 0 1 6 0" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/><path d="m11 37 26-26" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>',
    gamepad: '<svg viewBox="0 0 48 48" aria-hidden="true"><rect x="6" y="15" width="36" height="20" rx="8" fill="none" stroke="currentColor" stroke-width="2.5"/><path d="M15 22v6M12 25h6M31 23h.1M36 27h.1" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>',
    search: '<svg viewBox="0 0 48 48" aria-hidden="true"><circle cx="21" cy="21" r="12" fill="none" stroke="currentColor" stroke-width="2.5"/><path d="m30 30 10 10" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/><path d="M17 21h8" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>',
    voice: '<svg viewBox="0 0 48 48" aria-hidden="true"><path d="M8 28a16 16 0 0 1 32 0" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/><rect x="6" y="26" width="8" height="13" rx="4" fill="none" stroke="currentColor" stroke-width="2.5"/><rect x="34" y="26" width="8" height="13" rx="4" fill="none" stroke="currentColor" stroke-width="2.5"/><path d="M38 39c0 4-4 6-10 6" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>',
    discord: '<svg viewBox="0 0 48 48" aria-hidden="true"><path d="M16 16c5-2 11-2 16 0 3 4 4 10 4 15-3 2-5 3-8 3l-2-3M16 34l-2 3c-3 0-5-1-8-3 0-5 1-11 4-15" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/><circle cx="18" cy="26" r="2" fill="currentColor"/><circle cx="30" cy="26" r="2" fill="currentColor"/></svg>',
    loading: '<svg viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="24" r="14" fill="none" stroke="currentColor" stroke-width="2.5" stroke-dasharray="6 6" stroke-linecap="round"/></svg>'
  };

  var state = {
    ready: false,
    guild: { available: false, name: "" },
    game: { fresh: false, stale_seconds: 30, players: [] },
    discord: { voice_channels: [] },
    members: {},
    links: {},
    muted: [],
    settings: { announce_channel_id: null, announce_channel_override: null, announce_channel_default: null, text_channels: [] }
  };

  var hasState = false;
  var lastStateTime = null;
  var activeTab = "link";
  var searchQuery = "";
  var selectedVoiceChannel = loadVoiceFilter();
  var voiceFilterSignature = null;
  var selection = null; // { side: "game" | "voice", id: string }
  var visiblePlayerEls = new Map();
  var visibleVoiceEls = new Map();
  var settingsDirty = false;
  var settingsSelection = null;
  var announceOptionsSignature = null;

  var sseMode = "connecting"; // connecting | online | fallback
  var fallbackLastOk = false;
  var eventSource = null;
  var fallbackTimer = 0;
  var connectTimer = 0;

  var drag = null;
  var snapD = null;
  var newWires = new Map();
  var wireAnimated = new Set();
  var wiresRaf = 0;
  var modalStack = [];
  var confirmResolver = null;

  // --- small utilities ------------------------------------------------------------------------

  var ESC_MAP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) { return ESC_MAP[ch]; });
  }

  function setText(el, value) {
    var text = String(value == null ? "" : value);
    if (el.textContent !== text) el.textContent = text;
  }

  function str(value) {
    return value == null ? "" : String(value);
  }

  function initialsOf(name) {
    var parts = str(name).trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return "?";
    var chars = Array.from(parts[0]).slice(0, 2);
    if (parts.length > 1 && parts[1]) chars = [Array.from(parts[0])[0], Array.from(parts[1])[0]];
    return chars.join("").toUpperCase();
  }

  function paletteClass(id) {
    var sum = 0;
    var text = str(id);
    for (var i = 0; i < text.length; i++) sum += text.charCodeAt(i);
    return "pal-" + (sum % 6);
  }

  function safeAvatar(url) {
    return typeof url === "string" && /^https:\/\//.test(url) ? url : "";
  }

  function countLabel(n, one, few, many) {
    var mod10 = n % 10;
    var mod100 = n % 100;
    var word = many;
    if (mod10 === 1 && mod100 !== 11) word = one;
    else if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) word = few;
    return n + " " + word;
  }

  function formatSeconds(value) {
    var num = Number(value);
    if (!isFinite(num) || num < 0) return "30";
    return Number.isInteger(num) ? String(num) : num.toFixed(1);
  }

  function loadVoiceFilter() {
    try {
      return window.localStorage.getItem(STORAGE_KEY) || "all";
    } catch (err) {
      return "all";
    }
  }

  function saveVoiceFilter() {
    try {
      window.localStorage.setItem(STORAGE_KEY, selectedVoiceChannel);
    } catch (err) {
      /* localStorage may be disabled */
    }
  }

  function playerBySid(sid) {
    var list = state.game.players || [];
    for (var i = 0; i < list.length; i++) {
      if (String(list[i].steamid) === String(sid)) return list[i];
    }
    return null;
  }

  function discordPerson(uid) {
    return (state.members && state.members[String(uid)]) || null;
  }

  function memberDisplayName(uid) {
    var person = discordPerson(uid);
    return person ? str(person.display_name || person.name) || String(uid) : String(uid);
  }

  function playerDisplayName(sid) {
    var player = playerBySid(sid);
    return player ? str(player.name) || String(sid) : "Игрок не в игре";
  }

  function playerLabel(sid) {
    var player = playerBySid(sid);
    return player ? "«" + player.name + "»" : String(sid);
  }

  function memberLabel(uid) {
    var person = discordPerson(uid);
    return person ? "«" + (person.display_name || person.name) + "»" : String(uid);
  }

  function isSelected(side, id) {
    return !!(selection && selection.side === side && selection.id === String(id));
  }

  function emptyState(icon, title, text) {
    return '<div class="empty-state">' + icon + "<strong>" + esc(title) + "</strong><span>" + esc(text) + "</span></div>";
  }

  // --- cards: DOM creation / in-place update ---------------------------------------------------

  function createEl(tag, className, html) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (html != null) el.innerHTML = html;
    return el;
  }

  function updateAvatar(avatarEl, person, fallbackName) {
    var name = person ? (person.display_name || person.name || fallbackName) : fallbackName;
    var textEl = avatarEl.querySelector(".avatar-text");
    if (textEl) setText(textEl, initialsOf(name));
    var url = person ? safeAvatar(person.avatar) : "";
    var img = avatarEl.querySelector("img");
    if (url) {
      if (!img) {
        img = document.createElement("img");
        img.alt = "";
        img.loading = "lazy";
        avatarEl.appendChild(img);
      }
      if (img.getAttribute("src") !== url) img.setAttribute("src", url);
    } else if (img) {
      img.remove();
    }
  }

  function createPlayerCard() {
    var el = createEl(
      "article",
      "card player-card",
      '<div class="avatar avatar-game"><span class="avatar-text"></span></div>' +
        '<div class="card-body">' +
          '<div class="card-name"></div>' +
          '<div class="card-id"></div>' +
          '<div class="card-badges">' +
            '<span class="badge badge-status"></span>' +
            '<span class="badge badge-muted" hidden>мут</span>' +
            '<span class="badge badge-linked" hidden></span>' +
          "</div>" +
        "</div>" +
        '<button type="button" class="unlink-mini" data-unlink hidden aria-label="Удалить привязку" title="Удалить привязку">×</button>' +
        '<button type="button" class="socket" data-side="game" aria-label="Розетка игрока" title="Потянуть провод к участнику голоса"></button>'
    );
    el.tabIndex = 0;
    el._refs = {
      name: el.querySelector(".card-name"),
      id: el.querySelector(".card-id"),
      status: el.querySelector(".badge-status"),
      muted: el.querySelector(".badge-muted"),
      linked: el.querySelector(".badge-linked"),
      unlink: el.querySelector(".unlink-mini"),
      socket: el.querySelector(".socket"),
      avatar: el.querySelector(".avatar")
    };
    return el;
  }

  function updatePlayerCard(el, item) {
    var refs = el._refs;
    var sid = str(item.sid);
    var name = str(item.name) || sid;
    el.dataset.key = "p:" + sid;
    el.dataset.sid = sid;
    setText(refs.name, name);
    setText(refs.id, sid);
    el.classList.toggle("dead", !!item.dead);
    el.classList.toggle("linked", item.linkedUid != null);
    el.classList.toggle("selected", isSelected("game", sid));
    refs.status.className = "badge badge-status " + (item.dead ? "badge-dead" : "badge-alive");
    setText(refs.status, item.dead ? "☠ мёртв" : "жив");
    refs.muted.hidden = !item.muted;
    if (item.linkedUid != null) {
      refs.linked.hidden = false;
      setText(refs.linked, "Discord: " + memberDisplayName(item.linkedUid));
      refs.linked.title = "Discord ID " + item.linkedUid;
      refs.unlink.hidden = false;
      refs.unlink.dataset.unlink = sid;
      refs.unlink.setAttribute("aria-label", "Удалить привязку игрока " + name);
    } else {
      refs.linked.hidden = true;
      refs.linked.removeAttribute("title");
      refs.unlink.hidden = true;
      delete refs.unlink.dataset.unlink;
    }
    updateAvatar(refs.avatar, { name: name, display_name: name }, name);
    refs.socket.setAttribute("aria-label", "Провод от игрока " + name);
    refs.socket.title = "Потянуть провод от игрока " + name;
    el.setAttribute(
      "aria-label",
      "Игрок " + name + ", " + (item.dead ? "мёртв" : "жив") + ", " + (item.linkedUid != null ? "привязан" : "не привязан")
    );
    el.title = "Нажми, чтобы выбрать игрока для привязки";
  }

  function createVoiceCard() {
    var el = createEl(
      "article",
      "card voice-card",
      '<button type="button" class="socket" data-side="voice" aria-label="Розетка участника голоса" title="Потянуть провод к игроку"></button>' +
        '<div class="avatar"><span class="avatar-text"></span></div>' +
        '<div class="card-body">' +
          '<div class="card-name"></div>' +
          '<div class="card-id"></div>' +
          '<div class="card-badges">' +
            '<span class="badge badge-channel" hidden></span>' +
            '<span class="badge badge-muted" hidden>мут</span>' +
            '<span class="badge badge-deaf" hidden>звук выкл</span>' +
            '<span class="badge badge-linked" hidden></span>' +
            '<span class="badge badge-dim badge-unlinked">не привязан</span>' +
          "</div>" +
        "</div>" +
        '<button type="button" class="unlink-mini" data-unlink hidden aria-label="Удалить привязку" title="Удалить привязку">×</button>'
    );
    el.tabIndex = 0;
    el._refs = {
      name: el.querySelector(".card-name"),
      id: el.querySelector(".card-id"),
      channel: el.querySelector(".badge-channel"),
      muted: el.querySelector(".badge-muted"),
      deaf: el.querySelector(".badge-deaf"),
      linked: el.querySelector(".badge-linked"),
      unlinked: el.querySelector(".badge-unlinked"),
      unlink: el.querySelector(".unlink-mini"),
      socket: el.querySelector(".socket"),
      avatar: el.querySelector(".avatar")
    };
    return el;
  }

  function updateVoiceCard(el, item) {
    var refs = el._refs;
    var uid = str(item.uid);
    var person = item.person || {};
    var name = str(person.display_name || person.name) || uid;
    el.dataset.key = "v:" + uid;
    el.dataset.uid = uid;
    if (!refs.avatar.dataset.palette) {
      refs.avatar.dataset.palette = "1";
      refs.avatar.classList.add(paletteClass(uid));
    }
    setText(refs.name, name);
    setText(refs.id, uid);
    el.classList.toggle("linked", item.linkedSid != null);
    el.classList.toggle("selected", isSelected("voice", uid));
    el.classList.toggle("bot-muted", !!item.muted);
    updateAvatar(refs.avatar, person, name);

    if (item.showChannel) {
      refs.channel.hidden = false;
      setText(refs.channel, item.channelName || "Голосовой канал");
    } else {
      refs.channel.hidden = true;
    }
    refs.muted.hidden = !item.muted;
    refs.deaf.hidden = !item.deaf;

    if (item.linkedSid != null) {
      refs.linked.hidden = false;
      var linkedName = playerBySid(item.linkedSid);
      setText(refs.linked, "GMod: " + (linkedName ? linkedName.name : item.linkedSid));
      refs.linked.title = "SteamID64 " + item.linkedSid;
      refs.unlinked.hidden = true;
      refs.unlink.hidden = false;
      refs.unlink.dataset.unlink = item.linkedSid;
      refs.unlink.setAttribute("aria-label", "Удалить привязку участника " + name);
    } else {
      refs.linked.hidden = true;
      refs.linked.removeAttribute("title");
      refs.unlinked.hidden = false;
      refs.unlink.hidden = true;
      delete refs.unlink.dataset.unlink;
    }

    refs.socket.setAttribute("aria-label", "Провод от участника " + name);
    refs.socket.title = "Потянуть провод от " + name;
    el.setAttribute(
      "aria-label",
      "Участник голоса " + name + ", " + (item.linkedSid != null ? "привязан" : "не привязан") + (item.muted ? ", мут" : "")
    );
    el.title = "Нажми, чтобы выбрать участника для привязки";
  }

  function reconcileCards(container, items, createFn, updateFn, emptySig, emptyHtml) {
    if (!items.length) {
      if (container._emptySig !== emptySig) {
        container.innerHTML = emptyHtml;
        container._emptySig = emptySig;
      }
      return;
    }
    container._emptySig = null;
    var existing = new Map();
    Array.prototype.slice.call(container.children).forEach(function (child) {
      if (child.classList && child.classList.contains("card") && child.dataset.key) existing.set(child.dataset.key, child);
      else child.remove();
    });
    var wanted = new Set(items.map(function (item) { return item.key; }));
    existing.forEach(function (el, key) {
      if (!wanted.has(key)) {
        el.remove();
        existing.delete(key);
      }
    });
    items.forEach(function (item, index) {
      var el = existing.get(item.key);
      if (!el) {
        el = createFn(item);
        existing.set(item.key, el);
      }
      updateFn(el, item);
      var current = container.children[index] || null;
      if (current !== el) container.insertBefore(el, current);
    });
  }

  // --- rendering: header / footer / tabs -------------------------------------------------------

  function setPill(el, cls, text, title) {
    el.className = "pill " + cls;
    setText(el.querySelector("span"), text);
    if (title) el.title = title;
    else el.removeAttribute("title");
  }

  function renderPills() {
    var sseText = "Подключение…";
    var sseClass = "pill-wait";
    var sseTitle = "";
    if (sseMode === "online") {
      sseText = "Админка на связи";
      sseClass = "pill-on";
    } else if (sseMode === "fallback") {
      if (fallbackLastOk) {
        sseText = "Резервный опрос";
        sseClass = "pill-info";
      } else {
        sseText = "Нет связи с ботом";
        sseClass = "pill-off";
      }
      sseTitle = "SSE недоступен — данные опрашиваются раз в 5 секунд";
    }
    setPill(els.pillSse, sseClass, sseText, sseTitle);

    if (!hasState) {
      setPill(els.pillGame, "pill-wait", "GMod…", "");
      setPill(els.pillDiscord, "pill-wait", "Discord…", "");
      return;
    }
    if (state.game.fresh) {
      setPill(els.pillGame, "pill-on", "GMod на связи", "Аддон присылает события");
    } else {
      setPill(
        els.pillGame,
        "pill-off",
        "GMod не на связи",
        "Нет событий дольше " + formatSeconds(state.game.stale_seconds) + " с"
      );
    }
    if (!state.ready) {
      setPill(els.pillDiscord, "pill-wait", "Discord запускается", "Бот ещё не подключился к Discord");
    } else if (state.guild.available) {
      setPill(els.pillDiscord, "pill-on", "Discord на связи", state.guild.name ? "Сервер: " + state.guild.name : "");
    } else {
      setPill(els.pillDiscord, "pill-off", "Нет Discord-сервера", "Проверь GUILD_ID и что бот приглашён на сервер");
    }
  }

  function renderFooter() {
    if (!hasState) {
      setText(els.footerState, "Данные ещё не загружены");
      return;
    }
    var time = lastStateTime
      ? lastStateTime.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" })
      : "—";
    var mode = sseMode === "online" ? "поток SSE" : sseMode === "fallback" ? "резервный опрос" : "подключение";
    setText(els.footerState, "Обновлено в " + time + " · " + mode);
  }

  function renderTabCount() {
    setText(els.tabCountLinks, Object.keys(state.links).length);
  }

  function renderAll() {
    renderTabCount();
    renderPills();
    renderLists();
    renderLinksTab();
    renderSettings();
    renderFooter();
  }

  // --- rendering: board / lists ----------------------------------------------------------------

  function mutedSet() {
    var set = new Set();
    (state.muted || []).forEach(function (uid) { set.add(String(uid)); });
    return set;
  }

  function buildVoiceFilterOptions(channels) {
    var total = 0;
    var parts = [];
    channels.forEach(function (ch) {
      total += ch.members.length;
      parts.push(ch.id + ":" + ch.members.length + ":" + ch.name);
    });
    var signature = parts.join("|");
    if (signature !== voiceFilterSignature) {
      voiceFilterSignature = signature;
      var html = '<option value="all">Все каналы (' + total + ")</option>";
      channels.forEach(function (ch) {
        html += '<option value="' + esc(ch.id) + '">' + esc(ch.name) + " (" + ch.members.length + ")</option>";
      });
      els.voiceFilter.innerHTML = html;
    }
    if (els.voiceFilter.value !== selectedVoiceChannel) els.voiceFilter.value = selectedVoiceChannel;
  }

  function findLinkedSid(links, uid) {
    var keys = Object.keys(links);
    for (var i = 0; i < keys.length; i++) {
      if (String(links[keys[i]]) === String(uid)) return keys[i];
    }
    return null;
  }

  function renderLists() {
    if (!hasState) {
      visiblePlayerEls = new Map();
      visibleVoiceEls = new Map();
      reconcileCards(
        els.gameList, [], createPlayerCard, updatePlayerCard,
        "loading", emptyState(ICONS.loading, "Загрузка…", "Подключаемся к боту и Discord.")
      );
      reconcileCards(
        els.voiceList, [], createVoiceCard, updateVoiceCard,
        "loading", emptyState(ICONS.loading, "Загрузка…", "Подключаемся к боту и Discord.")
      );
      setText(els.gameCount, "0");
      setText(els.voiceCount, "0");
      els.gameCount.removeAttribute("title");
      els.voiceCount.removeAttribute("title");
      setText(els.gameColSub, "Кто сейчас на сервере");
      setText(els.voiceColSub, "Участники выбранного канала");
      els.gameOffline.hidden = true;
      buildVoiceFilterOptions([]);
      return;
    }

    var players = state.game.players || [];
    var allVoiceChannels = state.discord.voice_channels || [];
    if (selectedVoiceChannel !== "all" && !allVoiceChannels.some(function (ch) { return ch.id === selectedVoiceChannel; })) {
      selectedVoiceChannel = "all";
      saveVoiceFilter();
    }
    buildVoiceFilterOptions(allVoiceChannels);

    var q = searchQuery;
    var muted = mutedSet();

    var gameItems = [];
    players.forEach(function (p) {
      var sid = str(p.steamid);
      var name = str(p.name) || sid;
      if (q && (name + " " + sid).toLowerCase().indexOf(q) === -1) return;
      var linkedUid = state.links[sid] != null ? str(state.links[sid]) : null;
      gameItems.push({
        key: "p:" + sid,
        sid: sid,
        name: name,
        dead: !!p.dead,
        linkedUid: linkedUid,
        muted: linkedUid != null && muted.has(linkedUid)
      });
    });

    var chooser = selectedVoiceChannel === "all"
      ? allVoiceChannels
      : allVoiceChannels.filter(function (ch) { return ch.id === selectedVoiceChannel; });
    var totalVoice = 0;
    allVoiceChannels.forEach(function (ch) { totalVoice += ch.members.length; });

    var voiceItems = [];
    chooser.forEach(function (ch) {
      ch.members.forEach(function (m) {
        var uid = str(m.id);
        var mName = str(m.display_name || m.name) || uid;
        var linkedSid = findLinkedSid(state.links, uid);
        if (q) {
          var hay = (mName + " " + str(m.name) + " " + uid + " " + ch.name + " " + (linkedSid || "")).toLowerCase();
          if (hay.indexOf(q) === -1) return;
        }
        voiceItems.push({
          key: "v:" + uid,
          uid: uid,
          person: m,
          channelId: ch.id,
          channelName: ch.name,
          showChannel: selectedVoiceChannel === "all" && allVoiceChannels.length > 1,
          muted: muted.has(uid),
          deaf: !!m.deaf,
          linkedSid: linkedSid
        });
      });
    });

    var stale = formatSeconds(state.game.stale_seconds);
    var gameEmptySig;
    var gameEmptyHtml;
    if (!state.game.fresh) {
      gameEmptySig = "offline";
      gameEmptyHtml = emptyState(
        ICONS.offline, "Сервер игры не на связи",
        "Нет событий от аддона дольше " + stale + " с. Как только хост создаст карту и зайдёт в игру, игроки появятся здесь."
      );
    } else if (!players.length) {
      gameEmptySig = "no-players";
      gameEmptyHtml = emptyState(
        ICONS.gamepad, "На сервере пока никого",
        "Игроки появятся здесь, когда хост создаст карту и подключится."
      );
    } else if (!gameItems.length) {
      gameEmptySig = "search";
      gameEmptyHtml = emptyState(ICONS.search, "Никого не нашлось", "Попробуй изменить запрос или очисти поиск.");
    } else {
      gameEmptySig = "cards";
      gameEmptyHtml = "";
    }

    var voiceEmptySig;
    var voiceEmptyHtml;
    if (!state.ready || !state.guild.available) {
      voiceEmptySig = "discord";
      voiceEmptyHtml = state.ready
        ? emptyState(ICONS.discord, "Discord-сервер не найден", "Проверь GUILD_ID и что бот приглашён на сервер.")
        : emptyState(ICONS.discord, "Discord запускается", "Бот ещё подключается к Discord. Участники появятся через несколько секунд.");
    } else if (!totalVoice) {
      voiceEmptySig = "no-voice";
      voiceEmptyHtml = emptyState(
        ICONS.voice, "В голосовых каналах никого",
        "Заходи в голосовой канал — участники появятся здесь автоматически."
      );
    } else if (!voiceItems.length) {
      if (q) {
        voiceEmptySig = "search";
        voiceEmptyHtml = emptyState(ICONS.search, "Никого не нашлось", "Попробуй изменить запрос или очисти поиск.");
      } else {
        voiceEmptySig = "empty-channel";
        voiceEmptyHtml = emptyState(ICONS.voice, "В этом канале никого", "Выбери другой голосовой канал или «Все каналы».");
      }
    } else {
      voiceEmptySig = "cards";
      voiceEmptyHtml = "";
    }

    reconcileCards(els.gameList, gameItems, createPlayerCard, updatePlayerCard, gameEmptySig, gameEmptyHtml);
    reconcileCards(els.voiceList, voiceItems, createVoiceCard, updateVoiceCard, voiceEmptySig, voiceEmptyHtml);

    visiblePlayerEls = new Map();
    Array.prototype.slice.call(els.gameList.children).forEach(function (el) {
      if (el.dataset && el.dataset.sid) visiblePlayerEls.set(str(el.dataset.sid), el);
    });
    visibleVoiceEls = new Map();
    Array.prototype.slice.call(els.voiceList.children).forEach(function (el) {
      if (el.dataset && el.dataset.uid) visibleVoiceEls.set(str(el.dataset.uid), el);
    });

    setText(els.gameCount, String(gameItems.length));
    els.gameCount.title = countLabel(players.length, "игрок", "игрока", "игроков");
    setText(els.voiceCount, String(voiceItems.length));
    els.voiceCount.title = countLabel(voiceItems.length, "участник", "участника", "участников");
    if (q) setText(els.gameColSub, "Найдено: " + countLabel(gameItems.length, "игрок", "игрока", "игроков"));
    else setText(els.gameColSub, "Кто сейчас на сервере");

    if (selectedVoiceChannel === "all") {
      setText(els.voiceColSub, "Все голосовые каналы");
    } else {
      var selectedChannel = allVoiceChannels.filter(function (ch) { return ch.id === selectedVoiceChannel; })[0];
      setText(els.voiceColSub, selectedChannel ? selectedChannel.name : "Голосовой канал");
    }

    els.gameOffline.hidden = state.game.fresh;
    if (!state.game.fresh) {
      setText(
        els.gameOfflineText,
        "Сервер игры не на связи: нет событий дольше " + stale + " с. Мут с игроков снят."
      );
    }

    if (selection) {
      var exists = selection.side === "game"
        ? gameItems.some(function (it) { return it.sid === selection.id; })
        : voiceItems.some(function (it) { return it.uid === selection.id; });
      if (!exists) selection = null;
    }
    if (drag) {
      var stillVisible = drag.side === "game" ? visiblePlayerEls.has(drag.itemId) : visibleVoiceEls.has(drag.itemId);
      if (!stillVisible) finishDrag(null, true);
    }
    syncSelection();
    renderWires();
  }

  function updateHint() {
    if (!selection) {
      setText(els.linkHint, DEFAULT_HINT);
      els.linkHint.classList.remove("is-selected");
      return;
    }
    if (selection.side === "game") {
      setText(
        els.linkHint,
        "Выбран игрок " + playerLabel(selection.id) + ". Нажми на участника голоса в Discord, чтобы связать, или потяни провод от его розетки."
      );
    } else {
      setText(
        els.linkHint,
        "Выбран участник " + memberLabel(selection.id) + ". Нажми на игрока в лобби GMod, чтобы связать."
      );
    }
    els.linkHint.classList.add("is-selected");
  }

  function syncSelection() {
    visiblePlayerEls.forEach(function (el, sid) {
      el.classList.toggle("selected", isSelected("game", sid));
    });
    visibleVoiceEls.forEach(function (el, uid) {
      el.classList.toggle("selected", isSelected("voice", uid));
    });
    updateHint();
  }

  // --- rendering: wires ------------------------------------------------------------------------

  function socketCenter(side, id) {
    var el = side === "game" ? visiblePlayerEls.get(str(id)) : visibleVoiceEls.get(str(id));
    if (!el) return null;
    var socket = el.querySelector(".socket");
    if (!socket) return null;
    var rect = socket.getBoundingClientRect();
    return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
  }

  function wirePath(x1, y1, x2, y2) {
    var dx = Math.max(36, Math.abs(x2 - x1) * 0.45);
    var dir = x2 >= x1 ? 1 : -1;
    var c1 = x1 + dx * dir;
    var c2 = x2 - dx * dir;
    return (
      "M " + x1.toFixed(1) + " " + y1.toFixed(1) +
      " C " + c1.toFixed(1) + " " + y1.toFixed(1) +
      ", " + c2.toFixed(1) + " " + y2.toFixed(1) +
      ", " + x2.toFixed(1) + " " + y2.toFixed(1)
    );
  }

  function wireColor(sid, uid) {
    var text = str(sid) + ":" + str(uid);
    var hash = 0;
    for (var i = 0; i < text.length; i++) {
      hash = ((hash << 5) - hash + text.charCodeAt(i)) | 0;
    }
    return WIRE_COLORS[Math.abs(hash) % WIRE_COLORS.length];
  }

  function renderWires() {
    var svg = els.wires;
    if (activeTab !== "link" || MOBILE_QUERY.matches) {
      if (svg._sig !== "hidden") {
        svg.innerHTML = "";
        svg._sig = "hidden";
      }
      return;
    }
    var rect = els.board.getBoundingClientRect();
    if (!rect.width || !rect.height) {
      if (svg._sig !== "hidden") {
        svg.innerHTML = "";
        svg._sig = "hidden";
      }
      return;
    }
    var links = state.links || {};
    Array.from(wireAnimated).forEach(function (key) {
      var sid = key.split(":")[0];
      if (!Object.prototype.hasOwnProperty.call(links, sid)) wireAnimated.delete(key);
    });
    var parts = [];
    Object.keys(links).forEach(function (sid) {
      var uid = str(links[sid]);
      var p = socketCenter("game", sid);
      var v = socketCenter("voice", uid);
      if (!p || !v) return;
      var d = wirePath(p.x - rect.left, p.y - rect.top, v.x - rect.left, v.y - rect.top);
      var key = sid + ":" + uid;
      var isNew = false;
      if (newWires.has(key) && !wireAnimated.has(key)) {
        isNew = true;
        wireAnimated.add(key);
      }
      parts.push(
        '<g class="wire-group" style="color:' + wireColor(sid, uid) + '" data-sid="' + esc(sid) + '" data-uid="' + esc(uid) + '">' +
          '<path class="wire-hit" d="' + d + '"></path>' +
          '<path class="wire-visible' + (isNew ? " is-new" : "") + '" pathLength="1" d="' + d + '"></path>' +
        "</g>"
      );
    });
    if (drag && drag.d) parts.push('<path class="wire-live" d="' + drag.d + '"></path>');
    if (snapD) parts.push('<path class="wire-live wire-snap" d="' + snapD + '"></path>');
    var html = parts.join("");
    if (svg._sig !== html) {
      svg.innerHTML = html;
      svg._sig = html;
    }
  }

  function scheduleWires() {
    if (wiresRaf) return;
    wiresRaf = window.requestAnimationFrame(function () {
      wiresRaf = 0;
      renderWires();
    });
  }

  // --- rendering: links table ------------------------------------------------------------------

  function tableAvatarHtml(name, person, game) {
    var cls = "avatar " + (game ? "avatar-game" : "voice-avatar " + paletteClass(person && person.id ? person.id : name));
    var url = safeAvatar(person && person.avatar);
    return (
      '<div class="' + cls + '">' +
        (url ? '<img src="' + esc(url) + '" alt="" loading="lazy">' : "") +
        '<span class="avatar-text">' + esc(initialsOf(name)) + "</span>" +
      "</div>"
    );
  }

  function renderLinksTab() {
    var entries = Object.keys(state.links).map(function (sid) {
      return { sid: str(sid), uid: str(state.links[sid]) };
    });
    entries.sort(function (a, b) {
      var pa = playerBySid(a.sid);
      var pb = playerBySid(b.sid);
      var na = pa ? str(pa.name).toLowerCase() : "\uffff" + a.sid;
      var nb = pb ? str(pb.name).toLowerCase() : "\uffff" + b.sid;
      return na < nb ? -1 : na > nb ? 1 : 0;
    });

    var html = entries.map(function (entry) {
      var player = playerBySid(entry.sid);
      var playerName = player ? str(player.name) || entry.sid : "Игрок не в игре";
      var person = discordPerson(entry.uid);
      var discordName = person ? str(person.display_name || person.name) || entry.uid : "Не найден на сервере";
      return (
        "<tr>" +
          "<td>" +
            '<div class="table-person">' +
              tableAvatarHtml(playerName, null, true) +
              "<div>" +
                '<div class="cell-main">' + esc(playerName) + "</div>" +
                '<div class="cell-sub">' + esc(entry.sid) + "</div>" +
              "</div>" +
            "</div>" +
          "</td>" +
          "<td>" +
            '<div class="table-person">' +
              tableAvatarHtml(discordName, person, false) +
              "<div>" +
                '<div class="cell-main">' + esc(discordName) + "</div>" +
                '<div class="cell-sub">' + esc(entry.uid) + "</div>" +
              "</div>" +
            "</div>" +
          "</td>" +
          '<td class="table-actions">' +
            '<button type="button" class="btn btn-small btn-danger-ghost" data-delete-sid="' + esc(entry.sid) + '">Удалить</button>' +
          "</td>" +
        "</tr>"
      );
    }).join("");

    if (els.linksBody._html !== html) {
      els.linksBody.innerHTML = html;
      els.linksBody._html = html;
    }
    var hasLinks = entries.length > 0;
    els.linksTableWrap.hidden = !hasLinks;
    els.linksEmpty.hidden = hasLinks;
  }

  // --- rendering: settings ---------------------------------------------------------------------

  function renderSettings() {
    var select = els.announceChannel;
    if (!hasState) {
      if (announceOptionsSignature !== "loading") {
        announceOptionsSignature = "loading";
        select.innerHTML = '<option value="">Загрузка…</option>';
        select.disabled = true;
        els.settingsSave.disabled = true;
      }
      return;
    }
    select.disabled = false;
    els.settingsSave.disabled = false;

    var s = state.settings || {};
    var channels = s.text_channels || [];
    var effective = s.announce_channel_id != null ? str(s.announce_channel_id) : "";
    var fallbackDefault = s.announce_channel_default != null ? str(s.announce_channel_default) : "";
    var emptyLabel = fallbackDefault
      ? "По умолчанию из .env (ID " + fallbackDefault + ")"
      : "Не отправлять уведомления";
    var options = '<option value="">' + esc(emptyLabel) + "</option>";
    channels.forEach(function (ch) {
      options += '<option value="' + esc(ch.id) + '">' + esc(ch.name) + "</option>";
    });
    if (effective && !channels.some(function (ch) { return ch.id === effective; })) {
      options += '<option value="' + esc(effective) + '">Канал ' + esc(effective) + " (из настроек запуска)</option>";
    }
    if (options !== announceOptionsSignature) {
      if (document.activeElement === select) {
        select._pendingOptions = { html: options, sig: options };
      } else {
        select.innerHTML = options;
        announceOptionsSignature = options;
      }
    }

    var desired = settingsDirty ? settingsSelection : effective;
    if (desired == null) desired = "";
    var exists = Array.prototype.some.call(select.options, function (o) { return o.value === desired; });
    var value = exists ? desired : "";
    if (select.value !== value && document.activeElement !== select) select.value = value;
    if (settingsDirty && select.value !== settingsSelection) settingsSelection = select.value;
  }

  // --- state application -----------------------------------------------------------------------

  function applyState(next) {
    if (!next || typeof next !== "object") return;
    hasState = true;
    lastStateTime = new Date();

    state.ready = !!next.ready;
    var guild = next.guild || {};
    state.guild = { available: !!guild.available, name: str(guild.name) };

    var game = next.game || {};
    var players = Array.isArray(game.players) ? game.players : [];
    state.game = {
      fresh: !!game.fresh,
      stale_seconds: Number(game.stale_seconds) > 0 ? Number(game.stale_seconds) : 30,
      players: players
        .filter(function (p) { return p && p.steamid != null; })
        .map(function (p) {
          return { steamid: str(p.steamid), name: str(p.name) || str(p.steamid), dead: !!p.dead };
        })
    };

    var channels = next.discord && Array.isArray(next.discord.voice_channels) ? next.discord.voice_channels : [];
    state.discord = {
      voice_channels: channels.map(function (ch) {
        var members = Array.isArray(ch.members) ? ch.members : [];
        return {
          id: str(ch.id),
          name: str(ch.name) || "Голосовой канал",
          position: Number(ch.position) || 0,
          members: members
            .filter(function (m) { return m && m.id != null && !m.bot; })
            .map(function (m) {
              return {
                id: str(m.id),
                name: str(m.name),
                display_name: str(m.display_name || m.name),
                avatar: safeAvatar(m.avatar),
                mute: !!m.mute,
                deaf: !!m.deaf
              };
            })
        };
      })
    };

    var members = next.members && typeof next.members === "object" ? next.members : {};
    state.members = {};
    Object.keys(members).forEach(function (uid) {
      var m = members[uid] || {};
      state.members[str(uid)] = {
        id: str(uid),
        name: str(m.name),
        display_name: str(m.display_name || m.name),
        avatar: safeAvatar(m.avatar)
      };
    });

    state.links = {};
    var links = next.links && typeof next.links === "object" ? next.links : {};
    Object.keys(links).forEach(function (sid) {
      state.links[str(sid)] = str(links[sid]);
    });

    state.muted = Array.isArray(next.muted) ? next.muted.map(str) : [];

    var settings = next.settings || {};
    var textChannels = Array.isArray(settings.text_channels) ? settings.text_channels : [];
    state.settings = {
      announce_channel_id: settings.announce_channel_id == null ? null : str(settings.announce_channel_id),
      announce_channel_override: settings.announce_channel_override == null ? null : str(settings.announce_channel_override),
      announce_channel_default: settings.announce_channel_default == null ? null : str(settings.announce_channel_default),
      text_channels: textChannels
        .filter(function (c) { return c && c.id != null; })
        .map(function (c) {
          return { id: str(c.id), name: str(c.name) || str(c.id), position: Number(c.position) || 0 };
        })
    };

    renderAll();
  }

  // --- dragging wires --------------------------------------------------------------------------

  function setHoverTarget(target) {
    if (!drag) return;
    var next = target ? target.el : null;
    if (drag.hoverEl === next) return;
    if (drag.hoverEl) drag.hoverEl.classList.remove("drop-target");
    drag.hoverEl = next;
    if (drag.hoverEl) drag.hoverEl.classList.add("drop-target");
  }

  function findDropTarget(x, y) {
    if (!drag) return null;
    var el = document.elementFromPoint(x, y);
    if (!el || !els.board.contains(el)) return null;
    var card = el.closest ? el.closest(".card") : null;
    if (!card || !els.board.contains(card)) return null;
    if (drag.side === "game" && card.dataset.uid) {
      return { el: card, sid: drag.itemId, uid: card.dataset.uid };
    }
    if (drag.side === "voice" && card.dataset.sid) {
      return { el: card, sid: card.dataset.sid, uid: drag.itemId };
    }
    return null;
  }

  function updateDragVisual(clientX, clientY) {
    if (!drag) return;
    drag.clientX = clientX;
    drag.clientY = clientY;
    if (Math.hypot(clientX - drag.startX, clientY - drag.startY) > 3) drag.moved = true;
    var start = socketCenter(drag.side, drag.itemId);
    if (!start) {
      finishDrag(null, true);
      return;
    }
    var rect = els.board.getBoundingClientRect();
    drag.d = wirePath(start.x - rect.left, start.y - rect.top, clientX - rect.left, clientY - rect.top);
    var live = els.wires.querySelector(".wire-live:not(.wire-snap)");
    if (live) live.setAttribute("d", drag.d);
    else renderWires();
    setHoverTarget(findDropTarget(clientX, clientY));
  }

  function onPointerDown(e) {
    var socket = e.target.closest ? e.target.closest(".socket") : null;
    if (!socket || !els.board.contains(socket)) return;
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if (MOBILE_QUERY.matches || drag) return;
    var side = socket.dataset.side;
    var card = socket.closest(".card");
    if (!card) return;
    var itemId = side === "game" ? card.dataset.sid : card.dataset.uid;
    if (!itemId) return;
    e.preventDefault();
    selection = null;
    syncSelection();
    drag = {
      pointerId: e.pointerId,
      side: side,
      itemId: itemId,
      socket: socket,
      hoverEl: null,
      d: "",
      moved: false,
      startX: e.clientX,
      startY: e.clientY,
      clientX: e.clientX,
      clientY: e.clientY
    };
    try {
      socket.setPointerCapture(e.pointerId);
    } catch (err) {
      /* pointer capture is best-effort */
    }
    document.body.classList.add("is-wiring");
    updateDragVisual(e.clientX, e.clientY);
  }

  function onPointerMove(e) {
    if (!drag || e.pointerId !== drag.pointerId) return;
    e.preventDefault();
    updateDragVisual(e.clientX, e.clientY);
  }

  function onPointerUp(e) {
    if (!drag || e.pointerId !== drag.pointerId) return;
    var target = findDropTarget(e.clientX, e.clientY);
    finishDrag(target, false);
  }

  function onPointerCancel(e) {
    if (!drag || e.pointerId !== drag.pointerId) return;
    finishDrag(null, true);
  }

  function finishDrag(target, cancelled) {
    if (!drag) return;
    var info = {
      side: drag.side,
      itemId: drag.itemId,
      moved: drag.moved,
      d: drag.d,
      pointerId: drag.pointerId,
      socket: drag.socket
    };
    setHoverTarget(null);
    try {
      if (info.socket && info.socket.releasePointerCapture) info.socket.releasePointerCapture(info.pointerId);
    } catch (err) {
      /* ignore */
    }
    document.body.classList.remove("is-wiring");
    drag = null;

    var drop = !cancelled && target ? target : null;
    if (info.moved && info.d && !drop) {
      snapD = info.d;
      window.setTimeout(function () {
        if (snapD === info.d) {
          snapD = null;
          renderWires();
        }
      }, 260);
    }
    renderWires();

    if (drop && drop.sid && drop.uid) {
      if (str(state.links[drop.sid]) === str(drop.uid)) {
        showToast("Эта пара уже связана", "info");
        return;
      }
      void linkPair(drop.sid, drop.uid);
    }
  }

  // --- REST API & link/delete flows ------------------------------------------------------------

  async function apiRequest(method, url, body) {
    var options = {
      method: method,
      credentials: "same-origin",
      cache: "no-store",
      headers: { Accept: "application/json" }
    };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    var res;
    try {
      res = await fetch(url, options);
    } catch (err) {
      var netErr = new Error("Нет связи с ботом. Проверь, что он запущен, и попробуй ещё раз.");
      netErr.network = true;
      throw netErr;
    }
    var text = "";
    try {
      text = await res.text();
    } catch (err) {
      text = "";
    }
    var data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (err) {
        data = null;
      }
    }
    if (!res.ok) {
      var message = data && (data.message || data.error)
        ? (data.message || data.error)
        : res.status === 401
          ? "Нужен логин и пароль администратора"
          : res.status === 403
            ? "Запрос отклонён"
            : "Бот ответил ошибкой " + res.status;
      var apiErr = new Error(message);
      apiErr.status = res.status;
      apiErr.data = data;
      throw apiErr;
    }
    return data || {};
  }

  function onLinkSuccess(sid, uid) {
    var key = str(sid) + ":" + str(uid);
    wireAnimated.delete(key);
    newWires.set(key, performance.now() + WIRE_TTL_MS);
    window.setTimeout(function () {
      if (newWires.has(key)) {
        newWires.delete(key);
        scheduleWires();
      }
    }, WIRE_TTL_MS + 50);
    selection = null;
    syncSelection();
    showToast("Связано: " + playerLabel(sid) + " ↔ " + memberLabel(uid), "ok");
    void refreshState(true);
  }

  function conflictSummary(sid, uid, conflicts) {
    var parts = [];
    if (conflicts && conflicts.discord && conflicts.discord.steamid) {
      var otherSid = str(conflicts.discord.steamid);
      parts.push(
        "Пользователь Discord " + memberLabel(uid) + " уже связан с игроком " + playerLabel(otherSid) + " (" + otherSid + ")."
      );
    }
    if (conflicts && conflicts.steamid && conflicts.steamid.discord_id) {
      var oldUid = str(conflicts.steamid.discord_id);
      parts.push(
        "Игрок " + playerLabel(sid) + " уже связан с " + memberLabel(oldUid) + " (" + oldUid + ")."
      );
    }
    if (!parts.length) parts.push("Для игрока или пользователя Discord уже есть другая привязка.");
    return parts.join(" ");
  }

  function askReplace(sid, uid, conflicts) {
    return confirmDialog({
      title: "Заменить существующую привязку?",
      body: conflictSummary(sid, uid, conflicts) + " Новая связь заменит старую — прежняя привязка будет удалена.",
      confirmLabel: "Заменить",
      cancelLabel: "Оставить как есть",
      danger: true
    });
  }

  async function linkPair(sid, uid, options) {
    options = options || {};
    var payload = { steamid: str(sid), discord_id: str(uid), replace: !!options.replace };
    try {
      await apiRequest("POST", "/admin/api/links", payload);
      onLinkSuccess(sid, uid);
      return { ok: true };
    } catch (err) {
      if (err.status === 409 && err.data && err.data.conflicts && !options.replace) {
        var ok = await askReplace(sid, uid, err.data.conflicts);
        if (!ok) return { ok: false, cancelled: true };
        return linkPair(sid, uid, { replace: true, noToast: options.noToast });
      }
      if (!options.noToast) showToast(err.message, "err");
      return { ok: false, error: err };
    }
  }

  async function requestDelete(sid) {
    var sidStr = str(sid);
    if (!Object.prototype.hasOwnProperty.call(state.links, sidStr)) {
      showToast("Привязка уже удалена", "info");
      return;
    }
    var uid = str(state.links[sidStr]);
    var ok = await confirmDialog({
      title: "Удалить привязку?",
      body:
        "Игрок " + playerLabel(sidStr) + " (" + sidStr + ") больше не будет связан с " +
        memberLabel(uid) + " (" + uid + "). Если игрок сейчас мёртв и в голосе, мут снимется.",
      confirmLabel: "Удалить",
      cancelLabel: "Оставить",
      danger: true
    });
    if (!ok) return;
    try {
      await apiRequest("DELETE", "/admin/api/links/" + encodeURIComponent(sidStr));
      newWires.delete(sidStr + ":" + uid);
      wireAnimated.delete(sidStr + ":" + uid);
      showToast("Привязка удалена", "ok");
      await refreshState(true);
    } catch (err) {
      if (err.status === 404) {
        showToast("Привязка уже удалена", "info");
        await refreshState(true);
      } else {
        showToast(err.message, "err");
      }
    }
  }

  // --- toasts ----------------------------------------------------------------------------------

  function dismissToast(el) {
    if (!el || el._leaving) return;
    el._leaving = true;
    el.classList.add("is-leaving");
    window.setTimeout(function () {
      if (el.parentNode) el.remove();
    }, 200);
  }

  function showToast(message, kind) {
    var toast = document.createElement("div");
    toast.className = "toast " + (kind || "info");
    toast.setAttribute("role", kind === "err" ? "alert" : "status");
    toast.textContent = str(message);
    toast.title = "Нажми, чтобы скрыть";
    toast.addEventListener("click", function () { dismissToast(toast); });
    els.toasts.appendChild(toast);
    while (els.toasts.children.length > 4) {
      var first = els.toasts.firstElementChild;
      if (first) first.remove();
      else break;
    }
    window.setTimeout(function () { dismissToast(toast); }, kind === "err" ? 5000 : 3600);
  }

  // --- modals ----------------------------------------------------------------------------------

  function openModal(backdrop, focusEl) {
    var returnFocus = document.activeElement;
    backdrop.hidden = false;
    modalStack.push({ backdrop: backdrop, returnFocus: returnFocus });
    document.body.classList.add("has-modal");
    window.requestAnimationFrame(function () {
      if (focusEl && document.contains(focusEl)) focusEl.focus();
    });
  }

  function closeModal(backdrop) {
    if (backdrop.hidden) return;
    backdrop.hidden = true;
    var index = -1;
    for (var i = 0; i < modalStack.length; i++) {
      if (modalStack[i].backdrop === backdrop) {
        index = i;
        break;
      }
    }
    var item = index >= 0 ? modalStack.splice(index, 1)[0] : null;
    if (!modalStack.length) document.body.classList.remove("has-modal");
    if (item && item.returnFocus && document.contains(item.returnFocus)) {
      try {
        item.returnFocus.focus();
      } catch (err) {
        /* ignore */
      }
    }
  }

  function topModal() {
    return modalStack.length ? modalStack[modalStack.length - 1].backdrop : null;
  }

  function confirmDialog(opts) {
    return new Promise(function (resolve) {
      if (confirmResolver) {
        var previous = confirmResolver;
        confirmResolver = null;
        closeModal(els.confirmModal);
        previous(false);
      }
      els.confirmTitle.textContent = opts.title || "Подтверждение";
      els.confirmText.textContent = opts.body || "";
      els.confirmOk.textContent = opts.confirmLabel || "Подтвердить";
      els.confirmOk.className = "btn " + (opts.danger ? "btn-danger" : "btn-primary");
      els.confirmCancel.textContent = opts.cancelLabel || "Отмена";
      confirmResolver = resolve;
      openModal(els.confirmModal, els.confirmCancel);
    });
  }

  function settleConfirm(value) {
    if (!confirmResolver) {
      closeModal(els.confirmModal);
      return;
    }
    var resolve = confirmResolver;
    confirmResolver = null;
    closeModal(els.confirmModal);
    resolve(!!value);
  }

  function setManualError(message) {
    if (message) {
      els.manualError.textContent = message;
      els.manualError.hidden = false;
    } else {
      els.manualError.textContent = "";
      els.manualError.hidden = true;
    }
  }

  function openManualModal() {
    setManualError("");
    els.manualForm.reset();
    if (selection && selection.side === "game") els.manualSteamid.value = selection.id;
    if (selection && selection.side === "voice") els.manualDiscord.value = selection.id;
    var options = [];
    (state.discord.voice_channels || []).forEach(function (ch) {
      ch.members.forEach(function (m) {
        var name = m.display_name || m.name || m.id;
        options.push('<option value="' + esc(m.id) + '">' + esc(name + " — " + ch.name) + "</option>");
      });
    });
    els.manualDiscordList.innerHTML = options.join("");
    openModal(els.manualModal, els.manualSteamid);
  }

  async function onSubmitManual(e) {
    e.preventDefault();
    setManualError("");
    var sid = els.manualSteamid.value.trim();
    var uid = els.manualDiscord.value.trim();
    if (!sid || !uid) {
      setManualError("Заполни оба поля: SteamID игрока и Discord ID участника.");
      (sid ? els.manualDiscord : els.manualSteamid).focus();
      return;
    }
    var oldLabel = els.manualSubmit.textContent;
    els.manualSubmit.disabled = true;
    els.manualSubmit.textContent = "Связываем…";
    try {
      var result = await linkPair(sid, uid, { noToast: true });
      if (result.ok) {
        closeModal(els.manualModal);
        els.manualForm.reset();
      } else if (!result.cancelled && result.error) {
        setManualError(result.error.message);
      }
    } finally {
      els.manualSubmit.disabled = false;
      els.manualSubmit.textContent = oldLabel;
    }
  }

  // --- card clicks & tab switching -------------------------------------------------------------

  function handleCardActivate(card) {
    var side = null;
    var id = null;
    if (card.dataset.sid) {
      side = "game";
      id = str(card.dataset.sid);
    } else if (card.dataset.uid) {
      side = "voice";
      id = str(card.dataset.uid);
    }
    if (!side || !id) return;

    if (!selection) {
      selection = { side: side, id: id };
      syncSelection();
      return;
    }
    if (selection.side === side) {
      selection = selection.id === id ? null : { side: side, id: id };
      syncSelection();
      return;
    }
    var gameSid = side === "game" ? id : selection.id;
    var voiceUid = side === "voice" ? id : selection.id;
    selection = null;
    syncSelection();
    if (str(state.links[gameSid]) === str(voiceUid)) {
      showToast("Эта пара уже связана", "info");
      return;
    }
    void linkPair(gameSid, voiceUid);
  }

  function switchTab(name) {
    if (TABS.indexOf(name) === -1) name = "link";
    activeTab = name;
    els.tabs.forEach(function (btn) {
      var on = btn.dataset.tab === name;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
      btn.tabIndex = on ? 0 : -1;
    });
    TABS.forEach(function (key) {
      els.panels[key].hidden = key !== name;
    });
    if (window.history && window.history.replaceState) {
      try {
        window.history.replaceState(null, "", window.location.pathname + window.location.search + "#" + name);
      } catch (err) {
        /* ignore */
      }
    }
    if (name === "link") scheduleWires();
  }

  // --- settings --------------------------------------------------------------------------------

  function setSettingsStatus(text, saved) {
    els.settingsStatus.textContent = text || "";
    els.settingsStatus.classList.toggle("is-saved", !!saved);
  }

  async function onSubmitSettings(e) {
    e.preventDefault();
    if (!hasState) return;
    var value = els.announceChannel.value || null;
    var oldLabel = els.settingsSave.textContent;
    els.settingsSave.disabled = true;
    els.settingsSave.textContent = "Сохраняем…";
    setSettingsStatus("Сохраняем…", false);
    try {
      var result = await apiRequest("POST", "/admin/api/settings", { announce_channel_id: value });
      settingsDirty = false;
      settingsSelection = null;
      var effective = result && result.announce_channel_id != null ? str(result.announce_channel_id) : "";
      setSettingsStatus(
        effective ? "Сохранено: уведомления идут в канал " + effective : "Сохранено: уведомления выключены",
        true
      );
      showToast("Канал уведомлений сохранён", "ok");
      await refreshState(true);
    } catch (err) {
      setSettingsStatus("Не сохранено: " + err.message, false);
      showToast(err.message, "err");
    } finally {
      els.settingsSave.disabled = false;
      els.settingsSave.textContent = oldLabel;
    }
  }

  // --- SSE + fallback polling ------------------------------------------------------------------

  function setSseMode(mode) {
    if (connectTimer && mode !== "connecting") {
      window.clearTimeout(connectTimer);
      connectTimer = 0;
    }
    if (sseMode === mode) return;
    sseMode = mode;
    renderPills();
    renderFooter();
  }

  async function refreshState(silent) {
    try {
      var res = await fetch("/admin/api/state", {
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" }
      });
      if (!res.ok) throw new Error("HTTP " + res.status);
      var data = await res.json();
      applyState(data);
      return true;
    } catch (err) {
      if (!silent) {
        showToast("Не удалось получить данные с бота. Проверь, что он запущен, и попробуй ещё раз.", "err");
      }
      return false;
    }
  }

  function startFallback() {
    if (fallbackTimer) return;
    fallbackLastOk = false;
    renderPills();
    var tick = function () {
      void refreshState(true).then(function (ok) {
        fallbackLastOk = !!ok;
        renderPills();
        renderFooter();
      });
    };
    tick();
    fallbackTimer = window.setInterval(tick, 5000);
  }

  function stopFallback() {
    if (fallbackTimer) {
      window.clearInterval(fallbackTimer);
      fallbackTimer = 0;
    }
    fallbackLastOk = true;
    renderPills();
    renderFooter();
  }

  function connectSSE() {
    if (!("EventSource" in window)) {
      setSseMode("fallback");
      startFallback();
      return;
    }
    setSseMode("connecting");
    if (connectTimer) window.clearTimeout(connectTimer);
    connectTimer = window.setTimeout(function () {
      connectTimer = 0;
      if (sseMode === "connecting") {
        setSseMode("fallback");
        startFallback();
      }
    }, 4000);
    try {
      eventSource = new EventSource("/admin/events", { withCredentials: true });
    } catch (err) {
      setSseMode("fallback");
      startFallback();
      return;
    }
    eventSource.onopen = function () {
      setSseMode("online");
      stopFallback();
    };
    eventSource.addEventListener("state", function (event) {
      try {
        applyState(JSON.parse(event.data));
        setSseMode("online");
        stopFallback();
      } catch (err) {
        if (window.console && console.error) console.error("Bad SSE state", err);
      }
    });
    eventSource.onerror = function () {
      if (sseMode === "online" || sseMode === "connecting") {
        setSseMode("fallback");
        startFallback();
      }
    };
  }

  // --- event wiring ----------------------------------------------------------------------------

  function bindEvents() {
    els.refreshBtn.addEventListener("click", function () {
      els.refreshBtn.classList.add("is-spinning");
      void refreshState(false).then(function () {
        window.setTimeout(function () { els.refreshBtn.classList.remove("is-spinning"); }, 300);
      });
    });

    els.search.addEventListener("input", function () {
      searchQuery = els.search.value.trim().toLowerCase();
      if (hasState) renderLists();
    });

    els.voiceFilter.addEventListener("change", function () {
      selectedVoiceChannel = els.voiceFilter.value || "all";
      saveVoiceFilter();
      if (hasState) renderLists();
    });

    els.manualOpen.addEventListener("click", openManualModal);
    els.manualOpen2.addEventListener("click", openManualModal);
    els.manualForm.addEventListener("submit", onSubmitManual);

    els.settingsForm.addEventListener("submit", onSubmitSettings);
    els.announceChannel.addEventListener("change", function () {
      settingsDirty = true;
      settingsSelection = els.announceChannel.value;
      setSettingsStatus("Есть несохранённые изменения", false);
    });
    els.announceChannel.addEventListener("blur", function () {
      if (els.announceChannel._pendingOptions) {
        var pending = els.announceChannel._pendingOptions;
        els.announceChannel._pendingOptions = null;
        els.announceChannel.innerHTML = pending.html;
        announceOptionsSignature = pending.sig;
        renderSettings();
      }
    });

    els.tabs.forEach(function (btn, index) {
      btn.addEventListener("click", function () { switchTab(btn.dataset.tab); });
      btn.addEventListener("keydown", function (e) {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        e.preventDefault();
        var nextIndex = (index + (e.key === "ArrowRight" ? 1 : -1) + els.tabs.length) % els.tabs.length;
        var next = els.tabs[nextIndex];
        switchTab(next.dataset.tab);
        next.focus();
      });
    });

    els.board.addEventListener("pointerdown", onPointerDown);
    els.board.addEventListener("pointermove", onPointerMove);
    els.board.addEventListener("pointerup", onPointerUp);
    els.board.addEventListener("pointercancel", onPointerCancel);
    els.board.addEventListener("scroll", scheduleWires, true);
    els.board.addEventListener("animationend", function (e) {
      if (e.target && e.target.classList && e.target.classList.contains("card")) scheduleWires();
    });
    els.board.addEventListener("click", function (e) {
      var unlinkBtn = e.target.closest ? e.target.closest("[data-unlink]") : null;
      if (unlinkBtn) {
        e.preventDefault();
        e.stopPropagation();
        void requestDelete(unlinkBtn.dataset.unlink);
        return;
      }
      var wire = e.target.closest ? e.target.closest(".wire-group") : null;
      if (wire) {
        void requestDelete(wire.dataset.sid);
        return;
      }
      if (e.target.closest && e.target.closest(".socket")) return;
      var card = e.target.closest ? e.target.closest(".card") : null;
      if (!card || !els.board.contains(card)) return;
      handleCardActivate(card);
    });
    els.board.addEventListener("keydown", function (e) {
      if (e.key !== "Enter" && e.key !== " ") return;
      var card = e.target.closest ? e.target.closest(".card") : null;
      if (!card || e.target !== card) return;
      e.preventDefault();
      handleCardActivate(card);
    });

    els.linksBody.addEventListener("click", function (e) {
      var btn = e.target.closest ? e.target.closest("[data-delete-sid]") : null;
      if (btn) void requestDelete(btn.dataset.deleteSid);
    });

    els.confirmCancel.addEventListener("click", function () { settleConfirm(false); });
    els.confirmOk.addEventListener("click", function () { settleConfirm(true); });
    els.confirmModal.addEventListener("click", function (e) {
      if (e.target === els.confirmModal) settleConfirm(false);
    });
    els.manualModal.addEventListener("click", function (e) {
      if (e.target === els.manualModal) {
        closeModal(els.manualModal);
        return;
      }
      var closer = e.target.closest ? e.target.closest("[data-close='manual']") : null;
      if (closer) closeModal(els.manualModal);
    });

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        var top = topModal();
        if (!top) {
          if (drag) finishDrag(null, true);
          if (selection) {
            selection = null;
            syncSelection();
          }
          return;
        }
        if (top === els.confirmModal) settleConfirm(false);
        else if (top === els.manualModal) closeModal(els.manualModal);
        return;
      }
      if (e.key === "Tab") {
        var topModalEl = topModal();
        if (!topModalEl) return;
        var focusable = Array.prototype.slice
          .call(topModalEl.querySelectorAll('button, input, select, textarea, a[href], [tabindex]:not([tabindex="-1"])'))
          .filter(function (el) { return !el.disabled && el.offsetParent !== null; });
        if (!focusable.length) return;
        var first = focusable[0];
        var last = focusable[focusable.length - 1];
        if (e.shiftKey && (document.activeElement === first || !topModalEl.contains(document.activeElement))) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    });

    document.addEventListener("error", function (e) {
      var target = e.target;
      if (target && target.tagName === "IMG" && target.parentNode && target.parentNode.classList.contains("avatar")) {
        target.remove();
      }
    }, true);

    window.addEventListener("resize", scheduleWires);
    window.addEventListener("blur", function () {
      if (drag) finishDrag(null, true);
    });
    if (window.ResizeObserver) {
      var observer = new ResizeObserver(scheduleWires);
      observer.observe(els.board);
    }
    if (MOBILE_QUERY.addEventListener) {
      MOBILE_QUERY.addEventListener("change", function () {
        if (drag) finishDrag(null, true);
        scheduleWires();
      });
    } else if (MOBILE_QUERY.addListener) {
      MOBILE_QUERY.addListener(function () {
        if (drag) finishDrag(null, true);
        scheduleWires();
      });
    }
    window.addEventListener("hashchange", function () {
      var name = (window.location.hash || "").replace(/^#/, "");
      if (TABS.indexOf(name) !== -1 && name !== activeTab) switchTab(name);
    });
  }

  function init() {
    bindEvents();
    var initial = (window.location.hash || "").replace(/^#/, "");
    switchTab(TABS.indexOf(initial) !== -1 ? initial : "link");
    renderAll();
    connectSSE();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
