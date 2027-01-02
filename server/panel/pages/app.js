"use strict";

/* ---------- what the panel knows by heart ---------- */

const MAPS = [
  ["MP_Irreversible", "Breakaway", "#9fc4d6 #e2ebee #d0672f", "C R O H"],
  ["MP_Discarded", "Discarded", "#c09660 #6f6a55 #b8452e", "C R O H"],
  ["MP_Ridge", "Exposure", "#8fb0c4 #4e5f55 #c9b391", "C R H"],
  ["MP_Boulder", "Flashpoint", "#e0ab5d #a8673c #5f7a4a", "C R"],
  ["MP_Cassava", "Haven", "#e6c195 #b77b4f #3f8f94", "R"],
  ["MP_Hourglass", "Hourglass", "#ecca84 #c48a45 #6d8aa3", "C R H"],
  ["MP_IwoJima", "Iwo Jima", "#8b93a0 #4a463f #b04a3a", ""],
  ["MP_Kaleidoscope", "Kaleidoscope", "#7fa7c9 #5e7f6b #d9d4e6", "C R H"],
  ["MP_LongHaul", "Manifest", "#5fa8a0 #3d6b5c #e0873f", "C R H"],
  ["MP_Orbital", "Orbital", "#8fb2c4 #55804a #e8e4d8", "C R O H"],
  ["MP_Scarred", "Reclaimed", "#8a9a80 #7a4f3a #c7b98c", "R O"],
  ["MP_Salem", "Redacted", "#c9d2d6 #46545c #5fb3c9", "R"],
  ["MP_TheWall", "Renewal", "#e3c690 #5f9a4c #b58b55", "C R H"],
  ["MP_LightsOut", "Spearhead", "#a9c3d1 #3f5a4a #e8eef0", "C R"],
  ["MP_Stadium", "Stadium", "#d2b98b #4f9a52 #8a3347", "R"],
  ["MP_Drained", "Stranded", "#8fa08a #9a7a4d #3f6f78", "C R"],
].map(([id, name, colors, has]) => ({ id, name, colors: colors.split(" "), has: has.split(" ") }));

// the letter a map needs for this mode; none means every map has it
const MODES = [
  ["Breakthrough", "Breakthrough", "", "Attack and defend, up to 64 a side"],
  ["BreakthroughSmall", "Small Breakthrough", "", "Attack and defend, 32 a side"],
  ["Conquest", "Conquest 128", "C", "Hold the flags, up to 64 a side"],
  ["ConquestSmall", "Conquest 64", "", "Hold the flags, 32 a side"],
  ["Rush", "Rush", "R", "Attack and defend, 32 a side"],
  ["Onslaught", "Control", "O", "Nobody knows yet whether bots join"],
  ["HazardZone", "Hazard Zone", "H", "Nobody knows yet whether bots join"],
].map(([id, name, need, what]) => ({ id, name, need, what }));
const SIEGE = ["Breakthrough", "BreakthroughSmall", "Rush"];

const COMMANDS = {
  game: [
    ["info", "map, mode, players and bots"],
    ["players", "lists players and bots"],
    ["level MP_Orbital", "another map, same mode"],
    ["level MP_Boulder Rush", "another map and mode"],
    ["level MP_Boulder Conquest conquestsmall", "map, mode and a rules file"],
    ["restart", "the same map from the start"],
    ["bots", "the current bot setting"],
    ["bots 20", "20 bots per team"],
    ["bots fill", "as many bots as the mode is meant to have"],
    ["bots off", "stops forcing the number of bots"],
    ["tickets 2", "ticket multiplier, normally 1"],
    ["roundtime 200", "round time in percent, normally 100"],
    ["minplayers 1", "how many players a round needs to start"],
    ["kick Nick", "removes a player from the match"],
    ["shutdown", "shuts the server down after the round"],
    ["shutdown now", "shuts the server down at once"],
    ["LicenseeGame.DisablePreRound true", "any engine setting: Class.Field value"],
    ["help", "lists the game server's commands"],
  ],
  backend: [
    ["status", "how many players, matches, servers and bans"],
    ["servers", "game servers and their ports"],
    ["players", "who is connected, and in which match"],
    ["games", "matches in progress"],
    ["roster", "the list the game server itself keeps"],
    ["serverinfo", "what the game server says about itself"],
    ["nextlevel", "next map in the rotation"],
    ["nextround", "the round from the start"],
    ["say Map change in a minute", "a message to everyone"],
    ["kick Nick reason", "removes a player"],
    ["ban Nick reason", "ban on this server"],
    ["gban Nick reason", "ban on every server"],
    ["unban Nick", "lifts a ban"],
    ["banlist", "lists the bans"],
    ["team Nick 1", "move a player to a team, now and in later matches"],
    ["versus 1", "this server: players against a full team of bots"],
    ["versus off", "this server: normal matches"],
    ["versus default", "this server: back to the global default"],
    ["versus global 1", "the default of every server"],
    ["presets hardcore storm", "this server: ready made rules, or off, or default"],
    ["presets global hardcore", "the default of every server"],
    ["nextmatch MP_Orbital Rush", "this server's next map, or off"],
    ["help", "lists the backend's commands"],
  ],
};

const ARENAS = {
  breakthroughpvevp: "Breakthrough from the menu", breakthrough: "Breakthrough Solo/Co-op",
  breakthroughsmall: "Small Breakthrough", conquest: "Conquest 128",
  conquestsmall: "Conquest 64", rush: "Rush",
  conquestpveeasy: "Conquest Co-op, easy bots", conquestpvemedium: "Conquest Co-op, medium bots",
  conquestpvehard: "Conquest Co-op, hard bots", prod_portal_2042_tdm_aow: "Team Deathmatch",
  prod_portal_bc2_dejavu: "Bad Company 2 from Portal", lobby_probe: "Test file",
};
const WHY = { manual: "made by hand", unlock: "before unlocking", rank: "before a level change",
  reset: "before a reset", kits: "before clearing loadouts", restore: "before a restore",
  repair: "before a repair" };

/* ---------- small tools ---------- */

const $ = id => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";

/** An element. Text always goes in as text, so a player's name can
    never become part of the page. */
function h(tag, props = {}, ...inside) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) el.addEventListener(name.slice(2), value);
    else if (name === "class") el.className = value;
    else if (name === "vars") for (const [key, v] of Object.entries(value)) el.style.setProperty(key, v);
    else if (name.startsWith("aria")) el.setAttribute("aria-" + name.slice(4).toLowerCase(), value);
    else if (name in el && name !== "list" && name !== "role") el[name] = value;
    else el.setAttribute(name, value);
  }
  el.append(...inside.flat(3).filter(x => x !== null && x !== undefined && x !== false));
  return el;
}
function icon(name, cls) {
  const svg = document.createElementNS(SVG, "svg"), use = document.createElementNS(SVG, "use");
  svg.setAttribute("aria-hidden", "true");
  if (cls) svg.setAttribute("class", cls);
  use.setAttribute("href", "#" + name);
  svg.append(use);
  return svg;
}
/** A number with its word. */
const many = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const bots = n => many(n, "bot");
const tickets = n => many(n, "ticket");
const players = n => many(n, "player");
const times = v => `×${v}`;
const num = n => Number(n).toLocaleString(undefined, { maximumFractionDigits: 2 });
/** 75 as 1:15, 3675 as 1:01:15, for a clock that runs. */
const clock = s => [s >= 3600 && Math.floor(s / 3600), Math.floor(s / 60) % 60, Math.floor(s) % 60]
  .filter(x => x !== false).map((x, i) => i ? String(x).padStart(2, "0") : x).join(":");
/** The same as words, for a length of time that is over. */
const length = s => s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.round(s / 60)} min`
  : `${Math.floor(s / 3600)} h ${Math.round(s % 3600 / 60) % 60} min`;
const title = (level, mode) => `${mapOf(level)?.name || level}, ${modeOf(mode)?.name || mode}`;
const mapOf = id => MAPS.find(m => m.id === id);
/** A map out of a mod looks like the stock map it was made from, and
    has that one's modes unless it names its own. */
function addMaps(found) {
  for (const own of found) {
    const stock = MAPS.find(m => m.id.toLowerCase() === own.like);
    if (stock && !mapOf(own.id)) MAPS.push({ id: own.id, name: own.name, colors: stock.colors, has: stock.has, modes: own.modes, own: true });
  }
}
const modeOf = id => MODES.find(m => m.id === id);
const colors = map => map ? { "--m1": map.colors[0], "--m2": map.colors[1], "--m3": map.colors[2] } : {};
const keep = {
  get(key) { try { return localStorage.getItem(key) || ""; } catch { return ""; } },
  set(key, value) { try { localStorage.setItem(key, value); } catch { /* private window */ } },
};

function toast(text, bad = false) {
  const el = h("div", { class: bad ? "toast bad" : "toast", onclick: () => el.remove() }, text);
  $("toasts").append(el);
  while ($("toasts").children.length > 2) $("toasts").firstChild.remove();
  setTimeout(() => el.remove(), bad ? 9000 : 5000);
}

/** Ask before something that cannot be taken back with one click. */
function ask(title, text, choices) {
  return new Promise(done => {
    const box = $("ask");
    $("ask-title").textContent = title;
    $("ask-text").textContent = text;
    $("ask-acts").replaceChildren(
      ...choices.map(([value, label, cls]) => h("button", { value, class: cls || "" }, label)),
      h("button", { value: "" }, "Cancel"));
    box.returnValue = "";
    box.onclose = () => done(box.returnValue);
    box.showModal();
  });
}

/* ---------- talking to the server ---------- */

let word = keep.get("panel-word"), signingIn = null;

async function call(path, body) {
  let answer;
  try {
    answer = await fetch("/api/" + path, {
      method: body ? "POST" : "GET",
      headers: { "X-Panel": "1", "X-Panel-Password": encodeURIComponent(word),
        ...(body && { "Content-Type": "application/json" }) },
      body: body && JSON.stringify(body), cache: "no-store",
    });
  } catch {
    throw new Error("The panel does not answer. Check that the backend is running.");
  }
  if (answer.status === 401) {
    await signIn((await answer.json()).error);
    return call(path, body);
  }
  const found = await answer.json().catch(() => ({ error: "The panel sent an answer this page cannot read." }));
  if (!answer.ok) throw new Error(found.error);
  return found;
}
function signIn(why) {
  signingIn ??= new Promise(done => {
    if (word) $("login-why").textContent = why;
    const box = $("login");
    box.oncancel = event => event.preventDefault();
    $("login-form").onsubmit = event => {
      event.preventDefault();
      word = $("login-word").value;
      keep.set("panel-word", word);
      box.close();
      signingIn = null;
      done();
    };
    box.showModal();
  });
  return signingIn;
}

/** Run one action behind a button, and say how it went. */
async function act(button, work) {
  if (button?.classList.contains("busy")) return;
  button?.classList.add("busy");
  try {
    const said = await work();
    if (said) toast(said);
    return true;
  } catch (error) {
    toast(error.message, true);
    return false;
  } finally {
    button?.classList.remove("busy");
    refresh();
  }
}
/** The server this page is about. Everything that is done names it, so
    nothing lands on another one. */
let chosen = keep.get("panel-server");
const server = () => now ? now.server : chosen;
$("server").onchange = e => {
  chosen = e.target.value;
  keep.set("panel-server", chosen);
  // no button works until the page is about that one
  $("match").inert = $("work").inert = true;
  refresh();
};
const run = (target, line) => call("run", { target, line, server: server() }).then(found => found.said);

/* ---------- the match at the top ---------- */

let now = null, catalog = null;
const PHASES = {
  off: ["The game server is off", "It starts together with the game, unless you run it on its own."],
  starting: ["The server is starting", "When it is ready, join a match from the game's menu."],
  waiting: ["Waiting for players", "Join a match from the game's menu. You can set the map, sides and rules right now."],
  silent: ["The server does not answer", "There is a match, but the game stays silent. If this does not pass, restart the game."],
};
const DOING = { loading: "loading", pregame: "about to start", playing: "match in progress", ended: "round over" };

/** What a team is called in this mode, if somebody said which is which. */
function team(n, mode = now?.mode) {
  const set = now?.settings || {};
  const plain = `Team ${n}`;
  if (SIEGE.includes(mode) && set.attack) return { main: set.attack === n ? "Attack" : "Defence", sub: plain };
  if (!SIEGE.includes(mode) && mode && set.us) return { main: set.us === n ? "USA" : "Russia", sub: plain };
  return { main: plain, sub: "" };
}
const teamText = (n, mode) => { const it = team(n, mode); return it.sub ? `${it.main}, ${it.sub.toLowerCase()}` : it.main; };
/** The same inside a sentence, where only a country keeps its capital. */
const teamMid = (n, mode = now?.mode) => { const text = teamText(n, mode); return SIEGE.includes(mode) || !team(n, mode).sub ? text[0].toLowerCase() + text.slice(1) : text; };

/** What the match has come to, in a few large numbers. */
let clocks = { at: 0, offset: 0, end: 0 };
function facts() {
  const live = now.match, box = $("facts"), people = now.roster.filter(x => !x.bot).length;
  box.hidden = !DOING[now.phase] || !live;
  if (box.hidden) return;
  // the two clocks need not agree, so only the distance counts
  const left = now.phase === "playing" && now.score?.left;
  clocks = { at: live.over ? 0 : live.at, offset: now.clock - Date.now() / 1000, end: left ? Date.now() / 1000 + left : 0 };
  const fact = (name, value, id) => h("div", {}, h("dt", {}, name), h("dd", { id }, value));
  box.replaceChildren(
    ...[fact("Match time", clock(live.seconds), "match-clock"), left && fact("Time left", clock(left), "match-left")].filter(Boolean),
    fact("Players", num(people)), fact("Bots", num(now.roster.length - people)),
    fact("XP earned", num(live.players.reduce((sum, x) => sum + x.xp, 0))));
}
setInterval(() => {
  const el = $("match-clock");
  if (el && clocks.at) el.textContent = clock(Math.max(0, Date.now() / 1000 + clocks.offset - clocks.at));
  if ($("match-left") && clocks.end) $("match-left").textContent = clock(Math.max(0, clocks.end - Date.now() / 1000));
}, 1000);

/** The tickets a team has left. In Breakthrough and Rush only the
    attackers have any. */
function pool(n) {
  const [left, full] = now.score?.teams[n - 1] || [];
  if (!full) return null;
  return h("div", { class: "pool" }, h("p", {}, h("b", {}, num(left)), tickets(left).replace(/^\d+/, "")),
    h("div", { class: "pool-bar", role: "img", ariaLabel: `${num(left)} of ${num(full)} tickets left` }, h("i", { vars: { "--part": Math.min(1, left / full) } })));
}

const seen = { 1: 0, 2: 0 };
function side(n) {
  const here = now.roster.filter(x => x.team === n), people = here.filter(x => !x.bot);
  const ai = here.length - people.length, label = team(n), box = $("side-" + n);
  box.replaceChildren(...[
    h("h2", {}, label.main),
    h("p", { class: "count" }, [label.sub, people.length && players(people.length), bots(ai)].filter(Boolean).join(", ")),
    pool(n),
    ai > 0 && h("div", { class: "field", role: "img", ariaLabel: bots(ai) },
      Array.from({ length: ai }, (_, i) => icon("unit", i >= seen[n] ? "unit new" : "unit"))),
    h("div", { class: "names" }, people.map(x => h("button", {
      type: "button", title: "Change side", onclick: () => x.id ? move(x.id) : open("people"),
    }, icon("unit"), h("span", {}, x.name), earned(x.id) > 0 && h("small", {}, `${num(earned(x.id))} XP`))))].filter(Boolean));
  seen[n] = ai;
}

const earned = id => now.match?.players.find(x => x.id === id)?.xp || 0;

function speed() {
  const { now: rate, past } = now.speed, box = $("speed");
  box.hidden = rate === null;
  if (rate === null) return;
  const slow = rate < 40, high = Math.max(48, ...past);
  const y = v => 31 - v / high * 30;
  const line = document.createElementNS(SVG, "polyline"), full = document.createElementNS(SVG, "line");
  line.setAttribute("points", past.map((v, i) => `${past.length > 1 ? i / (past.length - 1) * 120 : 0},${y(v)}`).join(" "));
  for (const [k, v] of Object.entries({ x1: 0, x2: 120, y1: y(45), y2: y(45) })) full.setAttribute(k, v);
  $("speed-line").replaceChildren(full, line);
  box.classList.toggle("slow", slow);
  $("speed-text").replaceChildren(`Tickrate ${Math.round(rate)} of 45`, h("br"),
    slow ? "The server is falling behind, use fewer bots" : "The server keeps up");
}

let drawn = "";
function match() {
  const active = DOING[now.phase], map = mapOf(now.level), mode = modeOf(now.mode);
  const [heading, text] = PHASES[now.phase] || [map?.name || now.level || "Match", ""];
  $("place").textContent = heading;
  $("phase").textContent = active ? `${mode?.name || now.mode || "Unknown mode"}, ${active}` : text;
  $("phase").classList.toggle("on-air", now.phase === "playing");
  for (const [key, value] of Object.entries(colors(active ? map : null))) $("sky").style.setProperty(key, value);
  if (!active || !map) $("sky").removeAttribute("style");
  document.title = active ? `${map?.name || now.level}, ${players(now.roster.filter(x => !x.bot).length)}` : "BF2042 server panel";

  const shape = JSON.stringify([now.phase, now.roster.map(x => [x.name, x.team, x.bot, earned(x.id)]), now.level, now.mode, now.settings, now.server, now.servers, now.score?.teams]);
  $("front").hidden = !active || !now.roster.length;
  if (shape !== drawn) {
    drawn = shape;
    if (!$("front").hidden) { side(1); side(2); } else seen[1] = seen[2] = 0;
    const button = (label, work, cls) => h("button", { type: "button", class: cls, onclick: e => work(e.currentTarget) }, label);
    $("match-acts").replaceChildren(...active ? [
      button("Next map", nextMap), button("Restart map", again), button("Shut down", shut, "bad")] : []);
    $("server").replaceChildren(...now.servers.map(x => {
      // the one that is shown says itself what it plays
      const { level, mode } = x.name === now.server ? now : x;
      return h("option", { value: x.name }, DOING[x.phase] && level ? `${x.name}: ${title(level, mode)}` : x.name);
    }));
    $("server").value = now.server;
  }
  facts();
  $("scoreless").hidden = !now.scoreless || now.phase !== "playing";
  $("nofolder").hidden = now.folder;
  speed();
}
const nextMap = b => act(b, async () => plain(await run("backend", "nextlevel"), "Loading the next map."));
async function again(b) {
  if (await ask("Start this map again?", "The current round will be lost.", [["yes", "Start again", "go"]]))
    act(b, async () => plain(await run("game", "restart"), "The map is starting again."));
}
async function shut(b) {
  const how = await ask("Shut down the game server?", "Everyone will be dropped from the match. The server comes back when you restart the game.",
    [["shutdown", "After this round", "go"], ["shutdown now", "Right now", "bad"]]);
  if (how) act(b, async () => { await run("game", how); return how === "shutdown" ? "The server will shut down after the round." : "The server is shutting down."; });
}
/** The server's own words when it refused, ours when it went well. */
function plain(said, well) {
  if (/posted|parked in the pool, loading/.test(said)) return well;
  if (/already loading/.test(said)) throw new Error("A map is already loading. Wait until it is done.");
  if (/no dedicated servers|no server is running/.test(said)) throw new Error("There is no match right now to do this in.");
  if (/no level named/.test(said)) throw new Error("The running server cannot load this map. Pick it for the next match instead.");
  if (/nothing changed/.test(said)) throw new Error("Nothing was changed. The server said:\n" + said.trim());
  throw new Error(said.trim() || "The server did not answer.");
}
$("apply").onclick = e => act(e.currentTarget, () => load(now.level, now.mode));
async function load(level, mode) {
  const found = await call("level", { level, mode, server: server() });
  if (!found.ok) return plain(found.said, "");
  return `Loading ${title(level, mode)}.`;
}

/* ---------- moving a player ---------- */

async function move(id) {
  const who = now.people.find(x => x.id === id);
  if (!who) return toast("That player has already left.", true);
  const mode = now.mode, other = who.team ? [3 - who.team] : [1, 2];
  const picked = await ask(`Where should ${who.name} play?`, who.team
    ? "The player changes sides right away and stays in the match. It is best done on the deploy screen: a player who is on the field stays where they stand. They keep this side in later matches too."
    : "The player goes to this side on joining a match, and keeps it in later ones.", [
    ...other.map(n => [`${n}`, who.team ? `Move to: ${teamText(n, mode)}` : teamText(n, mode), "go"]),
    ...who.side ? [["0", "Any side with room"]] : []]);
  if (picked) await put(who, picked);
}
const put = (who, n) => act(null, async () => {
  const { said, moved } = await call("team", { id: who.id, side: n, server: server() });
  if (/^(usage|no player)/.test(said)) throw new Error(said);
  if (n === "0") return `${who.name} goes wherever there is room.`;
  const played = `${who.name} plays on ${teamMid(+n)}`;
  return moved ? `${played} now.` : `${played} from the moment they are in the match.`;
});

/* ---------- sections ---------- */

function pick(name, legend, options, value, onpick) {
  return h("fieldset", { class: "pick" }, legend && h("legend", {}, legend), h("div", {},
    options.map(([id, label, off]) => h("label", {}, h("input", {
      type: "radio", name, value: id, checked: String(id) === String(value), disabled: !!off,
      onchange: () => onpick?.(id) }), h("span", {}, label)))));
}
const picked = (root, name) => root.querySelector(`input[name="${name}"]:checked`)?.value;
const block = (title, ...inside) => h("section", { class: "block" }, h("h2", {}, title), ...inside);

const PARTS = {
  maps: { scope: "server", title: "Map", icon: "i-map", make: partMaps },
  bots: { scope: "server", title: "Bots", icon: "i-bots", make: partBots },
  people: { scope: "server", title: "Players", icon: "i-people", make: partPeople },
  rules: { scope: "server", title: "Rules", icon: "i-rules", make: partRules },
  console: { scope: "server", title: "Console", icon: "i-console", make: partConsole },
  defaults: { scope: "global", title: "Defaults", icon: "i-rules", make: partDefaults },
  files: { scope: "global", title: "Rules files", icon: "i-file", make: partFiles },
  profiles: { scope: "global", title: "Profiles", icon: "i-people", make: partProfiles },
  bans: { scope: "global", title: "Bans", icon: "i-ban", make: partBans },
  history: { scope: "global", title: "Matches", icon: "i-history", make: partHistory },
};
const scopeOf = name => PARTS[name].scope;
let part = "", live = null, madeFor = "";
/** What a page was made for. A page about one server is made anew when
    another one is picked, or this one comes up or goes away. */
const about = () => scopeOf(part) === "global" ? "global" : JSON.stringify([now.server, absent()]);
/** No server to pick a map or a side on. One that runs without the
    backend can still be told things. */
const absent = () => !now.server && !DOING[now.phase];
function make() {
  madeFor = about();
  live = null;
  const made = PARTS[part].make();
  live = made.live;
  $("work").replaceChildren(made.root);
  live?.();
}
function open(name) {
  if (!PARTS[name]) name = "maps";
  if (name !== part) {
    if (!part || scopeOf(name) !== scopeOf(part)) enter(scopeOf(name));
    part = name;
    keep.set("panel-part", name);
    keep.set("panel-part-" + scopeOf(name), name);
    for (const button of $("nav").children) button.setAttribute("aria-current", button.dataset.part === name);
    make();
  }
  if (matchMedia("(max-width: 61.99rem)").matches && $("work").getBoundingClientRect().top > innerHeight * .55)
    $("work").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

/** One of the two sections, with its own pages. */
function enter(scope) {
  for (const button of $("scopes").children) button.setAttribute("aria-current", button.dataset.scope === scope);
  document.body.classList.toggle("global", scope === "global");
  $("global").hidden = scope !== "global";
  $("match").hidden = scope === "global";
  $("nav").replaceChildren(...Object.entries(PARTS).filter(([, x]) => x.scope === scope).map(([name, { title, icon: mark }]) => {
    const button = h("button", { type: "button", onclick: () => open(name) }, icon(mark), h("span", {}, title));
    button.dataset.part = name;
    return button;
  }));
  notices();
}
/** What is only about the one server stays out of the way under Global. */
function notices() {
  const one = !document.body.classList.contains("global");
  $("pick-server").hidden = !one || now.servers.length < 2;
  $("pending").hidden = !one || !now.pending;
}
for (const button of $("scopes").children) button.onclick = () => {
  const scope = button.dataset.scope;
  if (now && scope !== scopeOf(part)) { open(keep.get("panel-part-" + scope) || (scope === "global" ? "defaults" : "maps")); scrollTo(0, 0); }
};
/** In place of a page that needs a server, while there is none. */
const nobodyHome = name => ({ root: h("div", { class: "part" }, block(name,
  h("p", {}, "No game server is connected. It starts together with the game, unless you run it on its own."),
  h("p", { class: "soft" }, "What every server starts with can be set now."),
  h("div", { class: "row" }, h("button", { type: "button", class: "go", onclick: () => open("defaults") }, "Open the defaults")))) });

function partMaps() {
  if (absent()) return nobodyHome("Change map");
  let mode = modeOf(now.mode) ? now.mode : "Breakthrough", level = "";
  const grid = h("div", { class: "maps", role: "radiogroup", ariaLabel: "Map" }), what = h("p", { class: "soft" });
  const go = h("button", { type: "button", class: "go", onclick: async e => {
    const button = e.currentTarget, people = now.roster.filter(x => !x.bot).length;
    if (people > 1 && !await ask("Change the map?", `There are ${players(people)} in the match. The current round will be lost.`, [["yes", "Change map", "go"]])) return;
    if (await act(button, () => load(level, mode))) { level = ""; draw(); }
  } });
  const later = h("button", { type: "button", onclick: async e => {
    if (await act(e.currentTarget, async () => {
      await call("next", { level, mode, server: server() });
      return `Next match: ${title(level, mode)}. Now search for a match in the game's menu, best in the same mode.`;
    })) { level = ""; draw(); }
  } });
  const queued = h("p"), cancel = h("button", { type: "button", onclick: e => act(e.currentTarget, async () => {
    await call("next", { server: server() });
    return "The game's menu picks the next map again.";
  }) }, "Undo");
  const next = h("div", { class: "row note" }, queued, cancel);
  const bar = h("div", { class: "bar row" }, go, later);
  function draw() {
    const need = modeOf(mode).need;
    what.textContent = modeOf(mode).what + ".";
    const off = map => map.modes?.length ? !map.modes.includes(mode) : need && !map.has.includes(need);
    if (level && off(mapOf(level))) level = "";
    grid.replaceChildren(...MAPS.map(map => h("label", { class: "map", vars: colors(map) },
      h("input", { type: "radio", name: "map", value: map.id, checked: map.id === level, disabled: !!off(map), onchange: () => { level = map.id; label(); } }),
      h("i"), h("b", {}, map.name), h("small", {}, off(map) ? "not in this mode" : map.id === now.level && DOING[now.phase] ? "playing now" : map.own ? "from a mod" : map.id.slice(3)))));
    label();
  }
  function label() {
    const ready = !!DOING[now.phase];
    bar.hidden = !level;
    go.hidden = !ready;
    if (!level) return;
    const what = title(level, mode);
    go.textContent = `Load now: ${what}`;
    later.textContent = ready ? "Only for the next match" : `Next match: ${what}`;
    later.className = ready ? "" : "go";
  }
  draw();
  let was = now.level + now.phase;
  return {
    live: () => {
      next.hidden = !now.next.length;
      if (now.next.length) queued.textContent = `Next match: ${title(...now.next)}`;
      if (was !== now.level + now.phase) { was = now.level + now.phase; draw(); } },
    root: h("div", { class: "part" }, h("div", { class: "block" },
      h("h2", {}, "Change map"), next,
      pick("mode", "Mode", MODES.map(m => [m.id, m.name]), mode, id => { mode = id; draw(); }), what, grid,
      h("p", { class: "soft" }, "Portal's maps do not load, so they are not listed."),
      bar)),
  };
}

function dial(label, { min, max, step = 1, value, show = v => v }) {
  const out = h("output", {}, show(value));
  const input = h("input", { type: "range", min, max, step, ariaLabel: label, oninput: () => { out.textContent = show(+input.value); input.dataset.touched = "1"; } });
  input.value = value;
  return { root: h("div", { class: "dial" }, h("div", { class: "head" }, h("span", {}, label), out), input),
    get value() { return +input.value; },
    follow(v) { if (!input.dataset.touched && document.activeElement !== input) { input.value = v; out.textContent = show(v); } },
    done() { delete input.dataset.touched; } };
}

function partBots() {
  const against = now.server ? versusBlock(false) : null;
  // what is forced, or what is there, and a full team until there are any
  const full = () => now.bots?.fill || (/^(breakthrough|conquest)$/i.test(now.mode) ? 62 : 30);
  const held = () => now.bots?.held >= 0 ? now.bots.held : Math.max(...[1, 2].map(n => now.roster.filter(x => x.bot && x.team === n).length)) || full();
  const count = dial("Bots on each team", { min: 0, max: 64, value: held() });
  const tickets = dial("Tickets", { min: .5, max: 10, step: .5, value: now.tickets || 1, show: v => times(v) });
  const time = dial("Round time", { min: 10, max: 1000, step: 10, value: now.roundtime || 100, show: v => `${v}%` });
  const note = h("p", { class: "soft" });
  const button = (label, work, cls) => h("button", { type: "button", class: cls, onclick: e => act(e.currentTarget, work) }, label);
  const tell = async (line, ok) => { const said = await run("game", line); if (/^(no |want|usage|unknown)/m.test(said)) throw new Error(/^no /m.test(said) ? "This only works while a map is loaded." : said.trim()); return ok; };
  async function setBots() {
    if (count.value > Math.max(full(), held()) &&
      !await ask("More than a full team?", `This match has room for ${full()} bots on each team, next to the players. With more the game may crash.`, [["yes", "Set it anyway", "bad"]])) return "";
    const line = `bots ${count.value}`;
    count.done();
    return tell(line, `Set: ${bots(count.value)} on each team.`);
  }

  const root = h("div", { class: "part two-up" },
    block("This match", note, count.root,
      h("div", { class: "row" }, button("Set bots", setBots, "go"),
        button("Full teams", () => { count.done(); return tell("bots fill", "Bots now fill both teams."); }),
        button("Stop forcing", () => { count.done(); return tell("bots off", "The match rules decide the number of bots again."); })),
      tickets.root, h("div", { class: "row" }, button("Set tickets", () => { const v = tickets.value; tickets.done(); return tell(`tickets ${v}`, `Tickets: ${times(v)}.`); })),
      time.root, h("div", { class: "row" }, button("Set time", () => { const v = time.value; time.done(); return tell(`roundtime ${v}`, `Round time: ${v}%.`); }))),
    against?.root);
  return { root, live() {
    against?.live();
    if (now.bots) { count.follow(held()); tickets.follow(now.tickets || 1); time.follow(now.roundtime || 100); }
    note.textContent = now.bots ? `A full team here is ${now.bots.fill} bots, the other seats are for players.` + (now.bots.held >= 0 ? ` Forced right now: ${now.bots.held}.` : " Nothing is forced right now.") : "These settings work while a map is loaded.";
  } };
}

/* rules with a default, and a server's own in its place */

const presetNames = names => names.map(name => catalog.presets.find(x => x.name === name)?.title || name).join(", ");
/** Where a setting comes from, with the way back to the default. What
    is shown is what the next match on this server starts with. */
function origin(name) {
  const text = h("p"), back = h("button", { type: "button", onclick: e => act(e.currentTarget, async () => {
    await call(name, { default: true, server: server() });
    return "This server follows the global default again.";
  }) }, "Use the global default");
  const root = h("div", { class: "origin row" }, text, back);
  return { root, live() {
    const own = now.own[name];
    text.textContent = own ? "This server has its own setting." : "This server follows the global default.";
    root.classList.toggle("own", own);
    back.hidden = !own;
  } };
}
/** The servers a default does not count on. */
function exceptions(name) {
  const text = h("p", { class: "soft" });
  return { root: text, live() {
    const own = now.servers.filter(x => x.own.includes(name)).map(x => x.name);
    text.hidden = !own.length;
    text.textContent = `Not on ${own.join(", ")}, with a setting of ${own.length > 1 ? "their" : "its"} own.`;
  } };
}
const scoped = all => all ? { global: true } : { server: server() };

/** Players against bots: for one server, or as the default of all. */
function versusBlock(all) {
  const set = () => all ? now.defaults.versus : now.versus;
  const v = set() || { side: now.settings.attack || 1, bots: 0, humans: 2, fixed: false };
  const button = (label, work, cls) => h("button", { type: "button", class: cls, onclick: e => act(e.currentTarget, work) }, label);
  // the far end stands for a full team, whatever the next match's mode has
  const against = n => n ? bots(n) : "a full team of bots", chosen = () => enemy.value === 64 ? 0 : enemy.value;
  const sideBox = h("div"), enemy = dial("Bots on the other side", { min: 1, max: 64, value: v.bots || 64, show: n => n === 64 ? "full team" : n });
  const people = h("input", { type: "number", min: 1, max: 64, value: v.humans, inputMode: "numeric" });
  const pve = h("input", { type: "checkbox", checked: v.fixed });
  const state = h("p"), from = all ? exceptions("versus") : origin("versus");
  const stop = button("Turn off", async () => { await call("versus", { on: false, ...scoped(all) }); return all ? "Off by default, from the next match." : "The next match here will be a normal one."; });
  const names = () => [1, 2].map(n => [n, teamText(n, "Breakthrough")]);
  let drawnNames = "";
  const root = block("Players against bots",
    h("p", { class: "soft" }, "All players go on one side and the bots on the other. Counts from the next match."), from.root, state, sideBox, enemy.root,
    h("label", { class: "row" }, "Most players allowed", people),
    h("label", { class: "preset" }, pve, h("b", {}, "Portal bots"), h("span", {}, "Turn on if the usual bots do not join, or end up on your side.")),
    h("div", { class: "row" }, button(all ? "Play against bots by default" : "Play against bots here", async () => {
      const n = +picked(root, `vside-${all}`);
      await call("versus", { on: true, side: n, bots: chosen(), players: people.value, pve: pve.checked, ...scoped(all) });
      return `From the next match ${all ? "players" : "you"} are ${teamMid(n, "Breakthrough")}, against ${against(chosen())}.`;
    }, "go"), stop));
  return { root, live() {
    const on = set(), fresh = JSON.stringify(names());
    from.live();
    state.textContent = on ? `On: up to ${players(on.humans)} (${teamMid(on.side, "Breakthrough")}) against ${against(on.bots)}.` : "Off right now.";
    stop.hidden = !on;
    if (fresh !== drawnNames) {
      drawnNames = fresh;
      sideBox.replaceChildren(pick(`vside-${all}`, "Players' side", names(), picked(root, `vside-${all}`) || v.side));
    }
  } };
}

/** The ready made rules: for one server, or as the default of all. */
function presetBlock(all) {
  const grid = h("div", { class: "presets" }), from = all ? exceptions("presets") : origin("presets"), running = h("p", { class: "soft" });
  const set = () => (all ? now.defaults : now).presets, versus = () => (all ? now.defaults : now).versus;
  let shape = "";
  const toggle = (name, on) => {
    const preset = catalog.presets.find(x => x.name === name);
    const names = set().filter(x => x !== name && !(on && preset.group && catalog.presets.find(y => y.name === x)?.group === preset.group));
    if (on) names.push(name);
    (all ? now.defaults : now).presets = names;
    draw();
    act(null, async () => { await call("presets", { names, ...scoped(all) }); return on ? `${preset.title}: on.` : `${preset.title}: off.`; });
  };
  function draw() {
    grid.replaceChildren(...catalog.presets.map(x => {
      const missing = x.needs === "versus" && !versus();
      return h("label", { class: "preset" }, h("input", { type: "checkbox", checked: set().includes(x.name), onchange: e => toggle(x.name, e.target.checked) }),
        h("b", {}, x.title), h("span", {}, missing && set().includes(x.name) ? "Does nothing until you turn on players against bots." : x.what));
    }));
  }
  return { root: block("Rule sets", h("p", { class: "soft" }, "They count from the next match, until the backend restarts. Not every rule has to work in every mode."), from.root, running, grid),
    live() {
      from.live();
      const was = now.inUse;
      running.hidden = all || !was || !DOING[now.phase];
      if (was) running.textContent = `The match that is on started with: ${[was.versus && "players against bots", presetNames(was.presets)].filter(Boolean).join(", ") || "no rule sets"}.`;
      const fresh = JSON.stringify([set(), versus()]);
      if (fresh !== shape) { shape = fresh; draw(); }
    } };
}

function partRules() {
  if (!now.server) return nobodyHome("Rule sets");
  const presets = presetBlock(false);
  return { root: h("div", { class: "part" }, presets.root), live: presets.live };
}

function partDefaults() {
  const presets = presetBlock(true), against = versusBlock(true);
  const choose = (key, title) => pick("set-" + key, title, [[0, "Not sure"], [1, "Team 1"], [2, "Team 2"]], now.settings[key],
    value => act(null, async () => { await call("settings", { [key]: value }); return "Saved."; }));
  return { root: h("div", { class: "part" }, presets.root, h("div", { class: "part two-up" }, against.root,
    block("Which team is which", h("p", { class: "soft" }, "Check once in a match and set it here. From then on the panel says “Attack” and “Defence”, or “USA” and “Russia”, instead of numbers."),
      choose("attack", "In Breakthrough and Rush, attacking"), choose("us", "In Conquest, the USA is")))),
    live() { presets.live(); against.live(); } };
}

/* people */

const when = at => at ? new Date(at * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "";
const mapName = level => mapOf(level)?.name || level.replace(/^MP_/, "");

/* numbers */

const MAIN = { kills: "Kills", deaths: "Deaths", assists: "Assists", headshots: "Headshots", damage: "Damage",
  revives: "Revives", captures: "Objectives captured", vehicles: "Vehicles destroyed", people: "People killed", mvp: "MVP" };
const share = (part, whole) => whole > 0 ? `${Math.round((part || 0) / whole * 100)}%` : null;
const ratio = main => main.kills || main.deaths ? num((main.kills || 0) / Math.max(main.deaths || 0, 1)) : null;
/** Large numbers side by side; the ones nobody has are left out. */
const tiles = list => h("dl", { class: "tiles" }, list.filter(([, value]) => value !== null && value !== undefined && value !== "")
  .map(([name, value, note]) => h("div", {}, h("dt", {}, name), h("dd", {}, value), note && h("dd", { class: "soft" }, note))));
const mainTiles = main => [["K/D", ratio(main)], ...["kills", "deaths", "assists"].filter(key => key in main).map(key => [MAIN[key], num(main[key])]),
  ["Accuracy", share(main.hit, main.fired)], ["Headshots", share(main.headshots, main.kills), main.headshots && `${num(main.headshots)} kills`],
  ...["damage", "revives", "captures", "vehicles", "people", "mvp"].filter(key => main[key]).map(key => [MAIN[key], num(main[key])])];
/** The game counts by weapon, map and mode in names like
    kw_wp_pri_ar_m5a3. These are the ends of such a branch, without
    the sums on the way there. */
const KINDS = /^(?:(?:wp|pri|sa|ar|pdw|lmg|dmr|sr|br|sg|gad|open|equip|throw|char|vh|air|sur|land|sea|amph|heli|plane|lvl|kin|gm)_)+/;
function branch(stats, start) {
  const names = Object.keys(stats).filter(x => x.startsWith(start) && stats[x] > 0);
  return names.filter(x => !x.endsWith("_all") && !names.some(y => y.startsWith(x + "_")))
    .map(x => ({ key: x.slice(start.indexOf("_") + 1), code: x.slice(start.indexOf("_") + 1).replace(KINDS, ""), value: stats[x] }))
    .sort((a, b) => b.value - a.value);
}
const ARMS = { ak5c: "AK 5C", vhxd3: "VHX-D3", pbx45: "PBX-45", pp29: "PP-29", sfar: "SFAR-M GL", ac42: "AC-42", ak24: "AK-24", pkpbp: "PKP-BP", rpt31: "RPT-31", dxr1: "DXR-1",
  ntw50: "NTW-50", sws10: "SWS-10", mcs880: "MCS-880", bsvm: "BSV-M", f35e: "F-35E", su70: "SU-70", mi240: "Mi-240", ka52: "KA-520", nightbird: "Nightbird",
  melee: "Melee", wp_melee: "Melee", knife: "Throwing knife", stickygl: "Sticky grenade launcher", uh60_2042: "UH-60", emkv90: "EMKV90-TOR" };
const armName = code => (ARMS[code] || code.replace(/_/g, " ").toUpperCase()).replace(/-/g, "\u2011");
const PLACES = { cassava: "Haven", kaleidescope: "Kaleidoscope", drained: "Stranded", lightsout: "Spearhead", iwojima: "Iwo Jima", boulder: "Flashpoint", salem: "Redacted", scarred: "Reclaimed" };
const placeName = code => PLACES[code] || code[0].toUpperCase() + code.slice(1);
const GAMES = { bt: "Breakthrough", btsmall: "Small Breakthrough", cq: "Conquest", cqsmall: "Conquest 64", rush: "Rush" };
/** What somebody fights with: kills as a bar, and how well it went. */
function arsenal(stats) {
  const arms = ["kw_wp", "kw_vh", "kw_gad"].flatMap(x => branch(stats, x)).sort((a, b) => b.value - a.value).slice(0, 10);
  if (!arms.length) return null;
  const most = arms[0].value;
  return h("div", { class: "table" }, h("table", { class: "arsenal" }, h("thead", {}, h("tr", {}, ["Weapon", "Kills", "Accuracy", "Headshots"].map(x => h("th", { scope: "col" }, x)))),
    h("tbody", {}, arms.map(x => h("tr", {}, h("th", { scope: "row" }, armName(x.code)),
      h("td", {}, h("div", { class: "bars" }, h("i", { vars: { "--part": x.value / most } }), h("b", {}, num(x.value)))),
      h("td", {}, share(stats["shw_" + x.key], stats["sfw_" + x.key]) ?? "–"), h("td", {}, x.key.startsWith("wp") ? share(stats["hsw_" + x.key], x.value) : "–"))))));
}
/** One measure as bars, each with its number at the end. */
function bars(rows, show) {
  const most = Math.max(1, ...rows.map(x => x.value));
  return h("ol", { class: "bars" }, rows.map(x => h("li", { title: x.hint || "" },
    h("span", {}, x.name), h("i", { vars: { "--part": x.value / most } }), h("b", {}, show(x.value)))));
}
/** Kills_Total and killsTotal as the words they are made of. */
const words = name => name.replace(/[_.]+/g, " ").replace(/([a-z\d])([A-Z])/g, "$1 $2").trim().toLowerCase().replace(/^./, c => c.toUpperCase());
/** Every number there is, with a box to find one. */
function allNumbers(stats) {
  const names = Object.keys(stats);
  if (!names.length) return null;
  const body = h("div", { class: "numbers" }), find = h("input", { type: "search", placeholder: "Find a number, e.g. kill", ariaLabel: "Find a number, e.g. kill", oninput: () => fill() });
  const fill = () => {
    const wanted = find.value.trim().toLowerCase();
    const found = names.filter(x => stats[x] && (words(x) + x).toLowerCase().includes(wanted)).sort((a, b) => stats[b] - stats[a]);
    body.replaceChildren(...found.slice(0, 400).map(x => h("div", { title: x }, h("span", {}, words(x)), h("b", {}, num(stats[x])))),
      ...found.length ? [] : [h("p", { class: "soft" }, "Nothing by that name.")]);
  };
  return h("details", { class: "more", ontoggle: e => e.target.open && !body.children.length && fill() },
    h("summary", {}, `All ${num(names.length)} numbers the game keeps`), find, body);
}
const outcome = (won, over = true) => won === true ? h("span", { class: "tag won" }, "Won") : won === false ? h("span", { class: "tag" }, "Lost") : over ? null : h("span", { class: "tag on" }, "Running");
function copyName(name) {
  const [, y, mo, d, hh, mm, ss, why] = name.match(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)-\d{3}-(.+)$/) || [];
  return y ? `${when(Date.UTC(y, mo - 1, d, hh, mm, ss) / 1000)}, ${WHY[why] || why}` : name;
}
const rankName = n => n > 99 ? `S${String(n - 99).padStart(3, "0")}` : String(n);

/** Who is on this server, and who could come to it. */
function partPeople() {
  if (!now.server) return nobodyHome("Players");
  const list = h("div", { class: "block" });
  const button = (label, work, cls) => h("button", { type: "button", class: cls, onclick: e => work(e.currentTarget) }, label);
  let shape = "";
  const one = who => h("div", { class: who.team ? "person on" : "person" }, h("div", { class: "seat" },
    h("div", {}, h("h3", {}, who.name), h("p", { class: "soft" }, [who.team ? `playing, ${teamMid(who.team)}` : "in the game's menu",
      who.side ? `always goes to ${teamMid(who.side)}` : ""].filter(Boolean).join(", "))),
    h("div", { class: "row" }, button(who.team ? "Change side" : "Pick a side", () => move(who.id), "go"),
      who.team > 0 && button("Kick from match", async b => { if (await ask(`Kick ${who.name}?`, "They can come straight back.", [["yes", "Kick", "go"]])) act(b, async () => { await run("backend", `kick ${who.id}`); return `${who.name} was kicked from the match.`; }); }),
      who.team > 0 && button("Ban from this server", async b => {
        if (await ask(`Ban ${who.name} from this server?`, "You can lift the ban under Global, in Bans.", [["yes", "Ban", "bad"]]))
          act(b, async () => { const said = await run("backend", `ban ${who.id}`); if (!said.startsWith("banned")) throw new Error(said); return `${who.name} is banned from this server.`; });
      }, "bad"))));
  return { root: h("div", { class: "part" }, list), live() {
    const fresh = JSON.stringify([now.people, now.settings, now.mode]);
    if (fresh === shape) return;
    shape = fresh;
    const here = now.people.filter(x => !x.where || x.where === now.server).sort((a, b) => (b.team > 0) - (a.team > 0)), away = now.people.length - here.length;
    list.replaceChildren(...[h("h2", {}, "Players"), h("p", { class: "soft" }, "A side is kept in later matches on this server. Levels, unlocks and numbers are under Global, in Profiles."),
      ...here.map(one), !here.length && h("p", {}, "Nobody is here right now."),
      away > 0 && h("p", { class: "soft" }, `${players(away)} on other servers.`)].filter(Boolean));
  } };
}

/** Everybody who has ever been here, whichever server they play on. */
function partProfiles() {
  const list = h("div", { class: "block" });
  const opened = new Set(), levels = {}, known = {};
  let profiles = [], shape = "";
  const show = found => { if (found.profiles) { profiles = found.profiles; draw(); } return found.said; };
  const change = (b, who, action, more = {}) => act(b, async () => show(await call("profile", { id: who.id, action, ...more })));
  const button = (label, work, cls) => h("button", { type: "button", class: cls, onclick: e => work(e.currentTarget) }, label);

  function person(who) {
    const here = now.people.find(x => x.id === who.id);
    const level = h("input", { type: "number", min: 1, max: 1098, inputMode: "numeric", ariaLabel: `Level of ${who.name}`,
      value: levels[who.id] ?? (who.rank || 1), oninput: () => { levels[who.id] = level.value; hint.textContent = text(); } });
    const text = () => +level.value > 99 ? `That is level ${rankName(+level.value)}.` : "1 to 99, and from 100 up it means S001, S002 and so on.";
    const hint = h("p", { class: "soft" }, text());
    const file = h("input", { type: "file", accept: ".json,application/json", hidden: true, onchange: async () => {
      const chosen = file.files[0];
      if (!chosen) return;
      file.value = "";
      let data;
      try { data = JSON.parse(await chosen.text()); } catch { return toast("This is not a player profile file.", true); }
      if (await ask(`Use this file as the profile of ${who.name}?`, "The current profile goes into the backups.", [["yes", "Upload", "go"]])) change(null, who, "import", { data });
    } });
    const sure = async (b, action, title, body, label, cls) => { if (await ask(title, body, [["yes", label, cls]])) change(b, who, action); };
    const numbers = h("section", { class: "wide" });
    const tell = () => { const found = known[who.id]; if (found) numbers.replaceChildren(...career(found)); };
    const look = () => call(`player?id=${who.id}`).then(found => { known[who.id] = found; tell(); }).catch(() => {});
    tell();
    const box = h("details", { class: here ? "person on" : "person", open: opened.has(who.id), ontoggle: () => { if (box.open) { opened.add(who.id); look(); } else opened.delete(who.id); } },
      h("summary", { "data-more": "Open", "data-less": "Close" }, h("h3", {}, who.name), h("span", { class: "soft" }, who.broken ? "save is damaged" : who.rank ? `level ${rankName(who.rank)}` : "no save"),
        h("span", { class: "soft" }, here?.where ? now.servers.length > 1 ? `playing on ${here.where}` : "playing" : here ? "in the game's menu" : who.seen ? `last seen ${when(who.seen)}` : "not playing")),
      h("div", { class: "inside two-up" }, numbers,
        h("section", {}, h("h4", {}, "Progress"),
          h("div", { class: "row" }, h("label", {}, "Level", level),
            button("Unlock everything and set level", b => { const rank = level.value; change(b, who, "unlock", { rank }).then(() => delete levels[who.id]); }, "go"),
            button("Set level only", b => { const rank = level.value; change(b, who, "rank", { rank }).then(() => delete levels[who.id]); })), hint),
        h("section", {}, h("h4", {}, "Repair"),
          h("div", { class: "row" },
            button("Check and repair", b => change(b, who, "repair")),
            button("Clear loadouts", b => sure(b, "clear_kits", `Clear the loadouts of ${who.name}?`, "The saved gear of each class goes away. The level and unlocks stay. This helps when a profile will not load.", "Clear", "go")),
            button("Reset profile", b => sure(b, "reset", `Reset the profile of ${who.name}?`, "The player starts from level 1. The current profile goes into the backups, so it can be restored.", "Reset", "bad"), "bad"),
            button("Ban from every server", async b => {
              if (await ask(`Ban ${who.name} from every server?`, "You can lift the ban again under Bans.", [["yes", "Ban", "bad"]]))
                act(b, async () => { const said = await run("backend", `gban ${who.id}`); if (!said.startsWith("banned")) throw new Error(said); return `${who.name} is banned.`; });
            }, "bad"),
            button("Delete profile", b => sure(b, "remove", `Delete ${who.name}?`, "The save, the backups and the player's entry here all go away, and the next visit starts as somebody new. A last copy stays in the folder deleted_profiles.", "Delete", "bad"), "bad"))),
        h("section", { class: "wide" }, h("h4", {}, "Backups"),
          h("div", { class: "row" }, button("Back up now", b => change(b, who, "backup")), button("Upload a file", () => file.click()), file),
          who.backups.length ? h("ul", { class: "copies" }, who.backups.map(name => h("li", {}, copyName(name),
            h("div", { class: "row" }, button("Restore", b => ask(`Restore ${who.name} from this backup?`, `${copyName(name)}. The current profile is backed up too.`, [["yes", "Restore", "go"]]).then(ok => ok && change(b, who, "restore", { name }))),
              button("Download", b => act(b, async () => {
                const data = await call(`backup?id=${who.id}&name=${name}`);
                const link = h("a", { href: URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" })), download: `bf2042-${who.id}-${name}.json` });
                link.click();
                setTimeout(() => URL.revokeObjectURL(link.href), 5000);
              })))))) : h("p", { class: "soft" }, "None yet. Every change made here backs up first."))));
    return box;
  }
  /** What a player has done, large numbers first. */
  function career(found) {
    const past = found.history, main = found.main, rated = (main.won || 0) + (main.lost || 0);
    const time = (start, name) => branch(found.stats, start).slice(0, 8).map(x => ({ name: name(x.code), value: x.value }));
    const chart = (name, rows, show) => rows.length > 0 && h("div", {}, h("h5", {}, name), bars(rows, show));
    const arms = arsenal(found.stats);
    return [h("h4", {}, "Statistics"),
      tiles([...mainTiles(main), ["Time played", main.seconds ? length(main.seconds) : null],
        ["Matches won", share(main.won, rated), `${num(main.won || 0)} of ${num(rated)}`], ["XP", main.xp ? num(main.xp) : null],
        ["Best match", past.best ? `${num(past.best)} XP` : null], ["Items", num(found.items)], ["Dog tags", found.dogTags ? num(found.dogTags) : null]]),
      arms && h("div", {}, h("h5", {}, "Weapons and vehicles"), arms),
      h("div", { class: "two-up" },
        chart("XP in the last matches", past.recent.map(x => ({ name: mapName(x.level), value: x.xp, hint: `${title(x.level, x.mode)}, ${when(x.at)}, ${length(x.seconds)}` })), num),
        chart("Time on each map", time("tp_lvl", placeName), length), chart("Time in each mode", time("tp_gm", code => GAMES[code] || code.toUpperCase()), length)),
      allNumbers(found.stats)].filter(Boolean);
  }
  function draw() {
    list.replaceChildren(h("h2", {}, "Profiles"), ...profiles.length
      ? [...profiles].sort((a, b) => b.online - a.online || b.seen - a.seen).map(person)
      : [h("p", { class: "soft" }, "Nobody has been here yet. A player shows up after reaching the game's menu for the first time.")]);
  }
  const fetchAll = () => call("profiles").then(show).catch(error => toast(error.message, true));
  const text = h("input", { maxLength: 200, required: true, ariaLabel: "Message to everyone", placeholder: "e.g. Map change in a minute" });
  fetchAll();
  return {
    live() {
      const fresh = JSON.stringify(now.people.map(x => [x.id, x.where]));
      if (fresh === shape) return;
      const joined = shape && JSON.parse(shape).map(x => x[0]).join() !== now.people.map(x => x.id).join();
      shape = fresh;
      if (joined) fetchAll();
      else if (!list.contains(document.activeElement) || document.activeElement.tagName !== "INPUT") draw();
    },
    root: h("div", { class: "part" }, list,
      block("Message", h("p", { class: "soft" }, "To everybody who is signed in, on every server."), h("form", { class: "row", onsubmit: e => {
        e.preventDefault();
        act(e.submitter, async () => { const said = await run("backend", `say ${text.value}`); const n = +(said.match(/said to (\d+)/)?.[1] ?? 0); if (!n) throw new Error("Nobody is connected, so nobody would see it."); text.value = ""; return `Sent to ${players(n)}.`; });
      } }, h("div", { class: "grow" }, text), h("button", { class: "go" }, "Send")))),
  };
}

function partBans() {
  const box = h("div", { class: "block" }, h("h2", {}, "Bans"));
  const load = () => call("bans").then(({ bans: all }) => box.replaceChildren(h("h2", {}, "Bans"), all.length
    ? h("ul", { class: "copies" }, all.map(ban => h("li", {}, `${ban.name || ban.id}, ${ban.server ? `server ${ban.server}` : "every server"}, ${when(ban.at)}${ban.reason ? `: ${ban.reason}` : ""}`,
      h("button", { type: "button", onclick: e => act(e.currentTarget, async () => { const said = await run("backend", `unban ${ban.id}${ban.server ? " " + ban.server : ""}`); load(); if (!said.startsWith("lifted")) throw new Error(said); return "Ban lifted."; }) }, "Lift ban"))))
    : h("p", { class: "soft" }, "Nobody is banned. Ban somebody from one server in its Players, or from every server in Profiles."))).catch(error => toast(error.message, true));
  load();
  return { root: h("div", { class: "part" }, box) };
}

/* matches */

const ENDED = { finished: "played to the end", left: "everybody left", replaced: "the map was changed", server: "the server went away" };
/** What each team ended on, as 0 : 235, or the attackers' own. */
function ticketsLeft(x) {
  const [one, two] = x.tickets.map(pair => pair?.[0]);
  if (one === undefined && two === undefined) return "";
  return one === undefined || two === undefined ? `${tickets(one ?? two)} left`
    : `tickets ${num(one)} : ${num(two)}`;
}
/** The tickets over the match, one line a team, and the numbers at
    any moment under the pointer. */
function course(x) {
  const points = x.course || [], sides = [1, 2].filter(n => points.some(p => p[n] !== null));
  if (points.length < 3 || !sides.length) return null;
  const W = 600, H = 150, end = Math.max(points[points.length - 1][0], 1), top = Math.max(...x.tickets.filter(Boolean).map(pair => pair[1]), ...points.flatMap(p => sides.map(n => p[n] || 0)), 1);
  const draw = (tag, values) => { const el = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(values)) el.setAttribute(k, v); return el; };
  const px = p => p[0] / end * W, py = v => H - v / top * (H - 4) - 1;
  const mark = draw("line", { class: "mark", y1: 0, y2: H, x1: 0, x2: 0, visibility: "hidden" });
  const svg = draw("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", "aria-hidden": "true" });
  svg.append(draw("line", { class: "base", x1: 0, x2: W, y1: H - 1, y2: H - 1 }), ...sides.map(n => draw("polyline", { class: `line-${n}`, points: points.filter(p => p[n] !== null).map(p => `${px(p)},${py(p[n])}`).join(" ") })), mark);
  const at = h("span", { class: "soft" }), values = sides.map(n => h("b", {}));
  const show = p => { at.textContent = clock(p[0]); values.forEach((el, i) => { el.textContent = num(p[sides[i]] ?? 0); }); };
  const last = points[points.length - 1], rest = () => { mark.setAttribute("visibility", "hidden"); show(last); };
  const plot = h("div", { class: "plot", onpointermove: e => {
    const box = plot.getBoundingClientRect(), want = (e.clientX - box.left) / box.width * end;
    const p = points.reduce((near, q) => Math.abs(q[0] - want) < Math.abs(near[0] - want) ? q : near);
    mark.setAttribute("x1", px(p)); mark.setAttribute("x2", px(p)); mark.setAttribute("visibility", "visible"); show(p);
  }, onpointerleave: rest }, svg);
  rest();
  return h("figure", { class: "course", ariaLabel: "Tickets during the match" }, h("figcaption", {}, h("span", { class: "course-name" }, "Tickets"),
    ...sides.map((n, i) => h("span", { class: `key key-${n}` }, h("i"), teamText(n, x.mode), " ", values[i])), at), plot,
    h("div", { class: "ends soft" }, h("span", {}, "0:00"), h("span", {}, clock(end))));
}

function partHistory() {
  const sums = h("div"), list = h("div", { class: "games" }), more = h("button", { type: "button", onclick: () => { shown += 20; draw(); } }, "Show more");
  const wipe = h("button", { type: "button", class: "bad", onclick: async e => {
    const button = e.currentTarget;
    if (await ask("Clear the match history?", "Every finished match goes away. Players keep their levels and numbers.", [["yes", "Clear history", "bad"]]))
      act(button, async () => { take(await call("match", { all: true })); return "The history is empty now."; });
  } }, "Clear history");
  const opened = new Set(), full = {};
  let matches = [], running = [], shown = 20, shape = "", looks = 0;

  function one(x) {
    const body = h("div", { class: "inside" }), map = mapOf(x.level), best = x.players[0];
    const won = x.won ? `Won by ${teamMid(x.won, x.mode)}` : "";
    const fill = () => { const found = full[x.id]; if (found) body.replaceChildren(...details(found)); };
    const look = () => { fill(); if (!full[x.id] || !x.over) call(`match?id=${x.id}`).then(found => { full[x.id] = found; fill(); }).catch(() => {}); };
    const box = h("details", { class: x.over ? "game" : "game on", vars: colors(map), open: opened.has(x.id), ontoggle: () => { if (box.open) { opened.add(x.id); look(); } else opened.delete(x.id); } },
      h("summary", { "data-more": "Open", "data-less": "Close" }, h("i"),
        h("div", {}, h("h3", {}, mapName(x.level)), h("span", { class: "soft" }, [modeOf(x.mode)?.name || x.mode, now.servers.length > 1 && x.server].filter(Boolean).join(", "))),
        h("div", {}, h("b", {}, x.over ? length(x.seconds) : clock(x.seconds)), h("span", { class: "soft" }, when(x.at))),
        h("div", { class: "who" }, h("b", {}, x.players.map(p => p.name).join(", ")), h("span", { class: "soft" }, [won, ticketsLeft(x), best?.xp > 0 && `${num(x.players.reduce((sum, p) => sum + p.xp, 0))} XP`].filter(Boolean).join(", "))),
        x.players.length === 1 || !x.over ? outcome(x.over ? best?.won : null, x.over) : null), body);
    if (box.open) x.over ? fill() : look();
    return box;
  }
  function details(x) {
    const column = (name, value) => x.players.some(p => value(p) !== undefined) && [name, value];
    const columns = [column("Side", p => p.team ? teamText(p.team, x.mode) : undefined), column("In the match", p => length(p.seconds)), column("XP", p => num(p.xp)),
      ...Object.entries(MAIN).map(([key, name]) => x.players.some(p => p.main[key]) && [name, p => num(p.main[key] || 0)]),
      column("K/D", p => ratio(p.main) ?? undefined), column("Accuracy", p => share(p.main.hit, p.main.fired) ?? undefined)].filter(Boolean);
    const rules = [x.rules.versus && "players against bots", ...(x.rules.presets || []).map(name => catalog.presets.find(p => p.name === name)?.title || name)].filter(Boolean);
    return [course(x), h("p", {}, [x.over ? ENDED[x.how] || "" : "still running", x.bots[0] + x.bots[1] > 0 && `up to ${num(x.bots[0])} against ${num(x.bots[1])} bots`, ...rules].filter(Boolean).join(", ").replace(/^./, c => c.toUpperCase())),
      h("div", { class: "table" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Player"), columns.map(([name]) => h("th", { scope: "col" }, name)))),
        h("tbody", {}, x.players.map(p => h("tr", {}, h("th", { scope: "row" }, p.name, " ", outcome(p.won)), columns.map(([, value]) => h("td", {}, value(p) ?? "–"))))))),
      ...x.players.map(p => { const arms = arsenal(p.stats || {}); return arms && h("div", {}, x.players.length > 1 && h("h5", {}, p.name), arms); }).filter(Boolean),
      ...x.players.map(p => { const all = allNumbers(p.stats || {}); if (all) all.firstChild.textContent = `${p.name}: ${all.firstChild.textContent}`; return all; }).filter(Boolean),
      x.over && h("div", { class: "row" }, h("button", { type: "button", onclick: e => act(e.currentTarget, async () => { take(await call("match", { id: String(x.id) })); return "Taken out of the history."; }) }, "Remove from history"))].filter(Boolean);
  }
  function draw() {
    const all = [...running.map(x => x.id === now.match?.id ? { ...now.match, server: x.server } : x).filter(x => x.players.length), ...matches], by = {};
    for (const x of matches) by[x.level] = (by[x.level] || 0) + 1;
    const favourite = Object.entries(by).sort((a, b) => b[1] - a[1])[0];
    sums.replaceChildren(...matches.length ? [tiles([["Matches", num(matches.length)], ["Time played", length(matches.reduce((sum, x) => sum + x.seconds, 0))],
      ["XP earned", num(matches.reduce((sum, x) => sum + x.players.reduce((xp, p) => xp + p.xp, 0), 0))], ["Played most", mapName(favourite[0]), times(favourite[1])]])] : []);
    list.replaceChildren(...all.length ? all.slice(0, shown).map(one) : [h("p", { class: "soft" }, "No match has been played yet. One shows up here as soon as somebody is in it.")]);
    more.hidden = all.length <= shown;
    wipe.hidden = !matches.length;
  }
  const take = found => { ({ matches, running } = found); draw(); };
  const fetchAll = () => call("matches").then(take).catch(error => toast(error.message, true));
  fetchAll();
  return {
    live() {
      // the other servers are looked at now and then
      const fresh = JSON.stringify([now.match?.id, now.match?.over, now.settings, now.servers.map(x => [x.name, x.phase])]);
      if (fresh !== shape || running.length > 1 && ++looks % 4 === 0) { shape = fresh; fetchAll(); }
      else if (now.match && !list.contains(document.activeElement)) draw();
    },
    root: h("div", { class: "part" }, block("Matches", sums, list, h("div", { class: "row" }, more, wipe))),
  };
}

/* rules files */

function partFiles() {
  const files = h("select", { ariaLabel: "Rules file", onchange: () => openFile(files.value) });
  const area = h("textarea", { spellcheck: false, ariaLabel: "Text of the rules file", oninput: () => { dirty = true; } });
  const back = h("button", { type: "button", onclick: async e => {
    const button = e.currentTarget;
    if (await ask("Bring the original back?", "Your changes to this file will be gone.", [["yes", "Restore original", "bad"]]))
      act(button, async () => { dirty = false; fill((await call("arena/reset", { name: files.value })).arenas); return "The file is the original again."; });
  } }, "Restore original");
  let arenas = [], dirty = false, current = "";
  const extra = h("input", { list: "rule-names", placeholder: "Start typing, e.g. Damage", ariaLabel: "Name of a rule to add" });
  function openFile(name) {
    const show = () => { current = name; files.value = name; const file = arenas.find(x => x.name === name); area.value = file?.text || ""; back.hidden = !file?.edited; dirty = false; };
    if (!dirty) return show();
    ask("Drop your changes?", "This file has changes you have not saved.", [["yes", "Drop them", "bad"]]).then(yes => yes ? show() : files.value = current);
  }
  function fill(found) {
    arenas = found;
    const name = current || (arenas.some(x => x.name === "breakthroughpvevp") ? "breakthroughpvevp" : arenas[0]?.name);
    files.replaceChildren(...arenas.map(x => h("option", { value: x.name }, `${ARENAS[x.name] || x.name}${x.edited ? " (edited)" : ""}`)));
    if (name) openFile(name);
  }
  call("arenas").then(x => fill(x.arenas)).catch(error => toast(error.message, true));
  return {
    root: h("div", { class: "part" },
      block("Rules files", h("p", { class: "soft" }, "The rules of each mode, for those who like to tinker. They are the same on every server. The panel checks a file before saving it, and you can always get the original back."),
        files, area,
        h("div", { class: "row" }, h("div", { class: "grow" }, extra, h("datalist", { id: "rule-names" }, catalog.rules.map(x => h("option", { value: x.name }, x.kind)))),
          h("button", { type: "button", onclick: () => {
            const rule = catalog.rules.find(x => x.name === extra.value.trim());
            if (!rule) return toast("There is no such rule. Pick one from the list.", true);
            area.value = area.value.trimEnd() + `\n${rule.name} = ${/bool/i.test(rule.kind) ? "true" : "1"}\n`;
            dirty = true; extra.value = ""; area.scrollTop = area.scrollHeight; area.focus();
          } }, "Add rule")),
        h("div", { class: "row" }, h("button", { type: "button", class: "go", onclick: e => act(e.currentTarget, async () => {
          const found = await call("arena", { name: files.value, text: area.value });
          dirty = false; fill(found.arenas);
          return "Saved. The next match will use these rules.";
        }) }, "Save file"), back))),
  };
}

/* console */

const typed = [];
let target = "game";
function partConsole() {
  const log = h("div", { id: "log", tabIndex: 0, role: "log", ariaLabel: "Command log" });
  const line = h("input", { autocapitalize: "off", autocomplete: "off", spellcheck: false, ariaLabel: "Command", placeholder: "e.g. info" });
  const cmds = h("div", { class: "cmds" });
  let at = 0, shape = "";
  line.addEventListener("keydown", e => {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.preventDefault();
    at = Math.min(Math.max(at + (e.key === "ArrowUp" ? 1 : -1), 0), typed.length);
    line.value = at ? typed[typed.length - at] : "";
  });
  const list = () => cmds.replaceChildren(...COMMANDS[target].map(([text, what]) => h("button", { type: "button",
    onclick: () => { line.value = text; line.focus(); } }, h("code", {}, text), h("span", {}, what))));
  list();
  return {
    live() {
      const fresh = JSON.stringify(now.log);
      if (fresh === shape) return;
      shape = fresh;
      const low = log.scrollHeight - log.scrollTop - log.clientHeight < 40 || !log.children.length;
      log.replaceChildren(...now.log.length ? now.log.map(x => h("div", {},
        h("b", { title: `${when(x.at)}, ${x.who}` }, x.line), h("pre", {}, x.said || "(no answer)")))
        : [h("pre", { class: "soft" }, "Commands from the panel and the server's answers will show up here.")]);
      if (low) log.scrollTop = log.scrollHeight;
    },
    root: h("div", { class: "part" }, block("Console",
      pick("target", "", [["game", "Game server"], ["backend", "Backend"]], target, id => { target = id; list(); }),
      log,
      h("form", { class: "row", onsubmit: e => {
        e.preventDefault();
        const text = line.value.trim();
        if (!text) return;
        if (typed.at(-1) !== text) typed.push(text);
        at = 0;
        act(e.submitter, async () => { await run(target, text); line.value = ""; });
      } }, h("div", { class: "grow" }, line), h("button", { class: "go" }, "Send")),
      h("h3", {}, "Commands"), h("p", { class: "soft" }, "Click one to fill it in. Change what you need, then send."), cmds)),
  };
}

/* ---------- keeping up ---------- */

let timer = 0, asking = false, lost = false;
async function refresh() {
  clearTimeout(timer);
  if (asking) { timer = setTimeout(refresh, 400); return; }
  asking = true;
  const wanted = chosen;
  try {
    const fresh = await call("state?server=" + encodeURIComponent(wanted));
    if (!catalog) { catalog = await call("catalog"); addMaps(catalog.maps); }
    // another one was picked in the meantime
    if (wanted !== chosen) return;
    // the one that was picked has gone, and the backend showed another
    if (now?.server && fresh.server && fresh.server !== chosen) toast(`${chosen} has gone. This is ${fresh.server} now.`, true);
    now = fresh;
    chosen = fresh.server;
    $("match").inert = $("work").inert = false;
    if (lost) { lost = false; drawn = ""; }
    match();
    if (!part) open(keep.get("panel-part")); else if (about() !== madeFor) make(); else live?.();
    notices();
  } catch (error) {
    if (!lost) { lost = true; $("place").textContent = "No connection"; $("phase").textContent = error.message; $("front").hidden = true; $("speed").hidden = true; $("match-acts").replaceChildren(); }
  } finally {
    asking = false;
    if (!document.hidden) timer = setTimeout(refresh, wanted === chosen || !now ? 2500 : 0);
  }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
refresh();
