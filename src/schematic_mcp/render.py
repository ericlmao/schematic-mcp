"""Headless schematic previews. Flat material colors and approximate side profiles."""

import hashlib
import io
from typing import Literal

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

from .blocks import air
from .elevations import elevation

View = Literal["top", "north", "south", "east", "west", "isometric", "inspection"]
COLORS = {
    "snow": "edf7ff",
    "ice": "86b8fa",
    "water": "3379c8",
    "lava": "fa6924",
    "glass": "adced4",
    "leaves": "48813c",
    "grass": "70a249",
    "moss": "588638",
    "vine": "4e8230",
    "dark_oak": "52381e",
    "spruce": "805f38",
    "oak": "b99058",
    "birch": "ded09a",
    "cherry": "efbaba",
    "acacia": "bb633d",
    "jungle": "b98158",
    "mangrove": "803932",
    "bamboo": "c4b447",
    "warped": "328782",
    "crimson": "843558",
    "oxidized": "5dafa0",
    "weathered": "73997b",
    "copper": "bf714e",
    "deepslate": "494954",
    "blackstone": "312e39",
    "obsidian": "241c34",
    "sand": "e5d7a2",
    "nether_brick": "4b252d",
    "stone_brick": "8c8b85",
    "brick": "a95946",
    "granite": "aa7463",
    "quartz": "f0ece3",
    "diorite": "c6c5c1",
    "cobblestone": "747678",
    "stone": "919295",
    "dirt": "876144",
    "path": "b99b59",
    "gold": "f6ce3b",
    "iron": "b8b9b7",
    "diamond": "55dfd1",
    "emerald": "26b670",
    "lantern": "ffc65a",
    "torch": "fdaf47",
    "light_gray": "a6a7a4",
    "light_blue": "51afe3",
    "white": "e4e6e7",
    "orange": "de7625",
    "magenta": "b34db6",
    "yellow": "e9be24",
    "lime": "72bf29",
    "pink": "ed90ad",
    "gray": "50545a",
    "cyan": "22898d",
    "purple": "8043ae",
    "blue": "40479a",
    "brown": "784d34",
    "green": "577125",
    "red": "b0322a",
    "black": "252529",
}


def color(state):
    name = state.split(":")[-1].partition("[")[0]
    for token, value in COLORS.items():
        if token in name:
            rgb = ImageColor.getrgb("#" + value)
            if name.endswith(("_log", "_wood")):
                return [int(v * 0.7) for v in rgb]
            return rgb
    return [80 + b // 2 for b in hashlib.sha256(name.encode()).digest()[:3]]


def orthographic(blocks, palette, view, resolution):
    # First dimension points away from the camera. North is up on a map.
    rays = {
        "top": blocks[::-1],
        "south": blocks[::-1, ::-1, :].transpose(1, 0, 2),
        "north": blocks[::-1, :, ::-1].transpose(1, 0, 2),
        "east": blocks[::-1, ::-1, ::-1].transpose(2, 0, 1),
        "west": blocks[::-1].transpose(2, 0, 1),
    }[view]
    # Limit depth and lighting buffers even for a very wide, flat schematic.
    rows, cols = rays.shape[1:]
    scale = (resolution - 16) / max(rows, cols)
    if scale < 1:

        def centers(n):
            count = max(1, round(n * scale))
            return ((np.arange(count) + 0.5) * n / count).astype(int)

        rays = rays[:, centers(rows)[:, None], centers(cols)]
    samples = 1 if view == "top" else max(1, min(16, int(scale)))
    if samples > 1:
        ids, depth = elevation(rays, palette, view, samples)
    else:
        solid = ~air(palette)[rays]
        depth = solid.argmax(axis=0)
        ids = np.take_along_axis(rays, depth[None], axis=0)[0].astype(np.int32)
        ids[~solid.any(axis=0)] = -1
    # Relief shading on the top and left edges of changes in depth.
    light = np.ones(ids.shape, np.float32)
    for axis in (0, 1):
        step = np.diff(depth, axis=axis, prepend=depth.take([0], axis=axis))
        light -= np.sign(step) * 0.09
    return ids, light, samples


def isometric(blocks, is_air, resolution):
    # Project along (1,1,1). The integer grid (x-y,z-y) stores the closest
    # solid voxel per diagonal. Each projected square splits into two triangles;
    # a ray can hit one of three faces, ordered by height then face distance.
    h, d, w = blocks.shape
    if (w + h) * (d + h) > 16_000_000:
        raise ValueError("Isometric projection too large. Select a smaller region.")
    depth = np.full((d + h, w + h), -1, np.int32)
    grid = np.zeros_like(depth, dtype=np.uint16)
    for y, layer in enumerate(blocks):
        base = h - 1 - y
        area = np.s_[base : base + d, base : base + w]
        mask = ~is_air[layer]
        depth[area][mask] = y
        grid[area][mask] = layer[mask]

    width, height = (w + d) * np.sqrt(3), w + d + 2 * h
    scale = (resolution - 16) / max(width, height)
    sy, sx = np.ogrid[: max(1, round(height * scale)), : max(1, round(width * scale))]
    a = (sx + 0.5) / scale / np.sqrt(3) - d
    b = (sy + 0.5) / scale - 2 * h
    u, v = (b + a) / 2 + h - 1, (b - a) / 2 + h - 1
    i, j = np.floor(u).astype(np.int32), np.floor(v).astype(np.int32)
    right = u - i > v - j
    best = np.full(i.shape, -1, np.int32)
    ids = np.full_like(best, -1)
    light = np.ones_like(best, dtype=np.float32)
    for col, row, shade in (
        (i, j, np.where(right, 0.70, 0.86)),
        (i + right, j + ~right, np.where(right, 0.86, 0.70)),
        (i + 1, j + 1, 1.06),
    ):
        valid = (col >= 0) & (row >= 0) & (col < w + h) & (row < d + h)
        row = row.clip(0, d + h - 1)
        col = col.clip(0, w + h - 1)
        y = depth[row, col]
        closer = valid & (y >= 0) & (y >= best)
        best[closer] = y[closer]
        ids[closer] = grid[row[closer], col[closer]]
        np.copyto(light, shade, where=closer)
    return ids, light


def single_view(s, area, view, resolution):
    blocks = s.blocks[area]
    if view == "isometric":
        ids, light = isometric(blocks, air(s.palette), resolution)
    else:
        ids, light, samples = orthographic(blocks, s.palette, view, resolution)
    colors = np.array([color(state) for state in s.palette], np.uint8)
    rgb = (colors[ids] * light[:, :, None]).clip(0, 255).astype(np.uint8)
    rgb[ids < 0] = (27, 35, 45)
    image = Image.fromarray(rgb)
    if view != "isometric":
        grid_size = image.width // samples, image.height // samples
        scale = (resolution - 16) / max(grid_size)
        image = image.resize(
            tuple(max(1, round(n * scale)) for n in grid_size), Image.Resampling.NEAREST
        )
    canvas = Image.new("RGB", (image.width + 16, image.height + 16), (27, 35, 45))
    canvas.paste(image, (8, 8))
    return canvas


def inspection(s, area, resolution):
    """Opposite elevations, plan and overview of exactly the same inclusive box."""
    background = (27, 35, 45)
    canvas = Image.new("RGB", (resolution, resolution), background)
    ink = ImageDraw.Draw(canvas)
    w, h = resolution // 2, resolution // 3
    label = max(7, min(17, h // 9))
    font = ImageFont.load_default(size=label)
    for i, view in enumerate(("north", "south", "west", "east", "top", "isometric")):
        x, y = (i % 2) * w, (i // 2) * h
        pic = single_view(s, area, view, w)
        pic.thumbnail((w, h - label - 4), Image.Resampling.NEAREST)
        canvas.paste(
            pic, (x + (w - pic.width) // 2, y + label + 2 + (h - label - 2 - pic.height) // 2)
        )
        ink.text(
            (x + w // 2, y + label // 2 + 2),
            view.title(),
            fill=(219, 232, 240),
            anchor="mm",
            font=font,
        )
    ink.line((w, 0, w, resolution), fill=(69, 84, 99))
    for y in (h, h * 2):
        ink.line((0, y, resolution, y), fill=(69, 84, 99))
    return canvas


def render(s, area, view, resolution):
    image = (
        inspection(s, area, resolution)
        if view == "inspection"
        else single_view(s, area, view, resolution)
    )
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()
