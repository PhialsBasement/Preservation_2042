"""Presets the panel can switch on, as settings on top of an Arena.

The names come from data/mutators.txt and the values stay inside the
ranges EA's own rule editor allowed. Which of them every mode listens
to has not been played through, so the panel says so.
"""
from ..content import arena

# settings of the sky, by what they bring
STORM = ("Tornado", "Storm")
CALM = "ClearNoStorm"
SKY = (CALM, "Tornado", "Storm", "RainAtStart", "SpecialWeather")

WEATHER, BOTS = "weather", "bots"


def _sky(level: str) -> list:
    """The weather settings of one map, without the map's name."""
    place = level.rpartition("/")[2].partition("MP_")[2]
    start = f"{place}_"
    return [entry.name for entry in arena.definitions().values()
            if place and entry.name.startswith(start)
            and entry.kind == "float"
            and any(word in entry.name for word in SKY)]


def _stormy(name: str) -> bool:
    return name.endswith("RainAtStartWithTornado") or (
        any(word in name for word in STORM)
        and not any(calm in name for calm in ("NoTornado", "NoStorm")))


def _storm(level: str, versus) -> dict:
    sky = _sky(level)
    wanted = [name for name in sky if _stormy(name)] or \
        [name for name in sky if name.endswith("RainAtStart")]
    return {name: "1" if name in wanted else "0" for name in sky} \
        if wanted else {}


def _clear(level: str, versus) -> dict:
    return {name: "1" if name.endswith(CALM) else "0"
            for name in _sky(level)}


def _tough(level: str, versus) -> dict:
    if not versus:
        return {}
    return {"SoldierMaxHealthMultiplier_PerTeam":
            f"1, {versus['side']}: 3"}


def _always(**values):
    return lambda level, versus: values


PRESETS = {
    "hardcore": {
        "title": "Hardcore",
        "what": "Damage times 1.5, friendly fire, no minimap, compass or "
                "healing over time.",
        "settings": _always(DamageMultiplier_PerTeam="1.5",
                            FriendlyFireAllowed_PerTeam="true",
                            MinimapAllowed_PerTeam="false",
                            CompassAllowed_PerTeam="false",
                            SoldierHealthRegenAllowed_PerTeam="false"),
    },
    "chaos": {
        "title": "Chaos",
        "what": "Faster running and throwing, back in the fight almost at "
                "once, vehicles more often, magazines without end.",
        "settings": _always(SoldierMovementSpeedMultiplier_PerTeam="1.2",
                            SoldierRespawnDelayMultiplier_PerTeam="0.1",
                            VehicleCallInCoolDownMultiplier_PerTeam="0.2",
                            InfiniteWeaponMagazines_PerTeam="true",
                            ThrowSpeedMultiplier="1.5"),
    },
    "long": {
        "title": "Long match",
        "what": "Twice the tickets, and the longest round the game allows.",
        "settings": _always(TicketMultiplier="2",
                            Breakthrough_ModeTime="120",
                            Conquest_ModeTime="60"),
    },
    "tough": {
        "title": "Tough players",
        "what": "Players have three times the health. Goes with players "
                "against bots.",
        "needs": "versus",
        "settings": _tough,
    },
    "storm": {
        "title": "Storm", "group": WEATHER,
        "what": "A tornado or a storm, on maps that have them.",
        "settings": _storm,
    },
    "clear": {
        "title": "Clear sky", "group": WEATHER,
        "what": "No storm and no tornado.",
        "settings": _clear,
    },
    "easy": {
        "title": "Easy bots", "group": BOTS,
        "what": "Portal's “Beginner” level.",
        "settings": _always(AiDifficulty_PerTeam="0"),
    },
    "medium": {
        "title": "Medium bots", "group": BOTS,
        "what": "Portal's “Intermediate” level.",
        "settings": _always(AiDifficulty_PerTeam="1"),
    },
    "hard": {
        "title": "Hard bots", "group": BOTS,
        "what": "Portal's “Advanced” level.",
        "settings": _always(AiDifficulty_PerTeam="2"),
    },
}


def chosen(names) -> tuple:
    """These presets, in their usual order; one from each group."""
    unknown = [name for name in names if name not in PRESETS]
    if unknown:
        raise ValueError(f"There is no rule set {unknown[0]}.")
    picked, groups = [], set()
    for name, preset in PRESETS.items():
        group = preset.get("group")
        if name not in names or group in groups:
            continue
        picked.append(name)
        if group:
            groups.add(group)
    return tuple(picked)


def settings(names, level: str = "", versus=None) -> dict:
    """What these presets set for a match on this map."""
    found = {}
    for name in names:
        found |= PRESETS[name]["settings"](level, versus)
    return found


def asked_for(world) -> dict:
    """What an admin wants of the next match, to compare with what
    the running one was started with."""
    versus = getattr(world, "versus", None)
    return {"versus": dict(versus) if versus else None,
            "presets": list(getattr(world, "presets", ()))}


def listed() -> list:
    return [{"name": name, "title": preset["title"],
             "what": preset["what"],
             "group": preset.get("group", ""),
             "needs": preset.get("needs", "")}
            for name, preset in PRESETS.items()]
