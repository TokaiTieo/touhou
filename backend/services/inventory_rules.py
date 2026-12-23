"""One occupied row per stack. Quantity never consumes extra slots."""

from backend.utils.numbers import safe_int


def slot_limit(inventory):
    return max(0, safe_int(inventory.get("capacity"), 30))


def is_keepsake_item(item):
    """Commemorative keepsakes are stored in the backpack without occupying regular slots."""
    return isinstance(item, dict) and (
        str(item.get("category") or "").strip() == "纪念信物"
        or bool(item.get("keepsake_id"))
    )


def used_slots(inventory):
    items = (inventory or {}).get("items", []) or []
    return sum(1 for item in items if not is_keepsake_item(item))


def has_free_slot(character, *, released=0):
    """Check a new stack after any known input stacks have been consumed."""
    inventory = character.get("inventory_state") or {}
    return bool(character.get("gm_mode")) or used_slots(inventory) - released < slot_limit(inventory)

