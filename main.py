#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deny Everything: The Cat on the Keyboard
========================================

A single-frame, magazine-style comic illustration, drawn 100% procedurally with
Pillow.  It answers a bounty brief: a cat has been caught sitting on a keyboard,
and its face is doing everything it can to deny it while one paw is still
pressed down on the keys.

Run:
    python main.py

Produces:
    entry.png            (1024 x 1024, next to this file)
    /output/entry.png    (also written if that directory is writable)

No AI image generation, no external bitmaps.  Only geometry, gradients,
procedural noise and system fonts.

Author: cafor01
License: MIT
"""

from __future__ import annotations

import math
import os
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

# --------------------------------------------------------------------------
# Global render settings
# --------------------------------------------------------------------------

BASE = 1024          # final output size
SS = 2               # supersampling factor -> draw at 2048, downsample at end
S = BASE * SS

RNG = random.Random(20240117)
NP_RNG = np.random.default_rng(20240117)


# --------------------------------------------------------------------------
# Small math helpers
# --------------------------------------------------------------------------

def lerp(a, b, t):
    return a + (b - a) * t


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def smoothstep(t):
    t = clamp(t)
    return t * t * (3.0 - 2.0 * t)


def catmull_rom_closed(points, samples=18):
    """Closed Catmull-Rom spline through the given control points."""
    n = len(points)
    out = []
    for i in range(n):
        p0 = points[(i - 1) % n]
        p1 = points[i]
        p2 = points[(i + 1) % n]
        p3 = points[(i + 2) % n]
        for j in range(samples):
            t = j / float(samples)
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t
                       + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t
                       + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    return out


def catmull_rom_open(points, samples=16):
    n = len(points)
    pts = [points[0]] + list(points) + [points[-1]]
    out = []
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
        for j in range(samples):
            t = j / float(samples)
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t
                       + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t
                       + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append(points[-1])
    return out


def offset_polyline(pts, dist):
    """Offset an open polyline sideways by `dist` (positive = right of travel)."""
    out = []
    n = len(pts)
    for i in range(n):
        if i == 0:
            dx = pts[1][0] - pts[0][0]
            dy = pts[1][1] - pts[0][1]
        elif i == n - 1:
            dx = pts[-1][0] - pts[-2][0]
            dy = pts[-1][1] - pts[-2][1]
        else:
            dx = pts[i + 1][0] - pts[i - 1][0]
            dy = pts[i + 1][1] - pts[i - 1][1]
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        out.append((pts[i][0] + nx * dist, pts[i][1] + ny * dist))
    return out


def fringe(pen, poly, n, lmin, lmax, color_lit, color_dark, seed=1, w0=8.0,
           split_x=None):
    """Draw soft, curved fur wisps just outside a closed silhouette."""
    rnd = random.Random(seed)
    cx = sum(p[0] for p in poly) / len(poly)
    cy = sum(p[1] for p in poly) / len(poly)
    sx = split_x if split_x is not None else cx
    m = len(poly)
    for i in range(n):
        idx = int(i * m / n) % m
        x, y = poly[idx]
        dx, dy = x - cx, y - cy
        ln = math.hypot(dx, dy) or 1.0
        ux, uy = dx / ln, dy / ln
        L = rnd.uniform(lmin, lmax)
        w = w0 * rnd.uniform(0.5, 1.2)
        px, py = -uy, ux
        bend = rnd.uniform(-0.35, 0.35) * L
        mid = (x + ux * L * 0.55 + px * bend, y + uy * L * 0.55 + py * bend)
        tip = (x + ux * L + rnd.uniform(-3, 3), y + uy * L + rnd.uniform(-3, 3))
        pts = catmull_rom_open([(x, y), mid, tip], 6)
        col = color_lit if x > sx else color_dark
        pen.poly(taper_polygon(pts, w * 2.0, 0.6), fill=col)


def ellipse_pts(cx, cy, rx, ry, ang_deg=0.0, n=44):
    """Points of a rotated ellipse, for drawing pads that are not perfectly flat."""
    ca = math.cos(math.radians(ang_deg))
    sa = math.sin(math.radians(ang_deg))
    out = []
    for i in range(n):
        t = math.tau * i / n
        x, y = math.cos(t) * rx, math.sin(t) * ry
        out.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    return out


def limb_polygon(centerline, radii, samples=14):
    """Build a smooth tapered limb outline around a centre line."""
    pts = catmull_rom_open(centerline, samples)
    n = len(pts)
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        t = i / (n - 1)
        f = t * (len(radii) - 1)
        i0 = int(min(len(radii) - 2, math.floor(f)))
        r = lerp(radii[i0], radii[i0 + 1], f - i0)
        if i == 0:
            dx, dy = pts[1][0] - x, pts[1][1] - y
        elif i == n - 1:
            dx, dy = x - pts[-2][0], y - pts[-2][1]
        else:
            dx, dy = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        left.append((x + nx * r, y + ny * r))
        right.append((x - nx * r, y - ny * r))
    return left + right[::-1]


def taper_polygon(pts, w_start, w_end):
    """Build a filled polygon that tapers along a polyline."""
    n = len(pts)
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        t = i / max(1, n - 1)
        w = lerp(w_start, w_end, t) * 0.5
        if i == 0:
            dx, dy = pts[1][0] - x, pts[1][1] - y
        elif i == n - 1:
            dx, dy = x - pts[-2][0], y - pts[-2][1]
        else:
            dx, dy = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        left.append((x + nx * w, y + ny * w))
        right.append((x - nx * w, y - ny * w))
    return left + right[::-1]


# --------------------------------------------------------------------------
# Pen: a thin wrapper so all coordinates can be authored in 1024-space
# --------------------------------------------------------------------------

class Pen:
    def __init__(self, img: Image.Image, ss: int = SS):
        self.img = img
        self.ss = ss
        self.d = ImageDraw.Draw(img)

    def _pts(self, pts):
        return [(x * self.ss, y * self.ss) for (x, y) in pts]

    def poly(self, pts, fill=None, outline=None, width=0.0):
        p = self._pts(pts)
        if fill is not None:
            self.d.polygon(p, fill=fill)
        if outline is not None and width > 0:
            self.d.line(p + [p[0]], fill=outline, width=max(1, int(round(width * self.ss))), joint="curve")

    def line(self, pts, fill=None, width=1.0):
        p = self._pts(pts)
        self.d.line(p, fill=fill, width=max(1, int(round(width * self.ss))), joint="curve")

    def ell(self, box, fill=None, outline=None, width=0.0):
        b = [v * self.ss for v in box]
        self.d.ellipse(b, fill=fill, outline=outline, width=max(1, int(round(width * self.ss))) if outline else 0)

    def rrect(self, box, radius, fill=None, outline=None, width=0.0):
        b = [v * self.ss for v in box]
        self.d.rounded_rectangle(b, radius=radius * self.ss, fill=fill,
                                 outline=outline,
                                 width=max(1, int(round(width * self.ss))) if outline else 0)

    def text(self, xy, s, font, fill, anchor="mm", stroke_width=0.0, stroke_fill=None):
        self.d.text((xy[0] * self.ss, xy[1] * self.ss), s, font=font, fill=fill,
                    anchor=anchor, stroke_width=int(round(stroke_width * self.ss)),
                    stroke_fill=stroke_fill)

    def rect(self, box, fill=None, outline=None, width=0.0, radius=0.0):
        b = [v * self.ss for v in box]
        if radius > 0:
            self.d.rounded_rectangle(b, radius=radius * self.ss, fill=fill,
                                     outline=outline,
                                     width=max(1, int(round(width * self.ss))) if outline else 0)
        else:
            self.d.rectangle(b, fill=fill, outline=outline,
                             width=max(1, int(round(width * self.ss))) if outline else 0)


# --------------------------------------------------------------------------
# Built-in 5x7 bitmap font - no font files, identical on every platform
# --------------------------------------------------------------------------

FONT5x7 = {
    "0": [".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["#####", "...#.", "..#..", "...#.", "....#", "#...#", ".###."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": ["..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".####"],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": [".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "J": ["..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    "=": [".....", ".....", "#####", ".....", "#####", ".....", "....."],
    "[": [".###.", ".#...", ".#...", ".#...", ".#...", ".#...", ".###."],
    "]": [".###.", "...#.", "...#.", "...#.", "...#.", "...#.", ".###."],
    ";": [".....", "..#..", "..#..", ".....", "..#..", "..#..", ".#..."],
    "'": ["..#..", "..#..", ".....", ".....", ".....", ".....", "....."],
    ",": [".....", ".....", ".....", ".....", "..#..", "..#..", ".#..."],
    ".": [".....", ".....", ".....", ".....", ".....", ".##..", ".##.."],
    "/": ["....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#...."],
    " ": [".....", ".....", ".....", ".....", ".....", ".....", "....."],
}


def bitmap_text_width(s, cell_h, tracking=1.1):
    scale = cell_h / 7.0
    return max(0.0, len(s) * (5 * scale + tracking * scale) - tracking * scale)


def draw_bitmap_text(pen, x_left, y_top, s, cell_h, color, tracking=1.1,
                     align="left"):
    """Draw text from the built-in 5x7 bitmap font. No font files required."""
    scale = cell_h / 7.0
    step = 5 * scale + tracking * scale
    if align == "center":
        x_left -= bitmap_text_width(s, cell_h, tracking) * 0.5
    cx = x_left
    for ch in s.upper():
        pat = FONT5x7.get(ch)
        if pat is None:
            cx += step
            continue
        for ry, row in enumerate(pat):
            rx = 0
            while rx < 5:
                if row[rx] == "#":
                    rx2 = rx
                    while rx2 < 5 and row[rx2] == "#":
                        rx2 += 1
                    pen.rect((cx + rx * scale, y_top + ry * scale,
                              cx + rx2 * scale - 0.4, y_top + (ry + 1) * scale - 0.4),
                             fill=color)
                    rx = rx2
                else:
                    rx += 1
        cx += step
    return cx - x_left


def draw_gibberish(pen, x0, y0, x1, y1, rnd, palette, line_h=25.0):
    """Font-free fake code: lines of bright strokes that read as typed junk."""
    y = y0
    while y + line_h < y1:
        base = y + line_h * 0.76
        col = palette[rnd.randrange(len(palette))]
        x = x0 + rnd.choice([0, 0, 0, 10, 20, 30, 42])
        while x < x1 - 12:
            r = rnd.random()
            if r < 0.09:                                   # gap
                x += rnd.uniform(9, 24)
            elif r < 0.20:                                 # tall stroke: l | i
                h = rnd.uniform(15, 19)
                w = rnd.uniform(3.0, 4.4)
                pen.rect((x, base - h, x + w, base), fill=col, radius=0.8)
                x += w + rnd.uniform(3, 5)
            elif r < 0.28:                                 # bracket [ ]
                w = rnd.uniform(3.0, 4.0)
                h = rnd.uniform(13, 16)
                pen.rect((x, base - h, x + w, base), fill=col, radius=0.6)
                pen.rect((x, base - h, x + w * 3.2, base - h + 3), fill=col, radius=0.6)
                pen.rect((x, base - 3, x + w * 3.2, base), fill=col, radius=0.6)
                x += w * 3.2 + 4
            elif r < 0.36:                                 # dots / colon
                pen.rect((x, base - 4, x + 4, base), fill=col, radius=0.8)
                x += 4 + 3
                if rnd.random() < 0.6:
                    pen.rect((x, base - 4, x + 4, base), fill=col, radius=0.8)
                    x += 4 + 3
            else:                                          # a word of bar glyphs
                n = rnd.randint(2, 5)
                for _ in range(n):
                    w = rnd.uniform(3, 15)
                    top = base - rnd.uniform(5.5, 8.5)
                    pen.rect((x, top, x + w, base), fill=col, radius=0.8)
                    x += w + rnd.uniform(2.5, 4.5)
                x += rnd.uniform(3, 7)
        y += line_h


# --------------------------------------------------------------------------
# Fonts
# --------------------------------------------------------------------------
# This renderer deliberately has NO font dependency. Every glyph - the code
# on the monitor, the keycap legends and the floating "?" - is drawn as
# geometry, so the output is byte-for-byte the same on Windows, macOS and
# Linux regardless of which fonts happen to be installed.

# --------------------------------------------------------------------------
# Numpy <-> PIL and blending
# --------------------------------------------------------------------------

def np_of(img):
    return np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0


def rgb_of(img):
    """Raw RGB channels, ignoring alpha (keeps antialiased edges un-darkened)."""
    return np.asarray(img)[..., :3].astype(np.float32) / 255.0


def img_of(arr):
    return Image.fromarray(np.clip(arr * 255.0 + 0.5, 0, 255).astype(np.uint8), "RGB")


def blur_mask(mask_arr, radius):
    im = Image.fromarray((np.clip(mask_arr, 0, 1) * 255).astype(np.uint8), "L")
    im = im.filter(ImageFilter.GaussianBlur(radius * SS))
    return np.asarray(im, dtype=np.float32) / 255.0


def screen_composite(base: Image.Image, lay: Image.Image, opacity=1.0):
    """Screen-blend an RGBA layer onto an RGBA base (lightens)."""
    b = rgb_of(base)
    l = rgb_of(lay)
    a = (alpha_of(lay) * opacity)[..., None]
    out = 1.0 - (1.0 - b) * (1.0 - l)
    r = b * (1 - a) + out * a
    res = Image.fromarray(np.clip(r * 255, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    res.putalpha(base.split()[-1])
    return res


def halftone_layer(img, mask_arr, pitch=7.0, angle=24.0, strength=0.55,
                   tint=(0.30, 0.15, 0.09)):
    arr = rgb_of(img)
    h = arr.shape[0]
    yy, xx = np.mgrid[0:h, 0:h].astype(np.float32)
    th = math.radians(angle)
    u = xx * math.cos(th) + yy * math.sin(th)
    v = -xx * math.sin(th) + yy * math.cos(th)
    p = max(1.0, pitch * SS)
    dots = (0.5 + 0.5 * np.cos(u * math.tau / p)) * (0.5 + 0.5 * np.cos(v * math.tau / p))
    dots = np.clip((dots - 0.30) / 0.70, 0, 1) ** 1.05
    k = (dots * mask_arr * strength)[..., None]
    arr = arr * (1 - k) + np.array(tint, dtype=np.float32) * k
    out = img_of(np.clip(arr, 0, 1)).convert("RGBA")
    out.putalpha(img.split()[-1])
    return out


def new_layer(color=(0, 0, 0, 0)):
    return Image.new("RGBA", (S, S), color)


def alpha_of(img: Image.Image):
    return np.asarray(img.split()[-1], dtype=np.float32) / 255.0


# --------------------------------------------------------------------------
# 1. Background: warm dark room, sunburst, screen bloom
# --------------------------------------------------------------------------

def build_background():
    """Return a float32 HxWx3 background: a dim, warm room with a poster sunburst."""
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    ny = yy / (S - 1)
    nx = xx / (S - 1)

    top = np.array([0.175, 0.093, 0.062], dtype=np.float32)
    bot = np.array([0.040, 0.022, 0.018], dtype=np.float32)
    t = (ny ** 1.25)[..., None]
    bg = top * (1 - t) + bot * t

    # broad warm bounce from the monitor's side (upper right)
    cx, cy = 0.80 * S, 0.30 * S
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (0.72 * S)
    glow = np.exp(-(d ** 2) * 2.4)[..., None]
    bg += glow * np.array([0.36, 0.20, 0.075], dtype=np.float32)

    # comic sunburst radiating from behind the cat's head
    bx, by = 0.38 * S, 0.40 * S
    ang = np.arctan2(yy - by, xx - bx)
    rays = 0.5 + 0.5 * np.cos(ang * 26.0)
    rays = rays ** 3.0
    rd = np.sqrt((xx - bx) ** 2 + (yy - by) ** 2) / (0.62 * S)
    rays = rays * np.exp(-(rd ** 2) * 1.7)
    bg += (rays[..., None] * np.array([0.20, 0.115, 0.045], dtype=np.float32))

    # faint cool accent in the deep corners for colour separation
    corn = np.zeros((S, S), dtype=np.float32)
    for (px, py) in [(-0.05, 1.05), (0.05, 0.02)]:
        dd = np.sqrt((xx - px * S) ** 2 + (yy - py * S) ** 2) / (0.85 * S)
        corn += np.exp(-(dd ** 2) * 3.0)
    bg += corn[..., None] * np.array([-0.035, -0.012, 0.02], dtype=np.float32)

    # large soft vignette baked into the background
    vd = np.sqrt(((nx - 0.5) * 1.15) ** 2 + ((ny - 0.48) * 1.1) ** 2)
    vig = np.clip(1.0 - (vd ** 2) * 1.05, 0, 1)[..., None]
    bg = bg * (0.30 + 0.70 * vig)

    # gentle film grain
    grain = NP_RNG.normal(0.0, 0.012, (S, S, 1)).astype(np.float32)
    bg = bg + grain

    return np.clip(bg, 0, 1)


# --------------------------------------------------------------------------
# 2. Monitor with glowing screen and gibberish text
# --------------------------------------------------------------------------


def draw_monitor():
    """Draw the angled monitor on its own layer and return it (full canvas size)."""
    mon_w, mon_h = 628, 470
    layer = Image.new("RGBA", (mon_w * SS, mon_h * SS), (0, 0, 0, 0))
    pen = Pen(layer)

    # --- bezel ------------------------------------------------------------
    pen.rrect((0, 0, mon_w, mon_h), radius=26, fill=(36, 26, 24, 255))
    # bezel inner shading
    pen.rrect((3, 3, mon_w - 3, mon_h - 3), radius=24,
              outline=(96, 70, 58, 255), width=2.4)
    pen.rrect((1, 1, mon_w - 1, mon_h - 1), radius=26,
              outline=(18, 11, 10, 255), width=2.0)

    # --- screen -----------------------------------------------------------
    sx0, sy0, sx1, sy1 = 22, 20, mon_w - 22, mon_h - 34
    sw, sh = sx1 - sx0, sy1 - sy0

    # screen gradient: a deep teal-blue panel so the bright text reads clearly
    yy, xx = np.mgrid[0:int(sh * SS), 0:int(sw * SS)].astype(np.float32)
    nx = xx / (sw * SS - 1)
    ny = yy / (sh * SS - 1)
    dx = (nx - 0.46)
    dy = (ny - 0.38)
    d = np.sqrt(dx * dx * 1.0 + dy * dy * 1.25) / 1.05
    hot = np.array([0.135, 0.255, 0.335], dtype=np.float32)
    edge = np.array([0.020, 0.045, 0.080], dtype=np.float32)
    screen = hot * (1 - np.clip(d, 0, 1)[..., None]) + edge * np.clip(d, 0, 1)[..., None]
    # slight vertical falloff, like a real panel viewed off-axis
    screen *= (1.0 - 0.22 * ny[..., None])
    screen_img = Image.fromarray(np.clip(screen * 255, 0, 255).astype(np.uint8), "RGB").convert("RGBA")

    scr_mask = Image.new("L", screen_img.size, 0)
    ImageDraw.Draw(scr_mask).rounded_rectangle(
        [0, 0, screen_img.size[0] - 1, screen_img.size[1] - 1], radius=14 * SS, fill=255)
    layer.paste(screen_img, (int(sx0 * SS), int(sy0 * SS)), scr_mask)

    # --- gibberish text (font-free, so it looks the same on every OS) ------
    text_layer = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    tp = Pen(text_layer)
    palette = [(150, 246, 255, 255), (118, 255, 198, 255), (255, 216, 132, 255),
               (168, 214, 255, 255), (255, 158, 178, 255), (226, 250, 255, 255)]
    draw_gibberish(tp, sx0 + 18, sy0 + 14, sx1 - 14, sy1 - 12,
                   random.Random(77), palette, line_h=25.0)
    # a bright block cursor at the end of the last line
    tp.rect((sx0 + 18 + 4, sy1 - 46, sx0 + 18 + 18, sy1 - 20),
            fill=(226, 250, 255, 245), radius=1.5)

    # clip the text to the screen area
    clip = Image.new("L", layer.size, 0)
    ImageDraw.Draw(clip).rounded_rectangle(
        [sx0 * SS, sy0 * SS, sx1 * SS, sy1 * SS], radius=14 * SS, fill=255)
    text_layer.putalpha(Image.fromarray(
        (np.minimum(alpha_of(text_layer) * 255, np.asarray(clip, dtype=np.float32))).astype(np.uint8), "L"))

    # phosphor glow around the glyphs, then the crisp strokes on top
    glow = text_layer.filter(ImageFilter.GaussianBlur(9 * SS))
    ga = np.clip(alpha_of(glow) * 2.1, 0, 1)
    glow.putalpha(Image.fromarray((ga * 255).astype(np.uint8), "L"))
    layer = screen_composite(layer, glow, 0.95)
    layer = Image.alpha_composite(layer, text_layer)

    # --- scanlines + glare ------------------------------------------------
    pen = Pen(layer)
    for yy_ in range(int(sy0), int(sy1), 3):
        pen.line([(sx0 + 4, yy_), (sx1 - 4, yy_)], fill=(0, 0, 0, 52), width=1.0)

    glare = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glare)
    gd.polygon([(sx0 * SS + 10 * SS, sy1 * SS),
                (sx1 * SS - 90 * SS, sy0 * SS),
                (sx1 * SS - 20 * SS, sy0 * SS),
                (sx0 * SS + 120 * SS, sy1 * SS)],
               fill=(190, 235, 255, 16))
    glare = glare.filter(ImageFilter.GaussianBlur(10 * SS))
    layer = Image.alpha_composite(layer, glare)

    # glass edge highlight
    pen = Pen(layer)
    pen.rrect((sx0, sy0, sx1, sy1), radius=14, outline=(200, 240, 255, 160), width=1.6)

    # --- stand -------------------------------------------------------------
    pen.poly([(mon_w * 0.42, mon_h - 2), (mon_w * 0.58, mon_h - 2),
              (mon_w * 0.64, mon_h + 34), (mon_w * 0.36, mon_h + 34)],
             fill=(30, 21, 19, 255))
    pen.line([(mon_w * 0.36, mon_h + 34), (mon_w * 0.64, mon_h + 34)],
             fill=(78, 56, 46, 255), width=2.0)

    # --- rotate slightly for a hand-placed feel ---------------------------
    rotated = layer.rotate(-4.5, resample=Image.BICUBIC, expand=False,
                           center=(mon_w * SS * 0.5, mon_h * SS * 0.5))
    canvas = new_layer()
    canvas.alpha_composite(rotated, dest=(int(452 * SS), int(38 * SS)))
    return canvas


def add_monitor_bloom(base_rgb):
    """Additive bloom around the screen so it reads as the main light source."""
    bloom = np.zeros((S, S), dtype=np.float32)
    # bright rectangle matching the (rotated) screen
    layer = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(layer)
    cx, cy = 752 * SS, 250 * SS
    hw, hh = 288 * SS, 208 * SS
    ang = math.radians(-4.5)
    ca, sa = math.cos(ang), math.sin(ang)
    corners = []
    for (ux, uy) in [(-1, -1), (1, -1), (1, 1), (-1, 1)]:
        px, py = ux * hw, uy * hh
        corners.append((cx + px * ca - py * sa, cy + px * sa + py * ca))
    d.polygon(corners, fill=255)
    m = np.asarray(layer.filter(ImageFilter.GaussianBlur(56 * SS)), dtype=np.float32) / 255.0
    m2 = np.asarray(layer.filter(ImageFilter.GaussianBlur(14 * SS)), dtype=np.float32) / 255.0
    glow = np.clip(m * 0.85 + m2 * 0.5, 0, 1.6)[..., None]
    tint = np.array([0.42, 0.78, 1.0], dtype=np.float32) * 0.62
    tint += np.array([0.30, 0.16, 0.05], dtype=np.float32) * 0.10  # a little warmth
    return np.clip(base_rgb + glow * tint, 0, 1)


# --------------------------------------------------------------------------
# 3. Keyboard in perspective
# --------------------------------------------------------------------------

def bilerp(p00, p10, p11, p01, u, v):
    ax = p00[0] + (p10[0] - p00[0]) * u
    ay = p00[1] + (p10[1] - p00[1]) * u
    bx = p01[0] + (p11[0] - p01[0]) * u
    by = p01[1] + (p11[1] - p01[1]) * u
    return (ax + (bx - ax) * v, ay + (by - ay) * v)


def paw_press_zone(x, y):
    """Ellipse approximating where the paw's weight lands on the keys.

    Deliberately a bit larger than the paw itself so the keys that peek out
    from behind the paw are visibly depressed too.
    """
    return ((x - 706.0) / 132.0) ** 2 + ((y - 880.0) / 112.0) ** 2 <= 1.0


def draw_keyboard(hint_pressed=None):
    """A warm laptop-style deck with chunky keys, receding in perspective."""
    layer = new_layer()
    pen = Pen(layer)

    # keyboard bed quad (far edge high, near edge below the frame)
    P00 = (52, 640)      # far left
    P10 = (960, 616)     # far right
    P11 = (1140, 1046)   # near right (off canvas)
    P01 = (-150, 1072)   # near left  (off canvas)

    # the deck slab
    deck = [(-190, 1120), (1200, 1080), (1010, 566), (18, 596)]
    pen.poly(deck, fill=(52, 38, 36, 255))
    pen.poly(deck, outline=(22, 15, 15, 255), width=4.5)
    # soft top-edge highlight where light falls
    pen.line([(22, 600), (1004, 570)], fill=(150, 104, 76, 130), width=3.0)
    # wrist rest lip at the very front
    pen.poly([(-190, 1120), (1200, 1080), (1200, 1140), (-190, 1180)],
             fill=(34, 24, 23, 255))

    # recessed key well
    well = [(8, 612), (1006, 588), (1160, 1054), (-120, 1082)]
    pen.poly(well, fill=(28, 20, 20, 255))

    rows = [
        "1234567890-=",
        "qwertyuiop[]",
        "asdfghjkl;'",
        "zxcvbnm,./",
    ]
    n_rows = len(rows) + 1
    v_edges = [0.03, 0.235, 0.44, 0.645, 0.85, 0.995]

    def draw_key(cu0, cu1, v0, v1, base_rgb, legend, pressed=False):
        gap_u, gap_v = 0.0035, 0.014
        a = bilerp(P00, P10, P11, P01, cu0 + gap_u, v0 + gap_v)
        b = bilerp(P00, P10, P11, P01, cu1 - gap_u, v0 + gap_v)
        c = bilerp(P00, P10, P11, P01, cu1 - gap_u, v1 - gap_v)
        d_ = bilerp(P00, P10, P11, P01, cu0 + gap_u, v1 - gap_v)
        drop = 7.0 if not pressed else 1.5
        wall = (base_rgb[0] // 3, base_rgb[1] // 3, base_rgb[2] // 3)
        pen.poly([a, b, (c[0], c[1] + drop), (d_[0], d_[1] + drop)], fill=wall + (255,))
        cap = [a, b, c, d_] if not pressed else [(p[0], p[1] + 10) for p in (a, b, c, d_)]
        pen.poly(cap, fill=base_rgb + (255,))
        if pressed:
            # the cap sinks: dark shadow along its top edge, and the revealed
            # well edge catches the screen light
            pen.poly([cap[0], cap[1],
                      (cap[1][0], cap[1][1] + 9), (cap[0][0], cap[0][1] + 9)],
                     fill=(6, 4, 4, 220))
            pen.line([(cap[0][0], cap[0][1] + 10), (cap[1][0], cap[1][1] + 10)],
                     fill=(255, 224, 184, 130), width=2.4)
        # bevels: bright far edge, dark near edge, slight side shading
        pen.line([cap[0], cap[1]], fill=(min(255, base_rgb[0] + 78),
                                         min(255, base_rgb[1] + 66),
                                         min(255, base_rgb[2] + 52), 255), width=2.4)
        pen.line([cap[0], cap[3]], fill=(min(255, base_rgb[0] + 30),
                                         min(255, base_rgb[1] + 24), base_rgb[2] + 16, 210), width=1.8)
        pen.line([cap[3], cap[2]], fill=(base_rgb[0] // 2, base_rgb[1] // 2, base_rgb[2] // 2, 255), width=2.6)
        pen.line([cap[1], cap[2]], fill=(max(0, base_rgb[0] // 2 - 10),
                                         max(0, base_rgb[1] // 2 - 10), max(0, base_rgb[2] // 2 - 6), 230), width=2.0)
        if legend:
            mx = sum(p[0] for p in cap) / 4
            my = sum(p[1] for p in cap) / 4
            bright = base_rgb[0] > 112
            tc = (26, 16, 14, 240) if bright else (245, 238, 228, 235)
            draw_bitmap_text(pen, mx, my - 8.5, legend, 17.0, tc, align="center")

    for r, chars in enumerate(rows):
        v0, v1 = v_edges[r], v_edges[r + 1]
        n = len(chars)
        u0 = 0.038
        span = (0.962 - 0.038) / n
        for i in range(n):
            cu0 = u0 + i * span
            cu1 = cu0 + span
            mid_u = (cu0 + cu1) * 0.5
            # screen light falls from the upper right
            lit = 0.30 + 0.70 * smoothstep(mid_u * 0.92)
            depth = 1.0 - 0.24 * (r / max(1, n_rows))
            base = (
                int(clamp(58 + 96 * lit * depth, 0, 255)),
                int(clamp(50 + 84 * lit * depth, 0, 255)),
                int(clamp(50 + 80 * lit * depth, 0, 255)),
            )
            cx_, cy_ = bilerp(P00, P10, P11, P01, mid_u, (v0 + v1) * 0.5)
            pressed = paw_press_zone(cx_, cy_)
            if pressed:
                base = (int(base[0] * 0.44), int(base[1] * 0.44), int(base[2] * 0.50))
            draw_key(cu0, cu1, v0, v1, base, chars[i], pressed)

    # bottom row: modifiers + long space bar
    v0, v1 = v_edges[4], v_edges[5]
    for (cu0, cu1, legend) in [(0.038, 0.16, ""), (0.165, 0.30, ""),
                               (0.305, 0.695, ""), (0.70, 0.835, ""),
                               (0.84, 0.962, "")]:
        mid_u = (cu0 + cu1) * 0.5
        lit = 0.30 + 0.70 * smoothstep(mid_u * 0.92)
        base = (int(clamp(40 + 74 * lit, 0, 255)),
                int(clamp(34 + 64 * lit, 0, 255)),
                int(clamp(34 + 60 * lit, 0, 255)))
        cx_, cy_ = bilerp(P00, P10, P11, P01, mid_u, (v0 + v1) * 0.5)
        pressed = paw_press_zone(cx_, cy_)
        if pressed:
            base = (int(base[0] * 0.44), int(base[1] * 0.44), int(base[2] * 0.50))
        draw_key(cu0, cu1, v0, v1, base, legend, pressed)

    # two keys visibly shoved down under the paw, with a warm underlit gap
    for (cu, cv) in [(0.30, 0.44), (0.375, 0.44)]:
        pass

    # cool screen-light wash across the right side of the keys
    wash = new_layer()
    wd = ImageDraw.Draw(wash)
    wd.polygon([(520 * SS, 600 * SS), (1024 * SS, 540 * SS),
                (1024 * SS, 1024 * SS), (600 * SS, 1024 * SS)],
               fill=(120, 196, 246, 52))
    wash = wash.filter(ImageFilter.GaussianBlur(46 * SS))
    wash.putalpha(Image.fromarray((alpha_of(wash) * 0.6 * 255).astype(np.uint8), "L"))
    layer = screen_composite(layer, wash, 0.35)

    # darken the outer edges of the deck so the light pools in the middle
    dv = new_layer()
    dd = ImageDraw.Draw(dv)
    dd.rectangle([0, 0, 90 * SS, S], fill=(0, 0, 0, 120))
    dd.rectangle([S - 60 * SS, 0, S, S], fill=(0, 0, 0, 70))
    dv = dv.filter(ImageFilter.GaussianBlur(50 * SS))
    layer = Image.alpha_composite(layer, dv)

    return layer


# --------------------------------------------------------------------------
# 4. The cat
# --------------------------------------------------------------------------

FUR       = (222, 132, 58, 255)
FUR_LIT   = (250, 186, 108, 255)
FUR_MID   = (196, 108, 44, 255)
FUR_DARK  = (146, 70, 26, 255)
FUR_DEEP  = (84, 36, 14, 255)
CREAM     = (251, 233, 206, 255)
CREAM_SH   = (219, 182, 146, 255)
INK       = (40, 21, 14, 255)
INK_SOFT  = (58, 32, 22, 220)
PINK      = (233, 148, 148, 255)
PINK_DARK = (196, 104, 108, 255)

HEAD_C = (390, 428)

HEAD_PTS = [
    (390, 244), (462, 258), (534, 296), (596, 356), (620, 446),
    (602, 536), (548, 594), (470, 618), (390, 624), (310, 618),
    (232, 594), (178, 536), (160, 446), (184, 356), (246, 296), (318, 258),
]

EAR_L = [(196, 336), (198, 262), (212, 190), (236, 154), (262, 182), (300, 248), (332, 306)]
EAR_R = [(780 - x, y) for (x, y) in EAR_L]

BODY_PTS = [
    (176, 1024), (184, 886), (212, 766), (278, 686), (340, 660),
    (390, 654), (452, 660), (516, 692), (566, 772), (596, 886), (606, 1024),
]

RUFF_PTS = [
    (304, 642), (336, 674), (358, 710), (390, 694), (418, 712),
    (450, 670), (478, 644), (492, 732), (480, 850), (466, 1024),
    (322, 1024), (300, 854), (292, 738),
]


def mirror(pts, axis_x=390):
    return [(2 * axis_x - x, y) for (x, y) in pts]


def fur_strokes(mask_arr, box, n, colors, length, width, flow="radial",
                center=HEAD_C, seed=1, opacity=1.0):
    lay = new_layer()
    p = Pen(lay)
    rnd = random.Random(seed)
    x0, y0, x1, y1 = box
    placed = 0
    attempts = 0
    while placed < n and attempts < n * 8:
        attempts += 1
        x = rnd.uniform(x0, x1)
        y = rnd.uniform(y0, y1)
        ix = int(clamp(x, 0, BASE - 1) * SS)
        iy = int(clamp(y, 0, BASE - 1) * SS)
        if mask_arr[iy, ix] < 0.55:
            continue
        placed += 1
        if flow == "radial":
            ang = math.atan2(y - center[1], x - center[0]) + rnd.uniform(-0.42, 0.42)
        elif flow == "down":
            ang = math.pi / 2 + rnd.uniform(-0.5, 0.5)
        else:
            ang = rnd.uniform(0, math.tau)
        L = rnd.uniform(*length)
        x2 = x + math.cos(ang) * L
        y2 = y + math.sin(ang) * L
        col = rnd.choice(colors)
        p.line([(x, y), (x2, y2)], fill=col, width=rnd.uniform(*width))
    a = alpha_of(lay) * mask_arr * opacity
    lay.putalpha(Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8), "L"))
    return lay


def draw_cat_shadow():
    lay = new_layer()
    d = ImageDraw.Draw(lay)
    d.ellipse([120 * SS, 700 * SS, 700 * SS, 1010 * SS], fill=(0, 0, 0, 150))
    lay = lay.filter(ImageFilter.GaussianBlur(34 * SS))
    return lay


def draw_cat():
    layer = new_layer()

    # ---- contact shadow on the keyboard (inside the cat layer, so it sits
    # ---- on top of the keys but underneath the cat itself) ----------------
    sh = new_layer()
    sd = ImageDraw.Draw(sh)
    sd.ellipse([150 * SS, 730 * SS, 660 * SS, 1050 * SS], fill=(14, 7, 4, 150))
    sd.ellipse([620 * SS, 880 * SS, 900 * SS, 1050 * SS], fill=(10, 5, 3, 190))
    sh = sh.filter(ImageFilter.GaussianBlur(30 * SS))
    layer = Image.alpha_composite(layer, sh)

    pen = Pen(layer)

    # ---------------- body -------------------------------------------------
    body = catmull_rom_closed(BODY_PTS, 16)
    pen.poly(body, fill=FUR)
    pen.poly(body, outline=INK, width=5.0)

    # ---------------- ears (behind head, clipped to above the skull) -------
    ear_layer = new_layer()
    epen = Pen(ear_layer)
    for ear in (EAR_L, EAR_R):
        outline = catmull_rom_closed(ear, 16)
        epen.poly(outline, fill=FUR)
        epen.poly(outline, outline=INK, width=5.0)
        cx = sum(p[0] for p in ear) / len(ear)
        cy = sum(p[1] for p in ear) / len(ear)
        inner = [(cx + (x - cx) * 0.60, cy + (y - cy) * 0.58 + 10) for (x, y) in ear]
        pinner = catmull_rom_closed(inner, 14)
        epen.poly(pinner, fill=PINK)
        epen.poly(pinner, outline=(150, 74, 74, 255), width=2.2)
        shade = [(cx + (x - cx) * 0.40, cy + (y - cy) * 0.38 - 8) for (x, y) in ear]
        epen.poly(catmull_rom_closed(shade, 12), fill=(204, 114, 118, 190))
    # nothing of the ear may paint inside the head, otherwise the pink inner ear
    # spills onto the forehead
    _head_poly_s = [(x * SS, y * SS) for (x, y) in catmull_rom_closed(HEAD_PTS, 20)]
    _m = Image.new("L", (S, S), 255)
    ImageDraw.Draw(_m).polygon(_head_poly_s, fill=0)
    ear_layer.putalpha(Image.fromarray(
        (alpha_of(ear_layer) * (np.asarray(_m, dtype=np.float32) / 255.0) * 255).astype(np.uint8), "L"))
    layer = Image.alpha_composite(layer, ear_layer)
    pen = Pen(layer)

    # ---------------- head -------------------------------------------------
    head = catmull_rom_closed(HEAD_PTS, 20)
    pen.poly(head, fill=FUR)
    pen.poly(head, outline=INK, width=5.4)
    fringe(pen, head, 130, 3, 9, (246, 178, 102, 255), (168, 86, 36, 255), seed=7, w0=3.2)

    # ---------------- chest ruff ------------------------------------------
    # Warmer and darker than the muzzle so it stops reading as a white apron,
    # with a soft interior shadow and a ragged fur edge.
    ruff = catmull_rom_closed(RUFF_PTS, 16)
    ruff_fill = (241, 217, 186, 255)
    pen.poly(ruff, fill=ruff_fill)
    rm_img = Image.new("L", (S, S), 0)
    ImageDraw.Draw(rm_img).polygon([(x * SS, y * SS) for (x, y) in ruff], fill=255)
    rm = np.asarray(rm_img, dtype=np.float32) / 255.0
    rsh = new_layer()
    rd = ImageDraw.Draw(rsh)
    rd.ellipse([248 * SS, 752 * SS, 470 * SS, 1070 * SS], fill=(176, 132, 92, 150))
    rsh = rsh.filter(ImageFilter.GaussianBlur(40 * SS))
    rsh.putalpha(Image.fromarray((alpha_of(rsh) * rm * 255).astype(np.uint8), "L"))
    layer = Image.alpha_composite(layer, rsh)
    pen = Pen(layer)
    # ragged fur edge, then a very soft outline so it blends into the body
    fringe(pen, ruff, 150, 3, 17, (250, 230, 202, 255), (212, 180, 146, 255),
           seed=43, w0=3.8)
    pen.poly(ruff, outline=(172, 130, 94, 110), width=1.6)

    # ---------------- foreleg coming forward onto the keys ----------------
    # Short, rounded limb that emerges from the body's lower-right edge; it is
    # filled with fur and shaded only underneath, so it never reads as a sleeve.
    limb = limb_polygon([(498, 794), (546, 832), (598, 862), (644, 882), (676, 892)],
                        [76, 72, 64, 55, 46])
    pen.poly(limb, fill=FUR)
    fringe(pen, limb, 26, 3, 7, FUR_LIT, FUR_MID, seed=42, w0=3.0)
    for k in range(14):
        t = k / 13.0
        cx = 498 + (676 - 498) * t
        cy = 794 + (892 - 794) * t
        r = lerp(76, 46, t)
        pen.line([(cx - r * 0.50, cy - 6), (cx - r * 0.45, cy + 16)], fill=FUR_MID, width=1.7)
        pen.line([(cx + r * 0.20, cy - 8), (cx + r * 0.26, cy + 14)], fill=FUR_LIT, width=1.4)
    # rounded shading under the limb
    lsh = new_layer()
    lsd = ImageDraw.Draw(lsh)
    lsd.ellipse([502 * SS, 856 * SS, 706 * SS, 940 * SS], fill=(108, 44, 10, 130))
    lsh = lsh.filter(ImageFilter.GaussianBlur(16 * SS))
    layer = Image.alpha_composite(layer, lsh)
    pen = Pen(layer)
    # occlusion shadow where the leg meets the chest
    occl = new_layer()
    od = ImageDraw.Draw(occl)
    od.ellipse([470 * SS, 760 * SS, 566 * SS, 836 * SS], fill=(70, 28, 8, 105))
    occl = occl.filter(ImageFilter.GaussianBlur(22 * SS))
    layer = Image.alpha_composite(layer, occl)
    pen = Pen(layer)

    # ---------------- muzzle ----------------------------------------------
    pen.ell((242, 456, 398, 632), fill=CREAM)
    pen.ell((384, 452, 542, 628), fill=CREAM)
    pen.ell((304, 502, 488, 660), fill=CREAM)

    # ---------------- eyes -------------------------------------------------
    def eye(cx, cy, w, h, look):
        nonlocal layer, pen
        pen.ell((cx - w / 2 - 12, cy - h / 2 - 14, cx + w / 2 + 12, cy + h / 2 + 14),
                fill=(146, 74, 32, 110))
        # sclera
        pen.ell((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), fill=(252, 250, 243, 255))
        # warm shadow in the top of the sclera
        pen.ell((cx - w / 2 + 6, cy - h / 2 + 4, cx + w / 2 - 6, cy + h * 0.10),
                fill=(224, 206, 186, 120))
        # iris
        iw, ih = w * 0.70, h * 0.84
        pen.ell((cx - iw / 2 + look, cy - ih / 2, cx + iw / 2 + look, cy + ih / 2),
                fill=(210, 136, 50, 255))
        pen.ell((cx - iw / 2 + look, cy - ih / 2, cx + iw / 2 + look, cy + ih / 2),
                outline=(132, 70, 22, 255), width=2.4)
        # iris fibres
        for k in range(14):
            a = math.tau * k / 14.0
            r0, r1 = iw * 0.22, iw * 0.46
            pen.line([(cx + look + math.cos(a) * r0, cy + math.sin(a) * r0 * 1.15),
                      (cx + look + math.cos(a) * r1, cy + math.sin(a) * r1 * 1.15)],
                     fill=(238, 176, 86, 90), width=1.6)
        # round, dilated pupil (alarmed + innocent)
        pr = min(w, h) * 0.255
        pen.ell((cx - pr + look, cy - pr * 1.14, cx + pr + look, cy + pr * 1.14),
                fill=(14, 10, 10, 255))
        # catchlights
        pen.ell((cx - pr * 0.70 + look, cy - pr * 0.80, cx - pr * 0.12 + look, cy - pr * 0.18),
                fill=(255, 255, 255, 255))
        pen.ell((cx + pr * 0.22 + look, cy + pr * 0.30, cx + pr * 0.62 + look, cy + pr * 0.72),
                fill=(255, 244, 220, 235))
        # eyelid: a soft shadow, not an inked arc (no "glasses" look)
        lid = new_layer()
        ld = ImageDraw.Draw(lid)
        ld.arc([(cx - w / 2) * SS, (cy - h / 2) * SS, (cx + w / 2) * SS, (cy + h / 2) * SS],
               start=196, end=344, fill=(96, 46, 20, 150), width=int(9.0 * SS))
        lid = lid.filter(ImageFilter.GaussianBlur(3.5 * SS))
        layer = Image.alpha_composite(layer, lid)
        pen = Pen(layer)
        pen.d.arc([(cx - w / 2) * SS, (cy - h / 2) * SS, (cx + w / 2) * SS, (cy + h / 2) * SS],
                  start=206, end=334, fill=(126, 62, 26, 110), width=int(2.2 * SS))
        pen.d.arc([(cx - w / 2) * SS, (cy - h / 2) * SS, (cx + w / 2) * SS, (cy + h / 2) * SS],
                  start=10, end=170, fill=(204, 160, 122, 175), width=int(2.0 * SS))

    eye(304, 410, 156, 142, 2)
    eye(494, 402, 152, 138, -3)

    # ---------------- nose -------------------------------------------------
    pen.poly([(374, 488), (426, 488), (400, 518)], fill=PINK)
    pen.poly([(374, 488), (426, 488), (400, 518)], outline=(146, 74, 76, 255), width=2.2)
    pen.ell((382, 500, 396, 512), fill=(255, 214, 214, 150))

    # ---------------- mouth (small open oval = "I said nothing") -----------
    pen.line([(400, 516), (400, 534)], fill=INK, width=3.4)
    pen.ell((367, 530, 433, 582), fill=(74, 32, 28, 255))
    pen.ell((367, 530, 433, 582), outline=INK, width=3.2)
    pen.ell((380, 556, 420, 584), fill=(212, 120, 124, 255))
    pen.d.arc([367 * SS, 530 * SS, 433 * SS, 582 * SS], start=18, end=162,
              fill=(178, 120, 104, 200), width=int(2.0 * SS))

    # ---------------- chin: a diffuse shadow only --------------------------
    chin_sh = new_layer()
    csd = ImageDraw.Draw(chin_sh)
    csd.ellipse([356 * SS, 578 * SS, 444 * SS, 612 * SS], fill=(150, 100, 66, 120))
    chin_sh = chin_sh.filter(ImageFilter.GaussianBlur(7 * SS))
    layer = Image.alpha_composite(layer, chin_sh)
    pen = Pen(layer)

    # ---------------- tabby stripes ---------------------------------------
    def stripe(pts, w0, w1, col=FUR_DARK):
        pen.poly(taper_polygon(catmull_rom_open(pts, 10), w0, w1), fill=col)

    stripe([(352, 266), (346, 304), (352, 334)], 11, 4)
    stripe([(392, 256), (388, 298), (392, 330)], 13, 4)
    stripe([(432, 266), (438, 304), (432, 334)], 11, 4)
    for side in (-1, 1):
        for (yy, ln) in [(332, 58), (372, 72), (412, 68)]:
            x0 = 390 + side * 198
            stripe([(x0, yy), (x0 + side * ln * 0.55, yy + 10), (x0 + side * ln, yy + 26)], 11, 3)
            x0b = 390 + side * 194
            stripe([(x0b, yy + 42), (x0b + side * ln * 0.48, yy + 54),
                    (x0b + side * ln * 0.88, yy + 72)], 9, 3)

    # shoulder / body stripes
    for side in (-1, 1):
        for k, (yy, ln) in enumerate([(742, 70), (800, 78), (862, 74)]):
            x0 = 390 + side * 132
            stripe([(x0, yy), (x0 + side * ln * 0.5, yy + 14), (x0 + side * ln * 0.9, yy + 34)],
                   16, 4, (150, 74, 28, 255))
            x0b = 390 + side * 120
            stripe([(x0b, yy + 46), (x0b + side * ln * 0.46, yy + 62),
                    (x0b + side * ln * 0.82, yy + 84)], 13, 4, (150, 74, 28, 255))

    # ---------------- whiskers --------------------------------------------
    def whisker(x, y, dx, dy, ln, curve, col, w):
        pts = catmull_rom_open([(x, y),
                                (x + dx * ln * 0.5, y + dy * ln * 0.5 + curve),
                                (x + dx * ln, y + dy * ln)], 12)
        pen.line(pts, fill=col, width=w)

    for side, sx in [(-1, 268), (1, 520)]:
        for i, (dy, ln, curve) in enumerate([(-0.34, 132, -16), (-0.10, 158, -6),
                                            (0.14, 148, 6), (0.34, 122, 16)]):
            by = 544 + i * 5
            whisker(sx, by, side, dy, ln, curve * side, (255, 250, 238, 205), 2.8)
            whisker(sx, by + 3, side, dy, ln * 0.96, curve * side, (118, 76, 50, 90), 1.3)

    # ---------------- soft shading ----------------------------------------
    body_mask = alpha_of(layer)

    # broad form shadow on the side turned away from the screen
    sh2 = new_layer()
    sd2 = ImageDraw.Draw(sh2)
    sd2.ellipse([96 * SS, 360 * SS, 392 * SS, 740 * SS], fill=(64, 26, 8, 150))
    sd2.ellipse([140 * SS, 640 * SS, 470 * SS, 1080 * SS], fill=(46, 20, 6, 135))
    sh2 = sh2.filter(ImageFilter.GaussianBlur(58 * SS))
    sh2.putalpha(Image.fromarray((alpha_of(sh2) * body_mask * 255).astype(np.uint8), "L"))
    layer = Image.alpha_composite(layer, sh2)

    # shadow the chin throws onto the chest
    sh3 = new_layer()
    sd3 = ImageDraw.Draw(sh3)
    sd3.ellipse([250 * SS, 590 * SS, 540 * SS, 760 * SS], fill=(60, 24, 8, 130))
    sh3 = sh3.filter(ImageFilter.GaussianBlur(38 * SS))
    sh3.putalpha(Image.fromarray((alpha_of(sh3) * body_mask * 255).astype(np.uint8), "L"))
    layer = Image.alpha_composite(layer, sh3)

    # the foreleg also casts a shadow onto the chest
    sh4 = new_layer()
    sd4 = ImageDraw.Draw(sh4)
    sd4.polygon([(486 * SS, 786 * SS), (556 * SS, 826 * SS), (620 * SS, 866 * SS),
                 (600 * SS, 900 * SS), (540 * SS, 862 * SS), (472 * SS, 818 * SS)],
                fill=(52, 22, 8, 150))
    sh4 = sh4.filter(ImageFilter.GaussianBlur(18 * SS))
    sh4.putalpha(Image.fromarray((alpha_of(sh4) * body_mask * 255).astype(np.uint8), "L"))
    layer = Image.alpha_composite(layer, sh4)

    # cool rim light from the screen on the screen-facing side
    rim = new_layer()
    rp = Pen(rim)
    hp = catmull_rom_closed(HEAD_PTS, 20)
    rp.line(hp[52:126], fill=(150, 212, 250, 200), width=10)
    rp.line(catmull_rom_closed(EAR_R, 16)[0:22], fill=(146, 208, 248, 175), width=7)
    bp = catmull_rom_closed(BODY_PTS, 16)
    rp.line(bp[int(len(bp) * 0.42):int(len(bp) * 0.62)], fill=(142, 202, 244, 150), width=8)
    rim = rim.filter(ImageFilter.GaussianBlur(8 * SS))
    rim.putalpha(Image.fromarray((alpha_of(rim) * 255).astype(np.uint8), "L"))
    layer = Image.alpha_composite(layer, rim)

    # warm room bounce keeps the shadow side alive
    cool = new_layer()
    cp = Pen(cool)
    cp.line(hp[176:236], fill=(255, 176, 112, 95), width=7)
    cp.line(catmull_rom_closed(EAR_L, 16)[16:34], fill=(255, 176, 112, 80), width=5)
    cp.line(bp[int(len(bp) * 0.74):int(len(bp) * 0.90)], fill=(255, 172, 108, 75), width=6)
    cool = cool.filter(ImageFilter.GaussianBlur(9 * SS))
    cool.putalpha(Image.fromarray((alpha_of(cool) * 255).astype(np.uint8), "L"))
    layer = Image.alpha_composite(layer, cool)

    # cool light spilling from the monitor onto the right of the chest/cheek
    bounce = new_layer()
    bd = ImageDraw.Draw(bounce)
    bd.ellipse([420 * SS, 640 * SS, 700 * SS, 1050 * SS], fill=(120, 200, 250, 80))
    bd.ellipse([470 * SS, 330 * SS, 700 * SS, 620 * SS], fill=(130, 205, 250, 55))
    bounce = bounce.filter(ImageFilter.GaussianBlur(50 * SS))
    bounce.putalpha(Image.fromarray((alpha_of(bounce) * body_mask * 255).astype(np.uint8), "L"))
    layer = screen_composite(layer, bounce, 0.5)

    # ---------------- fur texture -----------------------------------------
    layer = Image.alpha_composite(layer, fur_strokes(
        alpha_of(layer), (170, 260, 620, 630), 1700,
        [FUR_LIT, FUR_MID, FUR_DARK], (4, 11), (0.8, 1.9),
        flow="radial", center=HEAD_C, seed=11, opacity=0.40))
    layer = Image.alpha_composite(layer, fur_strokes(
        alpha_of(layer), (110, 640, 690, 1024), 900,
        [FUR_LIT, FUR_MID, FUR_DARK], (5, 14), (0.9, 2.2),
        flow="down", seed=12, opacity=0.24))

    # ---------------- halftone shadow screen ------------------------------
    ya, xa = np.mgrid[0:S, 0:S].astype(np.float32)
    nx, ny = xa / (S - 1), ya / (S - 1)
    shadow = np.clip((0.60 - nx) * 1.9, 0, 1) * np.clip((ny - 0.28) * 1.6, 0, 1)
    shadow = np.clip(shadow, 0, 1) * alpha_of(layer)
    layer = halftone_layer(layer, shadow, pitch=7.0, angle=26.0, strength=0.42)

    # keep the silhouette crisp - ear strokes are clipped to the outside of the
    # head so no line ever runs across the forehead like a headband
    pen = Pen(layer)
    head_poly_s = [(x * SS, y * SS) for (x, y) in catmull_rom_closed(HEAD_PTS, 20)]
    for ear in (EAR_L, EAR_R):
        e = new_layer()
        ep = Pen(e)
        ep.poly(catmull_rom_closed(ear, 16), outline=INK, width=5.0)
        m = Image.new("L", (S, S), 255)
        ImageDraw.Draw(m).polygon(head_poly_s, fill=0)
        e.putalpha(Image.fromarray(
            (alpha_of(e) * (np.asarray(m, dtype=np.float32) / 255.0) * 255).astype(np.uint8), "L"))
        layer = Image.alpha_composite(layer, e)
    pen = Pen(layer)
    pen.poly(catmull_rom_closed(HEAD_PTS, 20), outline=INK, width=5.4)
    pen.poly(catmull_rom_closed(BODY_PTS, 16), outline=INK, width=4.6)

    # ---------------- paw pressing the keys -------------------------------
    # One single silhouette: a round palm leaning in from above with four
    # uneven toe beans peeking out along its lower edge. Because the whole paw
    # is one closed shape, the ink only runs around the outside - no line cuts
    # across the beans.
    PALM_C = (700, 870)
    BEANS = [(646, 21), (684, 26), (725, 24), (762, 19)]
    BY = 896.0

    outline = [(786, 886), (792, 862), (776, 836), (744, 818), (700, 812),
               (656, 818), (624, 836), (610, 862), (615, 884)]
    for (bx, r) in BEANS:
        # arc from just above the baseline, over the bottom, back up - so the
        # beans flow into the palm without flat segments or spurs
        for k in range(23):
            phi = math.radians(202.0 - 224.0 * k / 22.0)
            outline.append((bx + r * math.cos(phi), BY + r * math.sin(phi)))
    outline += [(783, 882), (789, 872)]

    # tilt the paw so it reads as pressing down diagonally from above right
    _a = math.radians(-8.0)
    _ca, _sa = math.cos(_a), math.sin(_a)

    def _rot(p):
        x, y = p[0] - PALM_C[0], p[1] - PALM_C[1]
        return (PALM_C[0] + x * _ca - y * _sa, PALM_C[1] + x * _sa + y * _ca)

    paw = [_rot(p) for p in outline]
    paw = catmull_rom_closed(paw, 3)
    paw_pts = [(x * SS, y * SS) for (x, y) in paw]

    pmask_img = Image.new("L", (S, S), 0)
    ImageDraw.Draw(pmask_img).polygon(paw_pts, fill=255)
    pm = np.asarray(pmask_img, dtype=np.float32) / 255.0

    # --- weight on the keys: a wide soft shadow plus a tight contact one ----
    fw = new_layer()
    fwd = ImageDraw.Draw(fw)
    fwd.ellipse([592 * SS, 878 * SS, 812 * SS, 1010 * SS], fill=(8, 4, 1, 200))
    fw = fw.filter(ImageFilter.GaussianBlur(20 * SS))
    layer = Image.alpha_composite(layer, fw)
    cs = new_layer()
    cd = ImageDraw.Draw(cs)
    cd.ellipse([616 * SS, 912 * SS, 800 * SS, 986 * SS], fill=(4, 2, 1, 235))
    cs = cs.filter(ImageFilter.GaussianBlur(8 * SS))
    layer = Image.alpha_composite(layer, cs)
    pen = Pen(layer)

    # --- the paw itself ----------------------------------------------------
    pen.poly(paw, fill=FUR)

    # soft volume: darker toward the bottom, lit across the top
    vsh = new_layer()
    vd = ImageDraw.Draw(vsh)
    vd.ellipse([604 * SS, 886 * SS, 806 * SS, 966 * SS], fill=(104, 42, 10, 210))
    vsh = vsh.filter(ImageFilter.GaussianBlur(14 * SS))
    vsh.putalpha(Image.fromarray((alpha_of(vsh) * pm * 255).astype(np.uint8), "L"))
    layer = Image.alpha_composite(layer, vsh)
    pen = Pen(layer)

    # --- toe beans: short arc separators, not whole circles ----------------
    for k in range(len(BEANS) - 1):
        gx = (BEANS[k][0] + BEANS[k][1] + BEANS[k + 1][0] - BEANS[k + 1][1]) * 0.5
        seg = catmull_rom_open([(gx, BY + 12), (gx + 1.2, BY - 3), (gx - 0.8, BY - 13)], 8)
        seg = [_rot(p) for p in seg]
        pen.line(seg, fill=(104, 40, 10, 165), width=2.8)

    # dark arc where each bean tucks under the palm
    for (bx, r) in BEANS:
        arc = [_rot((bx + r * math.cos(math.pi - math.pi * i / 12.0),
                     BY + r * math.sin(math.pi - math.pi * i / 12.0))) for i in range(13)]
        pen.line(arc, fill=(92, 32, 6, 120), width=2.6)

    # small highlight on each bean, hugging its top curve
    for (bx, r) in BEANS:
        arc = [_rot((bx + r * 0.62 * math.cos(math.radians(150 + 60 * i / 10.0)),
                     BY + r * 0.62 * math.sin(math.radians(150 + 60 * i / 10.0))))
               for i in range(11)]
        pen.line(arc, fill=(255, 214, 168, 120), width=3.0)

    # fur on the back of the palm
    fr = random.Random(31)
    for _ in range(90):
        px_, py_ = _rot((fr.uniform(618, 786), fr.uniform(838, 884)))
        a = math.pi / 2 + fr.uniform(-0.45, 0.45)
        L = fr.uniform(3, 8)
        col = FUR_LIT if px_ > 706 else FUR_MID
        pen.line([(px_, py_), (px_ + math.cos(a) * L, py_ + math.sin(a) * L)],
                 fill=col, width=fr.uniform(0.7, 1.5))

    # back-of-palm light
    top = new_layer()
    td = ImageDraw.Draw(top)
    td.ellipse([596 * SS, 830 * SS, 800 * SS, 892 * SS], fill=(255, 216, 164, 150))
    top = top.filter(ImageFilter.GaussianBlur(16 * SS))
    top.putalpha(Image.fromarray((alpha_of(top) * pm * 255).astype(np.uint8), "L"))
    layer = screen_composite(layer, top, 0.55)

    pen = Pen(layer)
    # the one and only outline, around the whole silhouette
    pen.poly(paw, outline=INK, width=3.6)
    # rim lights, clipped to the paw so they hug its edge
    rl = new_layer()
    rp2 = Pen(rl)
    rp2.d.arc([700 * SS, 836 * SS, 812 * SS, 944 * SS], start=-62, end=26,
              fill=(158, 218, 252, 210), width=int(5.0 * SS))
    rp2.d.arc([604 * SS, 856 * SS, 726 * SS, 950 * SS], start=128, end=212,
              fill=(255, 176, 112, 110), width=int(4.0 * SS))
    rl.putalpha(Image.fromarray((alpha_of(rl) * pm * 255).astype(np.uint8), "L"))
    layer = Image.alpha_composite(layer, rl)

    # ---------------- final tilt ------------------------------------------
    tilt = layer.rotate(-4.0, resample=Image.BICUBIC, center=(390 * SS, 520 * SS))
    return tilt


def draw_question_mark(pen, cx, cy, s, fill, dark):
    """A thick comic '?' built from strokes - no font involved."""
    pts = [(cx - 0.44 * s, cy - 0.26 * s), (cx - 0.40 * s, cy - 0.64 * s),
           (cx - 0.04 * s, cy - 0.88 * s), (cx + 0.34 * s, cy - 0.62 * s),
           (cx + 0.30 * s, cy - 0.20 * s), (cx + 0.06 * s, cy + 0.08 * s),
           (cx + 0.02 * s, cy + 0.30 * s)]
    path = catmull_rom_open(pts, 18)
    w = 0.175 * s
    pen.poly(taper_polygon(path, w * 1.55, w * 1.45), fill=dark)
    pen.poly(taper_polygon(path, w, w * 0.90), fill=fill)
    r = 0.105 * s
    dy = cy + 0.56 * s
    pen.ell((cx - r * 1.6, dy - r * 1.6, cx + r * 1.6, dy + r * 1.6), fill=dark)
    pen.ell((cx - r, dy - r, cx + r, dy + r), fill=fill)


def add_comic_symbols(base: Image.Image):
    """A floating '?' and a sweat drop - wordless shorthand for 'I didn't do it'."""
    lay = new_layer()
    p = Pen(lay)
    draw_question_mark(p, 146, 250, 168, (255, 246, 226, 255), (46, 23, 16, 255))

    # sweat drop
    drop = [(168, 470), (186, 508), (188, 534), (170, 546), (152, 534), (152, 506)]
    p.poly(catmull_rom_closed(drop, 14), fill=(196, 228, 240, 235))
    p.poly(catmull_rom_closed(drop, 14), outline=(70, 110, 130, 235), width=2.6)
    p.ell((160, 500, 172, 516), fill=(255, 255, 255, 220))

    return Image.alpha_composite(base, lay)


# --------------------------------------------------------------------------
# 5. Grade, bloom, grain
# --------------------------------------------------------------------------

def post_process(img: Image.Image) -> Image.Image:
    rgb = np_of(img)

    # --- bloom from bright areas -----------------------------------------
    lum = rgb.mean(axis=2)
    bright = np.clip((lum - 0.62) / 0.38, 0, 1)[..., None] * rgb
    b_img = img_of(np.clip(bright, 0, 1))
    b1 = np_of(b_img.filter(ImageFilter.GaussianBlur(26 * SS)))
    b2 = np_of(b_img.filter(ImageFilter.GaussianBlur(64 * SS)))
    rgb = np.clip(rgb + b1 * 0.30 + b2 * 0.22, 0, 1)

    # --- warm/cool grade --------------------------------------------------
    # lift shadows toward warm brown, keep highlights creamy
    lift = np.array([0.030, 0.014, 0.006], dtype=np.float32)
    rgb = rgb + lift * (1.0 - rgb) * 0.8
    # cool tint in the darkest tones for contrast
    dark = np.clip(1.0 - rgb.mean(axis=2) * 3.0, 0, 1)[..., None]
    rgb = rgb + dark * np.array([-0.010, 0.004, 0.020], dtype=np.float32)

    # --- gentle S-curve contrast -----------------------------------------
    rgb = np.clip((rgb - 0.5) * 1.075 + 0.5, 0, 1)
    rgb = rgb ** np.array([0.98, 1.0, 1.03], dtype=np.float32)

    # --- vignette ---------------------------------------------------------
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    nx, ny = xx / (S - 1), yy / (S - 1)
    vd = np.sqrt(((nx - 0.5) * 1.12) ** 2 + ((ny - 0.5) * 1.10) ** 2)
    vig = np.clip(1.0 - (vd ** 3.2) * 0.95, 0.35, 1.0)[..., None]
    rgb = rgb * vig

    # --- fine grain -------------------------------------------------------
    grain = NP_RNG.normal(0, 0.010, (S, S, 1)).astype(np.float32)
    rgb = np.clip(rgb + grain, 0, 1)

    out = img_of(rgb)
    out = out.resize((BASE, BASE), Image.LANCZOS)
    return out


# --------------------------------------------------------------------------
# 6. Compose & save
# --------------------------------------------------------------------------

def add_motes(base: Image.Image):
    """Floating dust in the screen light - a little atmosphere, no clutter."""
    lay = new_layer()
    d = ImageDraw.Draw(lay)
    rnd = random.Random(5)
    for _ in range(90):
        x = rnd.uniform(300, 1024)
        y = rnd.uniform(60, 900)
        # density falls off away from the screen
        if rnd.random() > math.exp(-((x - 760) ** 2 + (y - 260) ** 2) / (2 * 300.0 ** 2)):
            continue
        r = rnd.uniform(0.8, 3.0)
        a = int(rnd.uniform(40, 150))
        d.ellipse([(x - r) * SS, (y - r) * SS, (x + r) * SS, (y + r) * SS],
                  fill=(255, 216, 160, a))
    lay = lay.filter(ImageFilter.GaussianBlur(1.2 * SS))
    return Image.alpha_composite(base, lay)


def render() -> Image.Image:
    bg = build_background()
    canvas = Image.fromarray((np.clip(bg, 0, 1) * 255).astype(np.uint8), "RGB").convert("RGBA")

    bg2 = add_monitor_bloom(np_of(canvas))
    canvas = Image.fromarray((bg2 * 255).astype(np.uint8), "RGB").convert("RGBA")

    canvas = Image.alpha_composite(canvas, draw_monitor())
    canvas = Image.alpha_composite(canvas, draw_keyboard())
    canvas = Image.alpha_composite(canvas, draw_cat_shadow())
    canvas = Image.alpha_composite(canvas, draw_cat())
    canvas = add_comic_symbols(canvas)
    canvas = add_motes(canvas)

    return post_process(canvas)


def save_all(img: Image.Image):
    here = os.path.dirname(os.path.abspath(__file__))
    main_path = os.path.join(here, "entry.png")
    img.save(main_path)
    print(f"[ok] wrote {main_path}  ({img.size[0]}x{img.size[1]})")

    alt_dir = "/output"
    try:
        if os.path.isdir(alt_dir) and os.access(alt_dir, os.W_OK):
            alt_path = os.path.join(alt_dir, "entry.png")
            img.save(alt_path)
            print(f"[ok] wrote {alt_path}")
        else:
            print(f"[skip] {alt_dir} not a writable directory")
    except Exception as exc:  # pragma: no cover
        print(f"[skip] could not write {alt_dir}: {exc}")


def main():
    print("rendering cat-on-keyboard illustration ...")
    img = render()
    save_all(img)
    return 0


if __name__ == "__main__":
    sys.exit(main())
