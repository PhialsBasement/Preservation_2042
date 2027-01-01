"""Player profiles as the panel shows and changes them.

Every change keeps a copy of the profile first, so each one can be
taken back. A player who is connected is changed where the server
holds them, and one who is away in their save, so an autosave never
writes an old profile over a new one.
"""
import json
import re
import shutil
import time
from pathlib import Path

from ..model.careers import from_dict, to_dict
from ..model.matches import known
from ..model.player import (STARTING_BALANCES, Career, License,
                            default_wallet)

# 1 to 99, then S001 to S999
TOP_RANK = 1098
KEPT = 30
MAX_BYTES = 8 * 1024 * 1024
BACKUP_NAME = re.compile(r"^\d{8}-\d{6}-\d{3}-[a-z]{1,12}$")
CATALOGUES = ("items", "items_progress", "item_sources")


class ProfileError(ValueError):
    """Something the person at the panel has to know or do."""


class Profiles:
    def __init__(self, world, folder=None):
        self.world = world
        self.folder = Path(folder) / "career_backups" if folder else None

    # ---- reading ----

    def _store(self):
        if self.world.careers is None:
            raise ProfileError("This server does not save profiles.")
        return self.world.careers

    def _session(self, persona_id: int):
        for entry in list(self.world.sessions):
            if getattr(entry, "is_server", False):
                continue
            if entry.state.persona.persona_id == persona_id:
                return entry
        return None

    def _in_match(self, persona_id: int) -> bool:
        from ..admin.commands import game_of
        return game_of(self.world, persona_id) is not None

    def _career(self, persona_id: int):
        """The career and nothing else; None when it cannot be read."""
        entry = self._session(persona_id)
        if entry is not None:
            return entry.state.career
        path = self._store().file_for(persona_id)
        try:
            return from_dict(json.loads(path.read_text()))
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            return None

    def known_items(self) -> list:
        content = self.world.content
        if content is None:
            return []
        return list(dict.fromkeys(
            record.identifier for kind in CATALOGUES
            for record in content.list(kind)))

    def listed(self) -> list:
        """Everybody this server has met."""
        found = {}
        accounts = getattr(self.world.players, "accounts", None) or {}
        for entry in accounts.values():
            if entry.get("persona_id"):
                found[int(entry["persona_id"])] = {
                    "name": entry.get("name", ""),
                    "seen": int(entry.get("last_seen", 0))}
        store = self.world.careers
        if store is not None and store.path.is_dir():
            for path in store.path.glob("*.json"):
                if path.stem.isdigit():
                    found.setdefault(int(path.stem), {"name": "", "seen": 0})
        for entry in list(self.world.sessions):
            if getattr(entry, "is_server", False):
                continue
            persona = entry.state.persona
            about = found.setdefault(persona.persona_id, {"seen": 0})
            about["name"] = persona.name
        return [self.about(key, **value)
                for key, value in sorted(found.items())]

    def about(self, persona_id: int, name: str = "", seen: int = 0) -> dict:
        career = self._career(persona_id)
        broken = career is None and self._store().file_for(
            persona_id).exists()
        return {
            # past 2^53 a browser would round it
            "id": str(persona_id),
            "name": name or f"Player {persona_id}",
            "seen": seen,
            "online": self._session(persona_id) is not None,
            "playing": self._in_match(persona_id),
            "broken": broken,
            "rank": career.rank if career else 0,
            "items": len(career.owned_items) if career else 0,
            "side": self.world.sides.get(persona_id, 0),
            "backups": self.backups(persona_id),
        }

    def numbers(self, persona_id: int) -> dict:
        """What a player has done, in their career and match by match."""
        career = self._career(persona_id)
        if career is None:
            raise ProfileError("This player has no save yet.")
        # the last round's own copy of a number, and not a total
        totals = {name: value for name, value in career.stats.items()
                  if not name.startswith("last_")}
        return {"id": str(persona_id), "rank": career.rank,
                "experience": career.experience,
                "items": len(career.owned_items),
                "dogTags": len(career.dog_tags),
                "main": known(totals), "stats": dict(sorted(totals.items())),
                "history": self.world.matches.career(persona_id)}

    # ---- copies ----

    def _place(self, persona_id: int) -> Path:
        if self.folder is None:
            raise ProfileError("There is no folder for backups.")
        return self.folder / str(int(persona_id))

    def backups(self, persona_id: int) -> list:
        if self.folder is None or not self._place(persona_id).is_dir():
            return []
        return sorted((path.stem for path
                       in self._place(persona_id).glob("*.json")
                       if BACKUP_NAME.match(path.stem)), reverse=True)

    def backup(self, persona_id: int, why: str = "manual") -> str:
        """Keep a copy of the profile as it is now."""
        place = self._place(persona_id)
        name = self._free_name(place, why)
        career = self._career(persona_id)
        source = self._store().file_for(persona_id)
        if career is None and not source.exists():
            raise ProfileError("This player has no save yet.")
        place.mkdir(parents=True, exist_ok=True)
        if career is None:
            # unreadable, and kept as it is for a second look
            shutil.copy2(source, place / f"{name}.damaged")
            return ""
        target = place / f"{name}.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(to_dict(career), indent=2, sort_keys=True))
        tmp.replace(target)
        # one made by hand is never pushed out by the automatic ones
        kind = [old for old in self.backups(persona_id)
                if old.endswith("-manual") == name.endswith("-manual")]
        for old in kind[KEPT:]:
            (place / f"{old}.json").unlink(missing_ok=True)
        return name

    def _free_name(self, place: Path, why: str) -> str:
        now = int(time.time() * 1000)
        while True:
            # in UTC, which the browser turns into its own time
            name = (time.strftime("%Y%m%d-%H%M%S", time.gmtime(now / 1000))
                    + f"-{now % 1000:03d}-{why}")
            if not list(place.glob(f"{name}.*")):
                return name
            now += 1

    def read_backup(self, persona_id: int, name: str) -> bytes:
        if name not in self.backups(persona_id):
            raise ProfileError("There is no such backup.")
        return (self._place(persona_id) / f"{name}.json").read_bytes()

    # ---- changing ----

    def _between_matches(self, persona_id: int):
        if self._in_match(persona_id):
            raise ProfileError(
                "The player is in a match. Let them go back to the game's "
                "menu, then try again.")

    def _put(self, persona_id: int, wanted: Career):
        """Make this the player's career, wherever they are."""
        with self.world.lock:
            store = self._store()
            entry = self._session(persona_id)
            career = entry.state.career if entry else wanted
            if entry:
                revision = career.revision
                for name, value in vars(wanted).items():
                    setattr(career, name, value)
                career.revision = revision
            career.touch()
            store.forget(persona_id)
            store.save(persona_id, career)

    def _after(self, persona_id: int) -> str:
        return (" The player is in the game now, and sees the change after "
                "restarting it.") if self._session(persona_id) else ""

    def unlock(self, persona_id: int, rank=None) -> str:
        every = self.known_items()
        if len(every) < 1000:
            raise ProfileError(
                "The item catalogue is empty, so nothing was changed.")
        if rank is not None and not 1 <= rank <= TOP_RANK:
            raise ProfileError(f"The level has to be from 1 to {TOP_RANK}.")
        if self._career(persona_id) is None:
            raise ProfileError(
                "This player has no save that can be read. Let them reach "
                "the game's menu once, or use repair.")
        self.backup(persona_id, "unlock")
        with self.world.reporting(persona_id) as player:
            career = player.career
            career.owned_items = list(dict.fromkeys(
                list(career.owned_items) + every))
            if rank is not None:
                career.rank = career.acknowledged_rank = rank
                career.experience = 0
                career.rank_ups = []
            career.touch()
        self._save_now(persona_id)
        said = f"Unlocked {len(every)} items." if rank is None \
            else f"Unlocked {len(every)} items, level {rank}."
        return said + self._after(persona_id)

    def _save_now(self, persona_id: int):
        entry = self._session(persona_id)
        if entry:
            self._store().save(persona_id, entry.state.career)

    def set_rank(self, persona_id: int, rank: int) -> str:
        if not 1 <= rank <= TOP_RANK:
            raise ProfileError(f"The level has to be from 1 to {TOP_RANK}.")
        if self._career(persona_id) is None:
            raise ProfileError("This player has no save yet.")
        self.backup(persona_id, "rank")
        with self.world.reporting(persona_id) as player:
            career = player.career
            career.rank = career.acknowledged_rank = rank
            career.experience = 0
            career.rank_ups = []
            career.touch()
        self._save_now(persona_id)
        return f"Level set to {rank}." + self._after(persona_id)

    def fresh(self) -> Career:
        """What a new player starts with."""
        career = Career(wallet=default_wallet())
        career.wallet.update(STARTING_BALANCES)
        career.licenses = [License("kingston_gating_int"),
                           License("standard-edition-license")]
        return career

    def reset(self, persona_id: int) -> str:
        self._between_matches(persona_id)
        self.backup(persona_id, "reset")
        self._put(persona_id, self.fresh())
        return "Profile reset. The old one is in the backups." \
            + self._after(persona_id)

    def remove(self, persona_id: int) -> str:
        """Delete a player: the save, the account, and their id, which
        the next new player gets. A last copy stays on the disk."""
        with self.world.lock:
            if self._session(persona_id) is not None:
                raise ProfileError("The player is connected. Let them close the game, then "
                    "try again.")
            bans = getattr(self.world, "bans", None)
            if bans is not None and any(ban.persona_id == persona_id
                                        for ban in bans.all()):
                raise ProfileError("This player is banned, and the ban goes by the profile. "
                    "Lift it first.")
            try:
                self.backup(persona_id, "delete")
            except ProfileError:
                # an account that never got as far as a save
                pass
            self._put_away(persona_id)
            store = self._store()
            store.file_for(persona_id).unlink(missing_ok=True)
            store.forget(persona_id)
            players = self.world.players
            if players is not None:
                with players.lock:
                    players.accounts = {
                        key: entry for key, entry in players.accounts.items()
                        if int(entry.get("persona_id") or 0) != persona_id}
                    players.save()
            self.world.sides.pop(persona_id, None)
            self.world.matches.forget(persona_id)
        return ("Profile deleted. A last copy is in the folder "
                   "deleted_profiles.")

    def _put_away(self, persona_id: int):
        """Move the copies out of reach of whoever gets the id next."""
        place = self._place(persona_id)
        if not place.is_dir():
            return
        away = self.folder.parent / "deleted_profiles"
        away.mkdir(parents=True, exist_ok=True)
        place.rename(away / self._free_name(away, str(persona_id)))

    def clear_kits(self, persona_id: int) -> str:
        """Forget saved kits only, which the game then makes anew."""
        self._between_matches(persona_id)
        career = self._career(persona_id)
        if career is None:
            raise ProfileError(
                "Use repair first, since the save cannot be read.")
        self.backup(persona_id, "kits")
        career = from_dict(to_dict(career))
        career.loadouts, career.kits = {}, []
        career.default_loadout_id = career.progress_loadout_id = ""
        career.last_played, career.last_played_characters = b"", []
        self._put(persona_id, career)
        return "Loadouts cleared, progress kept." + self._after(persona_id)

    def restore(self, persona_id: int, name: str) -> str:
        return self.put_back(persona_id, self.read_backup(persona_id, name))

    def put_back(self, persona_id: int, raw: bytes) -> str:
        """Use a copy, one kept here or one sent from a browser."""
        self._between_matches(persona_id)
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or "rank" not in data \
                    or "wallet" not in data:
                raise ValueError("not a career")
            career = from_dict(data)
            json.dumps(to_dict(career))
        except (ValueError, TypeError, AttributeError, KeyError):
            raise ProfileError("This is not a player profile file.") \
                from None
        try:
            self.backup(persona_id, "restore")
        except ProfileError:
            # nothing there yet, so nothing to lose
            pass
        self._put(persona_id, career)
        return "Profile restored from the backup." + self._after(persona_id)

    def repair(self, persona_id: int) -> str:
        """Put right what can be told to be wrong, and say what."""
        self._between_matches(persona_id)
        career = self._career(persona_id)
        if career is None:
            for name in self.backups(persona_id):
                try:
                    self.put_back(persona_id,
                                  self.read_backup(persona_id, name))
                except ProfileError:
                    continue
                return ("The save was damaged. The last good backup is back "
                        "in place." + self._after(persona_id))
            self.backup(persona_id, "repair")
            self._put(persona_id, self.fresh())
            return ("The save was damaged and there was no good backup, so "
                    "the profile starts over. The damaged file is kept in "
                    "the backup folder." + self._after(persona_id))
        career = from_dict(to_dict(career))
        fixed = self._problems(career)
        if not fixed:
            return "The profile is fine, nothing was changed."
        self.backup(persona_id, "repair")
        self._put(persona_id, career)
        return f"Repaired: {', '.join(fixed)}." + self._after(persona_id)

    def _problems(self, career: Career) -> list:
        """Fix a career in place, naming each thing that was wrong."""
        fixed = []
        rank = min(max(career.rank, 1), TOP_RANK)
        if rank != career.rank:
            career.rank = rank
            fixed.append("level out of range")
        if career.experience < 0:
            career.experience = 0
            fixed.append("negative experience")
        if not 1 <= career.acknowledged_rank <= career.rank:
            career.acknowledged_rank = career.rank
            fixed.append("last promotion did not match")
        good = [entry for entry in career.rank_ups
                if 1 <= entry[0] < entry[1] <= career.rank]
        if len(good) != len(career.rank_ups):
            career.rank_ups = good
            fixed.append("wrong promotions")
        known = set(self.known_items())
        items = [item for item in dict.fromkeys(career.owned_items)
                 if isinstance(item, str) and (not known or item in known)]
        if len(items) != len(career.owned_items):
            odd = len(career.owned_items) - len(items)
            fixed.append(f"{odd} repeated or unknown items")
            career.owned_items = items
        below = [name for name, value in career.wallet.items() if value < 0]
        if below:
            career.wallet.update(dict.fromkeys(below, 0))
            fixed.append("negative balance")
        held = {entry.name for entry in career.licenses}
        missing = [entry for entry in self.fresh().licenses
                   if entry.name not in held]
        if missing:
            career.licenses += missing
            fixed.append("missing game licence")
        empty = [key for key, kit in career.loadouts.items()
                 if any(not isinstance(slot.item_id, str)
                        for slot in kit.slots())]
        for key in empty:
            del career.loadouts[key]
        if empty:
            fixed.append("damaged loadouts")
        return fixed
