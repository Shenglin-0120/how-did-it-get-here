"""Read the small NBT metadata files that identify a vanilla starting world."""

import gzip
import struct
from io import BytesIO
from pathlib import Path


def _nbt(path: Path) -> dict:
    with gzip.open(path, "rb") as source:
        data = source.read(8 * 1024**2 + 1)
    if len(data) > 8 * 1024**2:
        raise ValueError(f"Oversized world metadata: {path.name}")
    stream = BytesIO(data)

    def number(fmt):
        return struct.unpack(">" + fmt, stream.read(struct.calcsize(">" + fmt)))[0]

    def string():
        return stream.read(number("H")).decode("utf-8")

    def tag(kind):
        if 1 <= kind <= 6:
            return number("bhiqfd"[kind - 1])
        if kind == 8:
            return string()
        if kind == 10:
            obj = {}
            while child := number("B"):
                name = string()
                if name in obj:
                    raise ValueError("Duplicate NBT key")
                obj[name] = tag(child)
            return obj
        if kind in (7, 9, 11, 12):
            child = number("B") if kind == 9 else {7: 1, 11: 3, 12: 4}[kind]
            count = number("i")
            if not 0 <= count <= 1_000_000:
                raise ValueError("Invalid NBT array length")
            return [tag(child) for _ in range(count)]
        raise ValueError(f"Unsupported NBT tag {kind}")

    if number("B") != 10:
        raise ValueError("Expected an NBT compound")
    string()
    result = tag(10)
    if stream.read(1):
        raise ValueError("Unexpected trailing NBT bytes")
    return result


def check_world(
    world: Path, seed: str, *, difficulty="easy", keep_inventory=False, reduced_debug_info=False
) -> None:
    """Check the saved state itself, independent of template names or sidecar files."""
    level = _nbt(world / "level.dat")["Data"]
    data = world / "data/minecraft"
    rules = _nbt(data / "game_rules.dat")["data"]
    generation = _nbt(data / "world_gen_settings.dat")["data"]
    if (
        level["Version"]["Name"] != "26.4.1"
        or level["difficulty_settings"]["difficulty"] != difficulty
        or level["GameType"] != 0
        or level["allowCommands"]
        or str(generation["seed"]) != seed
        or rules["minecraft:respawn_radius"] != 0
        or rules["minecraft:keep_inventory"] != keep_inventory
        or rules["minecraft:reduced_debug_info"] != reduced_debug_info
    ):
        raise ValueError("Loaded world differs from the requested seed or survival settings")
