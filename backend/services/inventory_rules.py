"""One occupied row per stack. Quantity never consumes extra slots."""

from backend.utils.numbers import safe_int


def slot_limit(inventory):
    return max(0, safe_int(inventory.get("capacity"), 30))


def has_free_slot(character, *, released=0):
    """Check a new stack after any known input stacks have been consumed."""
    inventory = character.get("inventory_state") or {}
    return bool(character.get("gm_mode")) or len(inventory.get("items", [])) - released < slot_limit(inventory)
