"""The illustrated gazetteer is a view of the landscape, never a second collection file."""

from backend.services.press.rules import NUMBERS
from backend.services.waymarks import ledger, marks
from backend.services.waymarks.places import ALBUM, APPROACHES, EDITION, TRAIL

BOOKS = {
    "lamp": ("lantern", "借一盏明天", "把一盏灯送到故事的尽头。"),
    "card": ("outings", "同游手帖", "结伴出行，听过后话，再把第一张寄景拼好。"),
    "song": ("soundwalk", "采音帖", "收齐五区的声音，回到出发地合奏。"),
    "thread": ("kites", "纸鸢会", "带上线轴，把线交到收线人手里。"),
}


def past(character, landscape, book):
    """Earlier impressions can be read. Only accepted errands stay actionable."""
    earlier = {}
    for mark in marks.earlier(character, landscape):
        earlier.setdefault(mark.id, mark)
    for ref in book:
        old = ledger.KNOWN[ref]
        active = landscape.get(old.scene)
        if active and active.id != ref:
            earlier.setdefault(ref, old)
    result = {}
    for place in earlier.values():
        result.setdefault(place.scene, []).append(place.sign())
    return result


def pages(landscape, history=None):
    """Give unearned sites only their name and a lead, never an outcome or guest."""
    groups = []
    for title, sites in (("初见", TRAIL), ("旧游", ALBUM), ("报上人间", EDITION)):
        items = []
        for key, site in sites.items():
            place = landscape.get(site.scene)
            row = {"scene": site.scene}
            if place:
                row["id"] = place.id
                if history and site.scene in history:
                    row["past"] = history[site.scene]
            elif key in TRAIL:
                row["from"] = list(APPROACHES[key])
            elif key in BOOKS:
                row["panel"], row["book"], row["hint"] = BOOKS[key]
            else:
                row.update(panel="press", book="明日勘误", hint=f"在第 {NUMBERS[key] + 1} 期落印。可从已刊出的报纸回来。")
            items.append(row)
        groups.append({"title": title, "items": items})
    return groups
