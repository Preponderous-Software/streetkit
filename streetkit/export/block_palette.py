"""The blocks a voxel export uses, in one table. Another game's palette is one more BlockPalette value.

Colours are sRGB and pick the block whose colour is nearest; the roles (road, glass, log) are single blocks."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

RGB = tuple[int, int, int]
AIR = "minecraft:air"


@dataclass(frozen=True)
class BlockPalette:
    ground: tuple[tuple[RGB, str], ...]       # the ground paint's colours: grass, bare ground, sand, water
    topsoil: dict[str, str]                   # the block under a surface block; any surface not listed gets `default_topsoil`
    default_topsoil: str
    deep: str                                 # the fill under the topsoil
    road: str
    path: str
    walls: tuple[tuple[RGB, str], ...]
    roofs: tuple[tuple[RGB, str], ...]
    glass: str
    interior: str                             # fills the inside of a building; it is never seen
    log: str
    leaves: tuple[tuple[RGB, str], ...]

    def names(self) -> tuple[str, ...]:
        """Every block the palette can place; air is first, so a block's index is stable and 0 is empty."""
        used = [AIR]
        tables = (self.ground, self.walls, self.roofs, self.leaves)
        singles = [self.default_topsoil, self.deep, self.road, self.path, self.glass, self.interior, self.log,
                   *self.topsoil.values()]
        for name in [name for table in tables for _, name in table] + singles:
            if name not in used:
                used.append(name)
        return tuple(used)

    def ids(self) -> dict[str, int]:
        return {name: i for i, name in enumerate(self.names())}


VANILLA = BlockPalette(
    ground=(
        ((112, 140, 80), "minecraft:grass_block"),
        ((96, 130, 64), "minecraft:grass_block"),
        ((128, 128, 128), "minecraft:andesite"),
        ((150, 120, 80), "minecraft:dirt_path"),
        ((120, 90, 60), "minecraft:coarse_dirt"),
        ((210, 190, 140), "minecraft:sand"),
        ((60, 90, 160), "minecraft:water"),
    ),
    topsoil={"minecraft:water": "minecraft:sand", "minecraft:sand": "minecraft:sand"},
    default_topsoil="minecraft:dirt",
    deep="minecraft:stone",
    road="minecraft:gray_concrete",
    path="minecraft:smooth_stone",
    walls=(
        ((150, 97, 83), "minecraft:bricks"),
        ((122, 121, 122), "minecraft:stone_bricks"),
        ((209, 177, 161), "minecraft:white_terracotta"),
        ((220, 208, 160), "minecraft:smooth_sandstone"),
        ((196, 168, 128), "minecraft:sandstone"),
        ((234, 230, 220), "minecraft:calcite"),
        ((158, 158, 158), "minecraft:smooth_stone"),
        ((162, 130, 78), "minecraft:oak_planks"),
        ((125, 125, 115), "minecraft:light_gray_concrete"),
        ((70, 70, 70), "minecraft:gray_concrete"),
    ),
    roofs=(
        ((143, 61, 46), "minecraft:red_terracotta"),
        ((77, 51, 35), "minecraft:brown_terracotta"),
        ((54, 54, 55), "minecraft:deepslate_tiles"),
        ((125, 125, 125), "minecraft:stone"),
        ((66, 43, 20), "minecraft:dark_oak_planks"),
        ((125, 125, 115), "minecraft:light_gray_concrete"),
        ((158, 158, 158), "minecraft:smooth_stone"),
        ((214, 210, 200), "minecraft:calcite"),
    ),
    glass="minecraft:light_blue_stained_glass",
    interior="minecraft:stone",
    log="minecraft:oak_log",
    leaves=(
        ((73, 111, 43), "minecraft:oak_leaves[persistent=true]"),
        ((61, 100, 61), "minecraft:spruce_leaves[persistent=true]"),
        ((128, 167, 85), "minecraft:birch_leaves[persistent=true]"),
        ((50, 80, 30), "minecraft:dark_oak_leaves[persistent=true]"),
    ),
)


def nearest_block(table: tuple[tuple[RGB, str], ...], colours: np.ndarray) -> list[str]:
    """The block of the nearest table colour for each (n, 3) sRGB colour."""
    anchors = np.array([rgb for rgb, _ in table], np.float32)
    distance = ((colours.astype(np.float32)[:, None, :] - anchors[None]) ** 2).sum(axis=-1)
    return [table[i][1] for i in distance.argmin(axis=1)]
