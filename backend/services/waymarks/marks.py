"""Read places from canonical books, even on a pre-feature save. No writes on preview."""

from typing import NamedTuple

from backend.services.lantern import story, tale
from backend.services.outings import rules as walks
from backend.services.outings.postcards import CARDS
from backend.services.press import rules as press
from backend.services.press.editions import ISSUES
from backend.services.soundwalk import game
from backend.services.soundwalk.score import FINALES
from backend.services.waymarks.places import APPROACHES, SITES, TRAIL


class Mark(NamedTuple):
    key: str
    face: int
    source: str
    pair: tuple = ()

    @property
    def id(self):
        return f"{self.key}.{self.face}"

    @property
    def scene(self):
        return SITES[self.key].scene

    @property
    def view(self):
        return SITES[self.key].faces[self.face]

    def brief(self):
        return {"id": self.id, "scene": self.scene, "title": self.view.title,
                "direction": "both" if self.pair else self.view.direction}

    def sign(self):
        return {**self.brief(), "detail": self.view.detail, "source": self.source}


def current_editions(archive):
    # Both the press and the road book use the last cycle, even on a reordered import.
    latest = {}
    for page in archive:
        key = page["key"]
        if key not in latest or latest[key]["cycle"] < page["cycle"]:
            latest[key] = page
    return latest


def _printed(page):
    key, pick = page["key"], page["decision"]
    issue = ISSUES[key]
    return Mark(key, pick, f"《{issue.headline}》 · {issue.decisions[pick].label}")


def _editions(character, _):
    for page in current_editions(press.read(character)["archive"]).values():
        yield _printed(page)


def _lit(ending):
    return Mark("lamp", ("home", "name", "relay").index(ending), "灯路 · " + tale.ENDINGS[ending].title)


def _lamps(_, state):
    story.validate(state)
    if state["endings"]:
        ending = state["ending"] or state["endings"][-1]
        yield _lit(ending)


def _cards(_, state):
    walks.validate(state)
    done = [(p["postcard"]["at"], k, p["answer"]) for k, p in state["pages"].items() if "postcard" in p]
    if done:
        _, key, pick = min(done)
        yield Mark("card", pick, "第一张寄景 · " + CARDS[key][pick].title)


def _concert(kind):
    return Mark("song", ("out", "in", "ten").index(kind), "合奏 · " + FINALES[kind][0])


def _songs(_, state):
    game.validate(state)
    shows = state["shows"]
    if shows:
        # The first ensemble founds the site. The ten-voice finale transforms it again.
        kind = "ten" if "ten" in shows else next(iter(shows))
        yield _concert(kind)


def _threads(character, _):
    from backend.services.kites.album import TAILS, read

    handed = {TAILS[k][1] for k, item in read(character).items() if item.get("received")}
    if handed:
        face = 2 if len(handed) == 2 else (0 if "duel" in handed else 1)
        yield Mark("thread", face, "纸鸢会 · " + ("过招后传线", "谈和后传线", "两种线都有人接")[face])


_SOURCES = (("press", _editions), ("lantern_trail", _lamps), ("outings", _cards),
            ("soundwalk", _songs), ("kites", _threads))
_TRAIL_KEYS = {site.scene: key for key, site in TRAIL.items()}


def _found(character):
    world = character.get("world_state")
    return world.get("first_paths", {}) if isinstance(world, dict) else {}


def _approach(key, face):
    return Mark(key, face, "初见 · 从" + APPROACHES[key][face] + "来")


def projected_discovery(character, origin, target):
    key = _TRAIL_KEYS.get(target)
    if not key or origin not in APPROACHES[key]:
        return None
    found = _found(character)
    if isinstance(found, dict) and key not in found:
        return _approach(key, APPROACHES[key].index(origin))
    return None


def discover(character, origin, target):
    """The first journey establishes a custom, starting with the *next* trip."""
    mark = projected_discovery(character, origin, target)
    if mark:
        world = character.setdefault("world_state", {})
        if not isinstance(world, dict):
            return None
        world.setdefault("first_paths", {})[mark.key] = mark.face
    return mark


def places(character, book=None):
    """Index once per map; a damaged optional book cannot block travel or erase other places."""
    result = {}
    life = character.get("life_state")
    if isinstance(life, dict):
        for field, project in _SOURCES:
            if field not in life:
                continue
            try:
                items = list(project(character, life[field]))
            except (ValueError, KeyError, TypeError, IndexError, OverflowError):
                continue
            result.update((item.scene, item) for item in items)
    found = _found(character)
    if isinstance(found, dict):
        for key, site in TRAIL.items():
            face = found.get(key)
            if type(face) is int and face in (0, 1):
                result[site.scene] = _approach(key, face)
    from backend.services.waymarks import signposts
    pairs = signposts.raised(character, book)
    for scene, mark in result.items():
        if mark.key in pairs:
            result[scene] = mark._replace(pair=pairs[mark.key])
    return result


def earlier(character, landscape):
    """Read only sources already validated for this map, newest evidence first."""
    active = {place.key: place for place in landscape.values()}
    life = character.get("life_state") or {}
    if active.keys() & ISSUES.keys():
        for page in sorted(life["press"]["archive"], key=lambda p: -p["cycle"]):
            old = _printed(page)
            if old.face != active[old.key].face:
                yield old._replace(source=f"第 {page['cycle']} 周目 · {old.source}")
    if "lamp" in active:
        for ending in reversed(life["lantern_trail"]["endings"]):
            old = _lit(ending)
            if old.face != active["lamp"].face:
                yield old
    if "song" in active and active["song"].face == 2:
        # The second concert is not a third landscape. Only the first
        # performance founded a site, until replaced by the encore.
        kind = next(iter(life["soundwalk"]["shows"]))
        if kind != "ten":
            yield _concert(kind)
    # The kite album stores where a parcel arrived but not the delivery
    # order. Only an accepted road can prove which old sight really existed.


def way_help(marks, origin, target):
    """One courtesy per journey. The destination takes precedence."""
    for scene, direction in ((target, "arrive"), (origin, "leave")):
        site = marks.get(scene)
        if site and (site.pair or site.view.direction == direction):
            return site.view.title
    return ""
