#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deny Everything: The Cat on the Keyboard
========================================

A single-frame, magazine-style comic illustration, drawn 100% procedurally.

Run:
    python main.py

Produces:
    entry.png            (1024 x 1024, next to this file)
    /output/entry.png    (also written if that directory is writable)

The renderer uses **only the Python standard library**: a small anti-aliased
scanline rasteriser, analytic soft shadows, a hand-written PNG encoder and a
built-in 5x7 bitmap font.  No numpy, no Pillow, no image files, no system
fonts - so the output is identical on any machine with CPython 3.8+.

Author: cafor01
License: MIT
"""

import array
import math
import os
import random
import struct
import sys
import time
import zlib

# --------------------------------------------------------------------------
# Global settings
# --------------------------------------------------------------------------

W = 1024
H = 1024

SEED = 20240117

_T0 = time.time()


def _log(msg):
    if os.environ.get("CATKEY_VERBOSE"):
        print("[render] %s (%.1fs)" % (msg, time.time() - _T0), file=sys.stderr)


# --------------------------------------------------------------------------
# Small math helpers
# --------------------------------------------------------------------------

def lerp(a, b, t):
    return a + (b - a) * t


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else (hi if v > hi else v)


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


def ellipse_pts(cx, cy, rx, ry, ang_deg=0.0, n=44):
    """Points of a rotated ellipse."""
    ca = math.cos(math.radians(ang_deg))
    sa = math.sin(math.radians(ang_deg))
    out = []
    for i in range(n):
        t = math.tau * i / n
        x, y = math.cos(t) * rx, math.sin(t) * ry
        out.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    return out


def ellipse_poly(box, n=48):
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    rx, ry = (x1 - x0) * 0.5, (y1 - y0) * 0.5
    return ellipse_pts(cx, cy, rx, ry, 0.0, n)


def rrect_pts(box, r, n=6):
    x0, y0, x1, y1 = box
    r = min(r, (x1 - x0) * 0.5, (y1 - y0) * 0.5)
    pts = []
    corners = ((x1 - r, y0 + r, -90.0),
               (x1 - r, y1 - r, 0.0),
               (x0 + r, y1 - r, 90.0),
               (x0 + r, y0 + r, 180.0))
    for (cx, cy, a0) in corners:
        for i in range(n + 1):
            a = math.radians(a0 + 90.0 * i / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def arc_pts(box, start_deg, end_deg, n=40):
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    rx, ry = (x1 - x0) * 0.5, (y1 - y0) * 0.5
    out = []
    for i in range(n + 1):
        a = math.radians(lerp(start_deg, end_deg, i / float(n)))
        out.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    return out


def rot_pts(pts, cx, cy, deg):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa,
             cy + (x - cx) * sa + (y - cy) * ca) for (x, y) in pts]


def _rgba(c):
    if len(c) == 3:
        return c[0], c[1], c[2], 255
    return c[0], c[1], c[2], c[3]


# --------------------------------------------------------------------------
# Rasteriser: scanline polygon fill with 4x vertical coverage, plus compositing
# --------------------------------------------------------------------------

def _edges_of(pts):
    n = len(pts)
    edges = []
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if y1 == y2:
            continue
        if y1 > y2:
            x1, y1, x2, y2 = x2, y2, x1, y1
        edges.append((y1, y2, x1, (x2 - x1) / (y2 - y1)))
    edges.sort(key=lambda e: e[0])
    return edges


def raster_mask(pts, pad=1):
    """Return (x0, y0, bw, bh, mask) for a filled polygon, coverage 0..255."""
    n = len(pts)
    if n < 3:
        return None
    minx = min(p[0] for p in pts)
    maxx = max(p[0] for p in pts)
    miny = min(p[1] for p in pts)
    maxy = max(p[1] for p in pts)
    x0 = max(0, int(math.floor(minx)) - pad)
    x1 = min(W, int(math.ceil(maxx)) + pad)
    y0 = max(0, int(math.floor(miny)) - pad)
    y1 = min(H, int(math.ceil(maxy)) + pad)
    bw = x1 - x0
    bh = y1 - y0
    if bw <= 0 or bh <= 0:
        return None

    mask = bytearray(bw * bh)
    edges = _edges_of(pts)
    if not edges:
        return None

    idx = 0
    ne = len(edges)
    active = []
    for row in range(y0, y1):
        diff = [0.0] * (bw + 1)
        part = {}
        touched = False
        for s in range(4):
            yy = row + (s + 0.5) * 0.25
            while idx < ne and edges[idx][0] <= yy:
                active.append(edges[idx])
                idx += 1
            if active:
                alive = [e for e in active if e[1] > yy]
                if len(alive) != len(active):
                    active = alive
            m = len(active)
            if m < 2:
                continue
            xs = [0.0] * m
            for i in range(m):
                e = active[i]
                xs[i] = e[2] + (yy - e[0]) * e[3]
            xs.sort()
            for k in range(0, m - 1, 2):
                xa = xs[k] - x0
                xb = xs[k + 1] - x0
                if xb <= 0.0 or xa >= bw:
                    continue
                if xa < 0.0:
                    xa = 0.0
                if xb > bw:
                    xb = float(bw)
                if xb <= xa:
                    continue
                touched = True
                ia = int(math.floor(xa))
                ib = int(math.floor(xb - 1e-9))
                lo = ia
                fl = min(xb, ia + 1.0) - max(xa, float(ia))
                if fl < 0.9999:
                    part[ia] = part.get(ia, 0.0) + fl
                    lo = ia + 1
                hi = ib
                if ib >= lo:
                    fr = min(xb, ib + 1.0) - max(xa, float(ib))
                    if fr < 0.9999:
                        part[ib] = part.get(ib, 0.0) + fr
                        hi = ib - 1
                if hi >= lo:
                    diff[lo] += 1.0
                    diff[hi + 1] -= 1.0
        if not touched:
            continue
        base = (row - y0) * bw
        acc = 0.0
        for i in range(bw):
            acc += diff[i]
            c = acc
            p = part.get(i)
            if p is not None:
                c += p
            if c > 0.0:
                v = int(c * 63.75 + 0.5)
                mask[base + i] = 255 if v > 255 else v
    return (x0, y0, bw, bh, mask)


class Canvas(object):
    __slots__ = ("px",)

    def __init__(self, bg=(0, 0, 0)):
        r, g, b = bg
        self.px = bytearray(bytes((r, g, b)) * (W * H))

    # ---- low level -------------------------------------------------------
    def blend_mask(self, box, mask, color, alpha=255, clip=None):
        x0, y0, bw, bh, m = box[0], box[1], box[2], box[3], box[4]
        if mask is not None:
            m = mask
        cr, cg, cb, ca = _rgba(color)
        if alpha != 255:
            ca = ca * alpha // 255
        if ca <= 0:
            return
        px = self.px
        w3 = W * 3
        if clip is None:
            for yy in range(bh):
                row = (y0 + yy) * w3 + x0 * 3
                mb = yy * bw
                for xx in range(bw):
                    a = m[mb + xx]
                    if not a:
                        continue
                    if ca != 255:
                        a = (a * ca) >> 8
                    if a == 255:
                        j = row + xx * 3
                        px[j] = cr
                        px[j + 1] = cg
                        px[j + 2] = cb
                    else:
                        j = row + xx * 3
                        inv = 255 - a
                        px[j] = (px[j] * inv + cr * a) >> 8
                        px[j + 1] = (px[j + 1] * inv + cg * a) >> 8
                        px[j + 2] = (px[j + 2] * inv + cb * a) >> 8
        else:
            for yy in range(bh):
                gy = y0 + yy
                row = gy * w3 + x0 * 3
                mb = yy * bw
                gb = gy * W
                for xx in range(bw):
                    a = m[mb + xx]
                    if not a:
                        continue
                    c = clip[gb + x0 + xx]
                    if not c:
                        continue
                    a = (a * c) >> 8
                    if ca != 255:
                        a = (a * ca) >> 8
                    if not a:
                        continue
                    j = row + xx * 3
                    inv = 255 - a
                    px[j] = (px[j] * inv + cr * a) >> 8
                    px[j + 1] = (px[j + 1] * inv + cg * a) >> 8
                    px[j + 2] = (px[j + 2] * inv + cb * a) >> 8

    # ---- filled shapes ----------------------------------------------------
    def fill_poly(self, pts, color, alpha=255, clip=None):
        if len(pts) < 3:
            return
        b = raster_mask(pts)
        if b is None:
            return
        self.blend_mask(b, None, color, alpha, clip)

    def stroke(self, pts, color, width, clip=None, caps=True):
        if len(pts) < 2 or width <= 0:
            return
        w = float(width)
        poly = taper_polygon(pts, w, w) if len(pts) == 2 else taper_polygon(pts, w, w)
        self.fill_poly(poly, color, clip=clip)
        if caps and w > 1.5:
            r = w * 0.5
            for p in (pts[0], pts[-1]):
                self.fill_poly(ellipse_poly((p[0] - r, p[1] - r, p[0] + r, p[1] + r), 14),
                               color, clip=clip)

    def stroke_closed(self, pts, color, width, clip=None):
        if len(pts) < 3 or width <= 0:
            return
        n = len(pts)
        for i in range(n):
            a = pts[i]
            b = pts[(i + 1) % n]
            self.fill_poly(taper_polygon([a, b], width, width), color, clip=clip)

    def ell(self, box, fill=None, outline=None, width=0.0, clip=None):
        p = ellipse_poly(box, 48)
        if fill is not None:
            self.fill_poly(p, fill, clip=clip)
        if outline is not None and width > 0:
            self.stroke_closed(p, outline, width, clip=clip)

    def poly(self, pts, fill=None, outline=None, width=0.0, clip=None):
        if fill is not None:
            self.fill_poly(pts, fill, clip=clip)
        if outline is not None and width > 0:
            self.stroke_closed(pts, outline, width, clip=clip)

    def rrect(self, box, radius, fill=None, outline=None, width=0.0, clip=None):
        p = rrect_pts(box, radius)
        self.poly(p, fill, outline, width, clip)

    def rect(self, box, fill=None, outline=None, width=0.0, radius=0.0, clip=None):
        p = rrect_pts(box, radius) if radius > 0 else [
            (box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])]
        self.poly(p, fill, outline, width, clip)

    def arc(self, box, start, end, color, width, clip=None):
        self.stroke(arc_pts(box, start, end, 44), color, width, clip=clip)

    # ---- analytic soft light ---------------------------------------------
    def soft_ellipse(self, cx, cy, rx, ry, color, alpha=255, soft=30.0,
                     clip=None, mode="normal"):
        """A soft-edged elliptical light/shadow patch.

        `soft` is the Gaussian sigma in pixels that the original blurred the
        ellipse by; the falloff outside the ellipse edge matches it.
        mode: "normal" (paint over), "add" (additive light) or "screen".
        """
        if rx <= 0 or ry <= 0:
            return
        R = max(rx, ry) + soft * 2.4
        x0 = max(0, int(cx - R) - 1)
        x1 = min(W, int(cx + R) + 2)
        y0 = max(0, int(cy - R) - 1)
        y1 = min(H, int(cy + R) + 2)
        if x1 <= x0 or y1 <= y0:
            return
        cr, cg, cb, ca = _rgba(color)
        ca = ca * alpha // 255
        if ca <= 0:
            return
        inv_rx = 1.0 / rx
        inv_ry = 1.0 / ry
        rmean = (rx + ry) * 0.5
        fsoft = rmean / max(1e-4, soft)
        px = self.px
        w3 = W * 3
        for yy in range(y0, y1):
            dy = (yy - cy) * inv_ry
            dy2 = dy * dy
            row = yy * w3
            base = yy * W
            for xx in range(x0, x1):
                dx = (xx - cx) * inv_rx
                d2 = dx * dx + dy2
                if d2 <= 1.0:
                    a = 1.0
                else:
                    t = (math.sqrt(d2) - 1.0) * fsoft
                    a = math.exp(-t * t)
                    if a < 0.004:
                        continue
                if clip is not None:
                    c = clip[base + xx]
                    if not c:
                        continue
                    a *= c * (1.0 / 255.0)
                aa = int(a * ca)
                if aa <= 0:
                    continue
                j = row + xx * 3
                if mode == "add":
                    px[j] = min(255, px[j] + (cr * aa) // 255)
                    px[j + 1] = min(255, px[j + 1] + (cg * aa) // 255)
                    px[j + 2] = min(255, px[j + 2] + (cb * aa) // 255)
                elif mode == "screen":
                    px[j] = px[j] + ((255 - px[j]) * aa * cr) // 65025
                    px[j + 1] = px[j + 1] + ((255 - px[j + 1]) * aa * cg) // 65025
                    px[j + 2] = px[j + 2] + ((255 - px[j + 2]) * aa * cb) // 65025
                else:
                    aaa = 255 if aa > 255 else aa
                    inv = 255 - aaa
                    px[j] = (px[j] * inv + cr * aaa) >> 8
                    px[j + 1] = (px[j + 1] * inv + cg * aaa) >> 8
                    px[j + 2] = (px[j + 2] * inv + cb * aaa) >> 8

    def add_glow(self, mask, bbox, color, gain=1.0, factor=4, radius=2):
        """Additive glow: downsample a coverage mask, blur it, add it back."""
        x0, y0, x1, y1 = bbox
        x0 = max(0, x0); y0 = max(0, y0)
        x1 = min(W, x1); y1 = min(H, y1)
        bw, bh = x1 - x0, y1 - y0
        if bw <= 0 or bh <= 0:
            return
        f = factor
        sw = (bw + f - 1) // f
        sh = (bh + f - 1) // f
        small = [[0.0] * sw for _ in range(sh)]
        inv = 1.0 / (f * f)
        for sy in range(sh):
            yb = y0 + sy * f
            ye = min(y1, yb + f)
            dst = small[sy]
            for sx in range(sw):
                xb = x0 + sx * f
                xe = min(x1, xb + f)
                s = 0.0
                for yy in range(yb, ye):
                    base = yy * W
                    for xx in range(xb, xe):
                        s += mask[base + xx]
                dst[sx] = s * inv
        # separable box blur, `radius` passes
        for _ in range(radius):
            tmp = [[0.0] * sw for _ in range(sh)]
            for sy in range(sh):
                row = small[sy]
                out = tmp[sy]
                acc = 0.0
                # simple running sum with clamp
                for sx in range(sw):
                    a0 = sx - 1
                    a1 = sx + 1
                    if a0 < 0:
                        a0 = 0
                    if a1 >= sw:
                        a1 = sw - 1
                    out[sx] = (row[a0] + row[sx] + row[a1]) / 3.0
            tmp2 = [[0.0] * sw for _ in range(sh)]
            for sy in range(sh):
                y0s = sy - 1
                y1s = sy + 1
                if y0s < 0:
                    y0s = 0
                if y1s >= sh:
                    y1s = sh - 1
                r0 = tmp[y0s]
                r1 = tmp[sy]
                r2 = tmp[y1s]
                out = tmp2[sy]
                for sx in range(sw):
                    out[sx] = (r0[sx] + r1[sx] + r2[sx]) / 3.0
            small = tmp2
        cr, cg, cb, ca = _rgba(color)
        px = self.px
        w3 = W * 3
        for yy in range(y0, y1):
            fy = (yy - y0) / float(f)
            iy = int(fy)
            if iy > sh - 2:
                iy = sh - 2 if sh > 1 else 0
            wy = fy - iy
            if iy < 0:
                iy = 0
                wy = 0.0
            yA = small[iy]
            yB = small[min(sh - 1, iy + 1)]
            row = yy * w3
            for xx in range(x0, x1):
                fx = (xx - x0) / float(f)
                ix = int(fx)
                if ix > sw - 2:
                    ix = sw - 2 if sw > 1 else 0
                wx = fx - ix
                if ix < 0:
                    ix = 0
                    wx = 0.0
                v = (yA[ix] * (1 - wx) + yA[min(sw - 1, ix + 1)] * wx) * (1 - wy) \
                    + (yB[ix] * (1 - wx) + yB[min(sw - 1, ix + 1)] * wx) * wy
                if v <= 0.5:
                    continue
                aa = int(v * gain * ca / 255.0)
                if aa <= 0:
                    continue
                if aa > 255:
                    aa = 255
                j = row + xx * 3
                px[j] = min(255, px[j] + (cr * aa) // 255)
                px[j + 1] = min(255, px[j + 1] + (cg * aa) // 255)
                px[j + 2] = min(255, px[j + 2] + (cb * aa) // 255)

    def fill_gradient(self, pts, color_fn, alpha=255):
        """Fill a polygon with a per-pixel colour function."""
        b = raster_mask(pts)
        if b is None:
            return
        x0, y0, bw, bh, m = b
        px = self.px
        w3 = W * 3
        for yy in range(bh):
            gy = y0 + yy
            row = gy * w3 + x0 * 3
            mb = yy * bw
            for xx in range(bw):
                a = m[mb + xx]
                if not a:
                    continue
                if alpha != 255:
                    a = (a * alpha) >> 8
                r, g, bl = color_fn(x0 + xx, gy)
                j = row + xx * 3
                if a == 255:
                    px[j] = r
                    px[j + 1] = g
                    px[j + 2] = bl
                else:
                    inv = 255 - a
                    px[j] = (px[j] * inv + r * a) >> 8
                    px[j + 1] = (px[j + 1] * inv + g * a) >> 8
                    px[j + 2] = (px[j + 2] * inv + bl * a) >> 8

    # ---- image load / save ----------------------------------------------
    def write_png(self, path):
        raw = bytearray()
        stride = W * 3
        px = self.px
        for y in range(H):
            raw.append(0)
            raw += px[y * stride:(y + 1) * stride]
        comp = zlib.compress(bytes(raw), 6)
        ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
            f.write(_png_chunk(b"IHDR", ihdr))
            f.write(_png_chunk(b"IDAT", comp))
            f.write(_png_chunk(b"IEND", b""))


def _png_chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def mask_of(polys):
    """Union of polygons into one full-resolution coverage mask."""
    m = bytearray(W * H)
    for pts in polys:
        b = raster_mask(pts)
        if b is None:
            continue
        x0, y0, bw, bh, sub = b
        for yy in range(bh):
            src = yy * bw
            dst = (y0 + yy) * W + x0
            for xx in range(bw):
                v = sub[src + xx]
                if v > m[dst + xx]:
                    m[dst + xx] = v
    return m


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


def draw_bitmap_text(c, x_left, y_top, s, cell_h, color, tracking=1.1,
                     align="left", xf=None):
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
                    box = (cx + rx * scale, y_top + ry * scale,
                           cx + rx2 * scale - 0.4, y_top + (ry + 1) * scale - 0.4)
                    if xf is None:
                        c.rect(box, fill=color)
                    else:
                        x0, y0, x1, y1 = box
                        c.fill_poly([xf((x0, y0)), xf((x1, y0)),
                                     xf((x1, y1)), xf((x0, y1))], color)
                    rx = rx2
                else:
                    rx += 1
        cx += step
    return cx - x_left


def mask_add(mask, pts):
    """Rasterise a polygon and OR it into a full-resolution mask."""
    b = raster_mask(pts)
    if b is None:
        return
    x0, y0, bw, bh, sub = b
    for yy in range(bh):
        src = yy * bw
        dst = (y0 + yy) * W + x0
        for xx in range(bw):
            v = sub[src + xx]
            if v > mask[dst + xx]:
                mask[dst + xx] = v


def draw_gibberish(c, x0, y0, x1, y1, rnd, palette, line_h=25.0, xf=None, mask=None):
    """Font-free fake code: lines of bright strokes that read as typed junk.

    With `mask`, the glyphs are ORed into that coverage mask instead of drawn
    (used to build the phosphor glow before the crisp text goes on top).
    """
    def box(a, b, cc, d, r):
        if mask is None:
            if xf is None:
                c.rect((a, b, cc, d), fill=col, radius=r)
            else:
                c.fill_poly([xf((a, b)), xf((cc, b)), xf((cc, d)), xf((a, d))], col)
        else:
            if xf is None:
                mask_add(mask, rrect_pts((a, b, cc, d), r, 3))
            else:
                mask_add(mask, [xf((a, b)), xf((cc, b)), xf((cc, d)), xf((a, d))])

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
                box(x, base - h, x + w, base, 0.8)
                x += w + rnd.uniform(3, 5)
            elif r < 0.28:                                 # bracket [ ]
                w = rnd.uniform(3.0, 4.0)
                h = rnd.uniform(13, 16)
                box(x, base - h, x + w, base, 0.6)
                box(x, base - h, x + w * 3.2, base - h + 3, 0.6)
                box(x, base - 3, x + w * 3.2, base, 0.6)
                x += w * 3.2 + 4
            elif r < 0.36:                                 # dots / colon
                box(x, base - 4, x + 4, base, 0.8)
                x += 4 + 3
                if rnd.random() < 0.6:
                    box(x, base - 4, x + 4, base, 0.8)
                    x += 4 + 3
            else:                                          # a word of bar glyphs
                n = rnd.randint(2, 5)
                for _ in range(n):
                    w = rnd.uniform(3, 15)
                    top = base - rnd.uniform(5.5, 8.5)
                    box(x, top, x + w, base, 0.8)
                    x += w + rnd.uniform(2.5, 4.5)
                x += rnd.uniform(3, 7)
        y += line_h


# --------------------------------------------------------------------------
# 1. Background: warm dark room, sunburst, monitor bloom
# --------------------------------------------------------------------------

def build_background(c):
    """Paint a dim warm room with a poster sunburst behind the cat's head."""
    rnd = random.Random(SEED)

    # sunburst rays at half resolution (smooth field), upsampled to full
    half = W // 2
    bx, by = 0.38 * W, 0.40 * H
    rays_s = array.array("f", bytes(4 * half * half))
    inv62 = 1.0 / (0.62 * W)
    for j in range(half):
        y = (j + 0.5) * 2.0
        dy = y - by
        for i in range(half):
            x = (i + 0.5) * 2.0
            ang = math.atan2(dy, x - bx)
            r = 0.5 + 0.5 * math.cos(ang * 26.0)
            r = r * r * r
            rd = math.hypot(x - bx, dy) * inv62
            rays_s[j * half + i] = r * math.exp(-rd * rd * 1.7)

    rays = array.array("f", bytes(4 * W * H))
    for y in range(H):
        fy = y * 0.5 - 0.5
        iy = int(math.floor(fy))
        if iy < 0:
            iy = 0
        wy = fy - iy
        if iy > half - 2:
            iy = half - 2
            wy = 1.0 if iy == half - 2 else 0.0
        j0 = iy * half
        j1 = j0 + half
        base = y * W
        for x in range(W):
            fx = x * 0.5 - 0.5
            ix = int(math.floor(fx))
            if ix < 0:
                ix = 0
            wx = fx - ix
            if ix > half - 2:
                ix = half - 2
            a = rays_s[j0 + ix] * (1 - wx) + rays_s[j0 + ix + 1] * wx
            b = rays_s[j1 + ix] * (1 - wx) + rays_s[j1 + ix + 1] * wx
            rays[base + x] = a * (1 - wy) + b * wy

    # per-axis factors
    top = (0.175, 0.093, 0.062)
    bot = (0.040, 0.022, 0.018)
    gcx, gcy = 0.80 * W, 0.30 * H
    gsx = 1.0 / (0.72 * W)
    gx = [math.exp(-(((x - gcx) * gsx) ** 2) * 2.4) for x in range(W)]
    gy = [math.exp(-(((y - gcy) * gsx) ** 2) * 2.4) for y in range(H)]
    # corner accents
    csx = 1.0 / (0.85 * W)
    corners = ((-0.05, 1.05), (0.05, 0.02))
    ccx = []
    ccy = []
    for (px, py) in corners:
        ccx.append([math.exp(-(((x - px * W) * csx) ** 2) * 3.0) for x in range(W)])
        ccy.append([math.exp(-(((y - py * H) * csx) ** 2) * 3.0) for y in range(H)])
    vxs = [((x / (W - 1.0) - 0.5) * 1.15) ** 2 for x in range(W)]
    vys = [((y / (H - 1.0) - 0.48) * 1.10) ** 2 for y in range(H)]

    px = c.px
    for y in range(H):
        ny = y / (H - 1.0)
        t = ny ** 1.25
        br = top[0] * (1 - t) + bot[0] * t
        bg = top[1] * (1 - t) + bot[1] * t
        bb = top[2] * (1 - t) + bot[2] * t
        gyv = gy[y]
        c1y = ccy[0][y]
        c2y = ccy[1][y]
        vy = vys[y]
        base = y * W * 3
        rb = y * W
        for x in range(W):
            gl = gx[x] * gyv
            crn = ccx[0][x] * c1y + ccx[1][x] * c2y
            rr = rays[rb + x]
            vd2 = vxs[x] + vy
            vig = 1.0 - vd2 * 1.05
            if vig < 0.0:
                vig = 0.0
            k = 0.30 + 0.70 * vig
            r = (br + gl * 0.36 + rr * 0.20 - crn * 0.035) * k
            g = (bg + gl * 0.20 + rr * 0.115 - crn * 0.012) * k
            b = (bb + gl * 0.075 + rr * 0.045 + crn * 0.02) * k
            j = base + x * 3
            px[j] = 0 if r < 0 else (255 if r > 1 else int(r * 255 + 0.5))
            px[j + 1] = 0 if g < 0 else (255 if g > 1 else int(g * 255 + 0.5))
            px[j + 2] = 0 if b < 0 else (255 if b > 1 else int(b * 255 + 0.5))
    _log("background")


# --------------------------------------------------------------------------
# 2. Monitor with a glowing screen of gibberish
# --------------------------------------------------------------------------

MON_C = (314.0, 235.0)
MON_ANG = 4.5          # clockwise on screen (matches PIL's rotate(-4.5))
MON_DX, MON_DY = 452.0, 38.0


def mon_xf(p):
    """Monitor-local point -> canvas point (rotated -4.5 deg, placed at 452,38)."""
    a = math.radians(MON_ANG)
    ca, sa = math.cos(a), math.sin(a)
    x = p[0] - MON_C[0]
    y = p[1] - MON_C[1]
    return (452.0 + MON_C[0] + x * ca - y * sa,
            38.0 + MON_C[1] + x * sa + y * ca)


def mon_inv(x, y):
    """Canvas point -> monitor-local point."""
    a = math.radians(-MON_ANG)
    ca, sa = math.cos(a), math.sin(a)
    gx = x - 452.0 - MON_C[0]
    gy = y - 38.0 - MON_C[1]
    return (MON_C[0] + gx * ca - gy * sa, MON_C[1] + gx * sa + gy * ca)


SCREEN_LOCAL = (22.0, 20.0, 606.0, 436.0)


def _rect_sdf(lx, ly, r):
    """Signed distance outside a rounded rect (negative inside)."""
    x0, y0, x1, y1 = r
    cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    hw, hh = (x1 - x0) * 0.5 - 18.0, (y1 - y0) * 0.5 - 18.0
    dx = abs(lx - cx) - hw
    dy = abs(ly - cy) - hh
    if dx < 0:
        dx = 0.0
    if dy < 0:
        dy = 0.0
    return math.hypot(dx, dy) - 18.0


def add_monitor_bloom(c):
    """Additive blue glow around the (rotated) screen - the key light."""
    # bounding box of the screen quad
    corners = [mon_xf((SCREEN_LOCAL[0], SCREEN_LOCAL[1])),
               mon_xf((SCREEN_LOCAL[2], SCREEN_LOCAL[1])),
               mon_xf((SCREEN_LOCAL[2], SCREEN_LOCAL[3])),
               mon_xf((SCREEN_LOCAL[0], SCREEN_LOCAL[3]))]
    x0 = int(min(p[0] for p in corners) - 230)
    x1 = int(max(p[0] for p in corners) + 230)
    y0 = int(min(p[1] for p in corners) - 230)
    y1 = int(max(p[1] for p in corners) + 230)
    x0 = max(0, x0); y0 = max(0, y0)
    x1 = min(W, x1); y1 = min(H, y1)
    px = c.px
    for y in range(y0, y1):
        row = y * W * 3
        for x in range(x0, x1):
            lx, ly = mon_inv(x, y)
            d = _rect_sdf(lx, ly, SCREEN_LOCAL)
            if d > 220:
                continue
            a1 = math.exp(-((d / 56.0) ** 2)) * 0.85
            a2 = math.exp(-((d / 14.0) ** 2)) * 0.5
            a = a1 + a2
            if a < 0.01:
                continue
            if a > 1.6:
                a = 1.6
            j = row + x * 3
            px[j] = min(255, px[j] + int(a * 0.160 * 255))
            px[j + 1] = min(255, px[j + 1] + int(a * 0.275 * 255))
            px[j + 2] = min(255, px[j + 2] + int(a * 0.344 * 255))
    _log("monitor bloom")


def draw_monitor(c):
    xf = mon_xf

    # --- bezel ------------------------------------------------------------
    bez = rrect_pts((0, 0, 628, 470), 26)
    c.fill_poly([xf(p) for p in bez], (36, 26, 24, 255))
    c.poly([xf(p) for p in rrect_pts((3, 3, 625, 467), 24)], outline=(96, 70, 58, 255), width=2.4)
    c.poly([xf(p) for p in rrect_pts((1, 1, 627, 469), 26)], outline=(18, 11, 10, 255), width=2.0)

    # --- screen gradient ---------------------------------------------------
    sx0, sy0, sx1, sy1 = SCREEN_LOCAL
    sw, sh = sx1 - sx0, sy1 - sy0
    scr = [xf(p) for p in rrect_pts(SCREEN_LOCAL, 14)]
    hot = (0.135, 0.255, 0.335)
    edge = (0.020, 0.045, 0.080)

    def scr_col(x, y):
        lx, ly = mon_inv(x, y)
        nx = (lx - sx0) / (sw - 1.0)
        ny = (ly - sy0) / (sh - 1.0)
        dx = nx - 0.46
        dy = ny - 0.38
        d = math.sqrt(dx * dx + dy * dy * 1.25) / 1.05
        if d > 1.0:
            d = 1.0
        k = 1.0 - 0.22 * ny
        r = (hot[0] * (1 - d) + edge[0] * d) * k
        g = (hot[1] * (1 - d) + edge[1] * d) * k
        b = (hot[2] * (1 - d) + edge[2] * d) * k
        return (int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5))

    c.fill_gradient(scr, scr_col)

    # --- gibberish text ----------------------------------------------------
    palette = [(150, 246, 255, 255), (118, 255, 198, 255), (255, 216, 132, 255),
               (168, 214, 255, 255), (255, 158, 178, 255), (226, 250, 255, 255)]
    # phosphor halo first: build the glyph coverage, glow it additively
    tmask = bytearray(W * H)
    draw_gibberish(c, sx0 + 18, sy0 + 14, sx1 - 14, sy1 - 12,
                   random.Random(77), palette, line_h=25.0, xf=xf, mask=tmask)
    gb = (int(min(p[0] for p in scr)) - 20, int(min(p[1] for p in scr)) - 20,
          int(max(p[0] for p in scr)) + 20, int(max(p[1] for p in scr)) + 20)
    c.add_glow(tmask, gb, (150, 236, 255, 255), gain=0.95, factor=4, radius=2)

    draw_gibberish(c, sx0 + 18, sy0 + 14, sx1 - 14, sy1 - 12,
                   random.Random(77), palette, line_h=25.0, xf=xf)
    # block cursor
    cx0, cy0 = sx0 + 22, sy1 - 46
    c.fill_poly([xf((cx0, cy0)), xf((cx0 + 14, cy0)),
                 xf((cx0 + 14, cy0 + 26)), xf((cx0, cy0 + 26))], (226, 250, 255, 245))

    # --- scanlines ---------------------------------------------------------
    for yy_ in range(int(sy0), int(sy1), 3):
        c.fill_poly([xf((sx0 + 4, yy_)), xf((sx1 - 4, yy_)),
                     xf((sx1 - 4, yy_ + 1)), xf((sx0 + 4, yy_ + 1))], (0, 0, 0, 52))

    # --- glare -------------------------------------------------------------
    c.fill_poly([xf((sx0 + 10, sy1)), xf((sx1 - 90, sy0)),
                 xf((sx1 - 20, sy0)), xf((sx0 + 120, sy1))], (190, 235, 255, 16))

    # glass edge
    c.poly([xf(p) for p in rrect_pts(SCREEN_LOCAL, 14)], outline=(200, 240, 255, 160), width=1.6)

    # --- stand -------------------------------------------------------------
    c.fill_poly([xf((263.8, 468)), xf((364.2, 468)),
                 xf((401.9, 502)), xf((226.1, 502))], (30, 21, 19, 255))
    c.stroke([xf((226.1, 502)), xf((401.9, 502))], (78, 56, 46, 255), 2.0)
    _log("monitor")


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
    """Ellipse approximating where the paw's weight lands on the keys."""
    return ((x - 706.0) / 132.0) ** 2 + ((y - 880.0) / 112.0) ** 2 <= 1.0


def draw_keyboard(c):
    """A warm laptop-style deck with chunky keys, receding in perspective."""
    P00 = (52, 640)
    P10 = (960, 616)
    P11 = (1140, 1046)
    P01 = (-150, 1072)

    c.fill_poly([(-190, 1120), (1200, 1080), (1010, 566), (18, 596)], (52, 38, 36, 255))
    c.poly([(-190, 1120), (1200, 1080), (1010, 566), (18, 596)], outline=(22, 15, 15, 255), width=4.5)
    c.stroke([(22, 600), (1004, 570)], (150, 104, 76, 130), 3.0)
    c.fill_poly([(-190, 1120), (1200, 1080), (1200, 1140), (-190, 1180)], (34, 24, 23, 255))
    c.fill_poly([(8, 612), (1006, 588), (1160, 1054), (-120, 1082)], (28, 20, 20, 255))

    rows = ["1234567890-=", "qwertyuiop[]", "asdfghjkl;'", "zxcvbnm,./"]
    n_rows = len(rows) + 1
    v_edges = [0.03, 0.235, 0.44, 0.645, 0.85, 0.995]

    def draw_key(cu0, cu1, v0, v1, base_rgb, legend, pressed=False):
        gap_u, gap_v = 0.0035, 0.014
        a = bilerp(P00, P10, P11, P01, cu0 + gap_u, v0 + gap_v)
        b = bilerp(P00, P10, P11, P01, cu1 - gap_u, v0 + gap_v)
        cc = bilerp(P00, P10, P11, P01, cu1 - gap_u, v1 - gap_v)
        d_ = bilerp(P00, P10, P11, P01, cu0 + gap_u, v1 - gap_v)
        drop = 7.0 if not pressed else 1.5
        wall = (base_rgb[0] // 3, base_rgb[1] // 3, base_rgb[2] // 3)
        c.fill_poly([a, b, (cc[0], cc[1] + drop), (d_[0], d_[1] + drop)], wall + (255,))
        cap = [a, b, cc, d_] if not pressed else [(p[0], p[1] + 10) for p in (a, b, cc, d_)]
        c.fill_poly(cap, base_rgb + (255,))
        if pressed:
            c.fill_poly([cap[0], cap[1],
                         (cap[1][0], cap[1][1] + 9), (cap[0][0], cap[0][1] + 9)],
                        (6, 4, 4, 220))
            c.stroke([(cap[0][0], cap[0][1] + 10), (cap[1][0], cap[1][1] + 10)],
                     (255, 224, 184, 130), 2.4)
        c.stroke([cap[0], cap[1]], (min(255, base_rgb[0] + 78),
                                    min(255, base_rgb[1] + 66),
                                    min(255, base_rgb[2] + 52), 255), 2.4)
        c.stroke([cap[0], cap[3]], (min(255, base_rgb[0] + 30),
                                    min(255, base_rgb[1] + 24), base_rgb[2] + 16, 210), 1.8)
        c.stroke([cap[3], cap[2]], (base_rgb[0] // 2, base_rgb[1] // 2, base_rgb[2] // 2, 255), 2.6)
        c.stroke([cap[1], cap[2]], (max(0, base_rgb[0] // 2 - 10),
                                    max(0, base_rgb[1] // 2 - 10),
                                    max(0, base_rgb[2] // 2 - 6), 230), 2.0)
        if legend:
            mx = sum(p[0] for p in cap) / 4.0
            my = sum(p[1] for p in cap) / 4.0
            bright = base_rgb[0] > 112
            tc = (26, 16, 14, 240) if bright else (245, 238, 228, 235)
            draw_bitmap_text(c, mx, my - 8.5, legend, 17.0, tc, align="center")

    for r, chars in enumerate(rows):
        v0, v1 = v_edges[r], v_edges[r + 1]
        n = len(chars)
        u0 = 0.038
        span = (0.962 - 0.038) / n
        for i in range(n):
            cu0 = u0 + i * span
            cu1 = cu0 + span
            mid_u = (cu0 + cu1) * 0.5
            lit = 0.30 + 0.70 * smoothstep(mid_u * 0.92)
            depth = 1.0 - 0.24 * (r / max(1, n_rows))
            base = (int(clamp(58 + 96 * lit * depth, 0, 255)),
                    int(clamp(50 + 84 * lit * depth, 0, 255)),
                    int(clamp(50 + 80 * lit * depth, 0, 255)))
            cx_, cy_ = bilerp(P00, P10, P11, P01, mid_u, (v0 + v1) * 0.5)
            pressed = paw_press_zone(cx_, cy_)
            if pressed:
                base = (int(base[0] * 0.44), int(base[1] * 0.44), int(base[2] * 0.50))
            draw_key(cu0, cu1, v0, v1, base, chars[i], pressed)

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

    # cool screen-light wash across the right side of the keys (soft ramp)
    px = c.px
    for y in range(540, H):
        row = y * W * 3
        for x in range(500, W):
            t = (x - 500) / 220.0
            if t > 1.0:
                t = 1.0
            if t <= 0.0:
                continue
            a = t * 0.20
            j = row + x * 3
            px[j] = px[j] + int((255 - px[j]) * a * 0.47)
            px[j + 1] = px[j + 1] + int((255 - px[j + 1]) * a * 0.77)
            px[j + 2] = px[j + 2] + int((255 - px[j + 2]) * a * 0.96)
    # darken the outer edges of the deck with a soft ramp
    for x in range(0, 140):
        a = 120 * (1.0 - x / 140.0)
        if a <= 0:
            continue
        f = (255 - int(a)) / 255.0
        for y in range(560, H):
            j = (y * W + x) * 3
            px[j] = int(px[j] * f)
            px[j + 1] = int(px[j + 1] * f)
            px[j + 2] = int(px[j + 2] * f)
    for x in range(964, W):
        a = 70 * (1.0 - (W - x - 1) / 60.0)
        if a <= 0:
            continue
        f = (255 - int(a)) / 255.0
        for y in range(560, H):
            j = (y * W + x) * 3
            px[j] = int(px[j] * f)
            px[j + 1] = int(px[j + 1] * f)
            px[j + 2] = int(px[j + 2] * f)
    _log("keyboard")


# --------------------------------------------------------------------------
# 4. The cat
# --------------------------------------------------------------------------

FUR = (222, 132, 58, 255)
FUR_LIT = (250, 186, 108, 255)
FUR_MID = (196, 108, 44, 255)
FUR_DARK = (146, 70, 26, 255)
FUR_DEEP = (84, 36, 14, 255)
CREAM = (247, 228, 199, 255)
INK = (40, 21, 14, 255)
PINK = (233, 148, 148, 255)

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

CAT_TILT = 4.0          # clockwise on screen (matches PIL's rotate(-4.0))
CAT_PIVOT = (390.0, 520.0)


def _cat_rot(pts):
    return rot_pts(pts, CAT_PIVOT[0], CAT_PIVOT[1], CAT_TILT)


def fringe(c, poly, n, lmin, lmax, color_lit, color_dark, seed=1, w0=8.0,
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
        px_, py_ = -uy, ux
        bend = rnd.uniform(-0.35, 0.35) * L
        mid = (x + ux * L * 0.55 + px_ * bend, y + uy * L * 0.55 + py_ * bend)
        tip = (x + ux * L + rnd.uniform(-3, 3), y + uy * L + rnd.uniform(-3, 3))
        pts = catmull_rom_open([(x, y), mid, tip], 6)
        col = color_lit if x > sx else color_dark
        c.fill_poly(taper_polygon(pts, w * 2.0, 0.6), col)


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


def fur_strokes(c, mask, box, n, colors, length, width, flow="radial",
                center=HEAD_C, seed=1, opacity=1.0):
    rnd = random.Random(seed)
    x0, y0, x1, y1 = box
    placed = 0
    attempts = 0
    alpha = int(255 * opacity)
    while placed < n and attempts < n * 8:
        attempts += 1
        x = rnd.uniform(x0, x1)
        y = rnd.uniform(y0, y1)
        ix = int(clamp(x, 0, W - 1))
        iy = int(clamp(y, 0, H - 1))
        if mask[iy * W + ix] < 140:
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
        w = rnd.uniform(*width)
        c.fill_poly(taper_polygon([(x, y), (x2, y2)], w, w), col, alpha=alpha, clip=mask)


def draw_cat_shadow(c):
    cx, cy = _cat_rot([(410.0, 855.0)])[0]
    c.soft_ellipse(cx, cy, 290, 155, (0, 0, 0, 150), soft=34.0)
    _log("cat shadow")


def draw_cat(c):
    R = _cat_rot

    # ---- contact shadows on the keyboard ---------------------------------
    for (box, col, blur) in [((150, 730, 660, 1050), (14, 7, 4, 150), 30.0),
                             ((620, 880, 900, 1050), (10, 5, 3, 190), 30.0)]:
        cx = (box[0] + box[2]) * 0.5
        cy = (box[1] + box[3]) * 0.5
        rx = (box[2] - box[0]) * 0.5
        ry = (box[3] - box[1]) * 0.5
        px_, py_ = R([(cx, cy)])[0]
        c.soft_ellipse(px_, py_, rx, ry, col, soft=blur)

    # ---- silhouette polygons (unrotated -> rotated) -----------------------
    body = R(catmull_rom_closed(BODY_PTS, 16))
    head = R(catmull_rom_closed(HEAD_PTS, 20))
    ear_l = R(catmull_rom_closed(EAR_L, 16))
    ear_r = R(catmull_rom_closed(EAR_R, 16))
    ruff = R(catmull_rom_closed(RUFF_PTS, 16))
    limb = R(limb_polygon([(498, 794), (546, 832), (598, 862), (644, 882), (676, 892)],
                          [76, 72, 64, 55, 46]))

    # paw geometry (built in local space, then rotated)
    PALM_C = (700, 870)
    BEANS = [(646, 21), (684, 26), (725, 24), (762, 19)]
    BY = 896.0
    outline = [(786, 886), (792, 862), (776, 836), (744, 818), (700, 812),
               (656, 818), (624, 836), (610, 862), (615, 884)]
    for (bx, r) in BEANS:
        for k in range(23):
            phi = math.radians(202.0 - 224.0 * k / 22.0)
            outline.append((bx + r * math.cos(phi), BY + r * math.sin(phi)))
    outline += [(783, 882), (789, 872)]
    _a = math.radians(-8.0)
    _ca, _sa = math.cos(_a), math.sin(_a)

    def _prot(p):
        x = p[0] - PALM_C[0]
        y = p[1] - PALM_C[1]
        return (PALM_C[0] + x * _ca - y * _sa, PALM_C[1] + x * _sa + y * _ca)

    paw_local = catmull_rom_closed([_prot(p) for p in outline], 3)
    paw = R(paw_local)

    muzzle_polys = [R(ellipse_poly(box, 48))
                    for box in ((242, 456, 398, 632), (384, 452, 542, 628), (304, 502, 488, 660))]
    cat_mask = mask_of([body, head, ear_l, ear_r, ruff, limb, paw] + muzzle_polys)
    head_mask = mask_of([head])
    ruff_mask = mask_of([ruff])
    paw_mask = mask_of([paw])

    # ---- body -------------------------------------------------------------
    c.fill_poly(body, FUR)
    c.stroke_closed(body, INK, 5.0)

    # ---- ears (behind head, clipped to above the skull) -------------------
    for ear in (EAR_L, EAR_R):
        er = R(catmull_rom_closed(ear, 16))
        c.fill_poly(er, FUR)
        c.stroke_closed(er, INK, 5.0)
        cx = sum(p[0] for p in ear) / len(ear)
        cy = sum(p[1] for p in ear) / len(ear)
        inner = [(cx + (x - cx) * 0.60, cy + (y - cy) * 0.58 + 10) for (x, y) in ear]
        pinner = R(catmull_rom_closed(inner, 14))
        c.fill_poly(pinner, PINK)
        c.stroke_closed(pinner, (150, 74, 74, 255), 2.2)
        shade = [(cx + (x - cx) * 0.40, cy + (y - cy) * 0.38 - 8) for (x, y) in ear]
        c.fill_poly(R(catmull_rom_closed(shade, 12)), (204, 114, 118, 190))

    # ---- head -------------------------------------------------------------
    c.fill_poly(head, FUR)
    c.stroke_closed(head, INK, 5.4)
    fringe(c, head, 130, 3, 9, (246, 178, 102, 255), (168, 86, 36, 255), seed=7, w0=3.2)

    # ---- chest ruff -------------------------------------------------------
    c.fill_poly(ruff, (241, 217, 186, 255))
    # soft interior shadow (clipped to the ruff)
    cx, cy = R([(359.0, 911.0)])[0]
    c.soft_ellipse(cx, cy, 111, 159, (176, 132, 92, 150), soft=40.0, clip=ruff_mask)
    fringe(c, ruff, 150, 3, 17, (250, 230, 202, 255), (212, 180, 146, 255), seed=43, w0=3.8)
    c.stroke_closed(ruff, (172, 130, 94, 110), 1.6)

    # ---- foreleg ----------------------------------------------------------
    c.fill_poly(limb, FUR)
    fringe(c, limb, 26, 3, 7, FUR_LIT, FUR_MID, seed=42, w0=3.0)
    for k in range(14):
        t = k / 13.0
        cx = 498 + (676 - 498) * t
        cy = 794 + (892 - 794) * t
        r = lerp(76, 46, t)
        c.stroke(R([(cx - r * 0.50, cy - 6), (cx - r * 0.45, cy + 16)]), FUR_MID, 1.7)
        c.stroke(R([(cx + r * 0.20, cy - 8), (cx + r * 0.26, cy + 14)]), FUR_LIT, 1.4)
    # shading under the limb + occlusion at the chest
    cx, cy = R([(604.0, 898.0)])[0]
    c.soft_ellipse(cx, cy, 102, 42, (108, 44, 10, 130), soft=16.0, clip=cat_mask)
    cx, cy = R([(518.0, 798.0)])[0]
    c.soft_ellipse(cx, cy, 48, 38, (70, 28, 8, 105), soft=22.0, clip=cat_mask)

    # ---- muzzle -----------------------------------------------------------
    for mp in muzzle_polys:
        c.fill_poly(mp, CREAM)

    # ---- eyes -------------------------------------------------------------
    def eye(cx, cy, w, h, look):
        c.fill_poly(R(ellipse_poly((cx - w / 2 - 12, cy - h / 2 - 14,
                                    cx + w / 2 + 12, cy + h / 2 + 14), 40)),
                    (146, 74, 32, 110))
        c.fill_poly(R(ellipse_poly((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), 56)),
                    (250, 247, 238, 255))
        c.fill_poly(R(ellipse_poly((cx - w / 2 + 6, cy - h / 2 + 4,
                                    cx + w / 2 - 6, cy + h * 0.20), 48)),
                    (222, 202, 180, 128))
        iw, ih = w * 0.72, h * 0.86
        c.fill_poly(R(ellipse_poly((cx - iw / 2 + look, cy - ih / 2,
                                    cx + iw / 2 + look, cy + ih / 2), 48)),
                    (210, 136, 50, 255))
        c.stroke_closed(R(ellipse_poly((cx - iw / 2 + look, cy - ih / 2,
                                        cx + iw / 2 + look, cy + ih / 2), 48)),
                        (132, 70, 22, 255), 2.4)
        for k in range(14):
            a = math.tau * k / 14.0
            r0, r1 = iw * 0.22, iw * 0.46
            c.stroke(R([(cx + look + math.cos(a) * r0, cy + math.sin(a) * r0 * 1.15),
                        (cx + look + math.cos(a) * r1, cy + math.sin(a) * r1 * 1.15)]),
                     (238, 176, 86, 90), 1.6, caps=False)
        pr = min(w, h) * 0.255
        c.fill_poly(R(ellipse_poly((cx - pr + look, cy - pr * 1.14,
                                    cx + pr + look, cy + pr * 1.14), 40)),
                    (14, 10, 10, 255))
        c.fill_poly(R(ellipse_poly((cx - pr * 0.70 + look, cy - pr * 0.80,
                                    cx - pr * 0.12 + look, cy - pr * 0.18), 32)),
                    (255, 255, 255, 255))
        c.fill_poly(R(ellipse_poly((cx + pr * 0.22 + look, cy + pr * 0.30,
                                    cx + pr * 0.62 + look, cy + pr * 0.72), 32)),
                    (255, 244, 220, 235))
        # soft eyelid shadow
        box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        c.stroke(R(arc_pts(box, 194, 346, 24)), (92, 44, 18, 165), 11.0)
        c.stroke(R(arc_pts(box, 206, 334, 24)), (118, 56, 22, 130), 2.6)
        c.stroke(R(arc_pts(box, 10, 170, 24)), (204, 160, 122, 175), 2.0)

    eye(304, 410, 156, 142, 2)
    eye(494, 402, 152, 138, -3)

    # ---- nose -------------------------------------------------------------
    c.fill_poly(R([(374, 488), (426, 488), (400, 518)]), PINK)
    c.stroke_closed(R([(374, 488), (426, 488), (400, 518)]), (146, 74, 76, 255), 2.2)
    c.fill_poly(R(ellipse_poly((382, 500, 396, 512), 24)), (255, 214, 214, 150))

    # ---- mouth ------------------------------------------------------------
    c.stroke(R([(400, 516), (400, 534)]), INK, 3.4)
    c.fill_poly(R(ellipse_poly((367, 530, 433, 582), 44)), (74, 32, 28, 255))
    c.stroke_closed(R(ellipse_poly((367, 530, 433, 582), 44)), INK, 3.2)
    c.fill_poly(R(ellipse_poly((380, 556, 420, 584), 32)), (212, 120, 124, 255))
    c.stroke(R(arc_pts((367, 530, 433, 582), 18, 162, 20)), (178, 120, 104, 200), 2.0)

    # ---- chin shadow ------------------------------------------------------
    cx, cy = R([(400.0, 595.0)])[0]
    c.soft_ellipse(cx, cy, 44, 17, (150, 100, 66, 120), soft=7.0, clip=cat_mask)

    # ---- tabby stripes ----------------------------------------------------
    def stripe(pts, w0, w1, col=FUR_DARK):
        c.fill_poly(R(taper_polygon(catmull_rom_open(pts, 10), w0, w1)), col)

    stripe([(352, 266), (346, 304), (352, 334)], 11, 4)
    stripe([(392, 256), (388, 298), (392, 330)], 13, 4)
    stripe([(432, 266), (438, 304), (432, 334)], 11, 4)
    for side in (-1, 1):
        for (yy, ln) in [(332, 58), (372, 72), (412, 68)]:
            x0 = 390 + side * 198
            stripe([(x0, yy), (x0 + side * ln * 0.55, yy + 10),
                    (x0 + side * ln, yy + 26)], 11, 3)
            x0b = 390 + side * 194
            stripe([(x0b, yy + 42), (x0b + side * ln * 0.48, yy + 54),
                    (x0b + side * ln * 0.88, yy + 72)], 9, 3)
    for side in (-1, 1):
        for (yy, ln) in [(742, 70), (800, 78), (862, 74)]:
            x0 = 390 + side * 132
            stripe([(x0, yy), (x0 + side * ln * 0.5, yy + 14),
                    (x0 + side * ln * 0.9, yy + 34)], 16, 4, (150, 74, 28, 255))
            x0b = 390 + side * 120
            stripe([(x0b, yy + 46), (x0b + side * ln * 0.46, yy + 62),
                    (x0b + side * ln * 0.82, yy + 84)], 13, 4, (150, 74, 28, 255))

    # ---- whiskers ---------------------------------------------------------
    for side, sx in [(-1, 268), (1, 520)]:
        for i, (dy, ln, curve) in enumerate([(-0.34, 132, -16), (-0.10, 158, -6),
                                             (0.14, 148, 6), (0.34, 122, 16)]):
            by = 544 + i * 5
            pts = catmull_rom_open([(sx, by),
                                    (sx + side * ln * 0.5, by + dy * ln * 0.5 + curve * side),
                                    (sx + side * ln, by + dy * ln)], 12)
            c.stroke(R(pts), (255, 250, 238, 205), 2.8)
            pts2 = catmull_rom_open([(sx, by + 3),
                                     (sx + side * ln * 0.48, by + 3 + dy * ln * 0.48 + curve * side),
                                     (sx + side * ln * 0.96, by + 3 + dy * ln * 0.96)], 12)
            c.stroke(R(pts2), (118, 76, 50, 90), 1.3)

    # ---- form shadows, clipped to the cat ---------------------------------
    cx, cy = R([(244.0, 550.0)])[0]
    c.soft_ellipse(cx, cy, 148, 190, (64, 26, 8, 150), soft=58.0, clip=cat_mask)
    cx, cy = R([(305.0, 860.0)])[0]
    c.soft_ellipse(cx, cy, 165, 220, (46, 20, 6, 135), soft=58.0, clip=cat_mask)
    cx, cy = R([(395.0, 675.0)])[0]
    c.soft_ellipse(cx, cy, 145, 85, (60, 24, 8, 130), soft=38.0, clip=cat_mask)

    # ---- rim lights -------------------------------------------------------
    hp = catmull_rom_closed(HEAD_PTS, 20)
    bp = catmull_rom_closed(BODY_PTS, 16)
    c.stroke(R(hp[52:126]), (150, 212, 250, 200), 10)
    c.stroke(R(catmull_rom_closed(EAR_R, 16)[0:22]), (146, 208, 248, 175), 7)
    c.stroke(R(bp[int(len(bp) * 0.42):int(len(bp) * 0.62)]), (142, 202, 244, 150), 8)
    c.stroke(R(hp[176:236]), (255, 176, 112, 95), 7)
    c.stroke(R(catmull_rom_closed(EAR_L, 16)[16:34]), (255, 176, 112, 80), 5)
    c.stroke(R(bp[int(len(bp) * 0.74):int(len(bp) * 0.90)]), (255, 172, 108, 75), 6)

    # ---- cool light spilling from the monitor ----------------------------
    cx, cy = R([(560.0, 845.0)])[0]
    c.soft_ellipse(cx, cy, 140, 205, (120, 200, 250, 40), soft=50.0, clip=cat_mask, mode="screen")
    cx, cy = R([(585.0, 475.0)])[0]
    c.soft_ellipse(cx, cy, 115, 145, (130, 205, 250, 27), soft=50.0, clip=cat_mask, mode="screen")

    # ---- fur texture ------------------------------------------------------
    fur_strokes(c, cat_mask, (170, 260, 620, 630), 1700,
                [FUR_LIT, FUR_MID, FUR_DARK], (4, 11), (0.8, 1.9),
                flow="radial", center=HEAD_C, seed=11, opacity=0.40)
    fur_strokes(c, cat_mask, (110, 640, 690, 1024), 900,
                [FUR_LIT, FUR_MID, FUR_DARK], (5, 14), (0.9, 2.2),
                flow="down", seed=12, opacity=0.24)

    # ---- halftone shadow screen ------------------------------------------
    halftone(c, cat_mask, pitch=7.0, angle=26.0, strength=0.42)

    # ---- re-ink the silhouette -------------------------------------------
    for ear in (EAR_L, EAR_R):
        c.stroke_closed(R(catmull_rom_closed(ear, 16)), INK, 5.0, clip=_not_mask(head_mask))
    c.stroke_closed(head, INK, 5.4)
    c.stroke_closed(body, INK, 4.6)

    # ---- paw pressing the keys -------------------------------------------
    # weight: wide soft shadow + tight contact shadow
    px_, py_ = R([(702.0, 944.0)])[0]
    c.soft_ellipse(px_, py_, 110, 66, (8, 4, 1, 200), soft=20.0)
    px_, py_ = R([(708.0, 949.0)])[0]
    c.soft_ellipse(px_, py_, 92, 37, (4, 2, 1, 235), soft=8.0)

    c.fill_poly(paw, FUR)
    # soft volume: darker toward the bottom, lit across the top
    cx, cy = R([(705.0, 926.0)])[0]
    c.soft_ellipse(cx, cy, 101, 40, (104, 42, 10, 210), soft=14.0, clip=paw_mask)

    # toe beans: short arc separators, not whole circles
    for k in range(len(BEANS) - 1):
        gx = (BEANS[k][0] + BEANS[k][1] + BEANS[k + 1][0] - BEANS[k + 1][1]) * 0.5
        seg = catmull_rom_open([(gx, BY + 12), (gx + 1.2, BY - 3), (gx - 0.8, BY - 13)], 8)
        c.stroke(R([_prot(p) for p in seg]), (104, 40, 10, 165), 2.8)
    for (bx, r) in BEANS:
        arc = [_prot((bx + r * math.cos(math.pi - math.pi * i / 12.0),
                      BY + r * math.sin(math.pi - math.pi * i / 12.0))) for i in range(13)]
        c.stroke(R(arc), (92, 32, 6, 120), 2.6)
    for (bx, r) in BEANS:
        arc = [_prot((bx + r * 0.62 * math.cos(math.radians(150 + 60 * i / 10.0)),
                      BY + r * 0.62 * math.sin(math.radians(150 + 60 * i / 10.0))))
               for i in range(11)]
        c.stroke(R(arc), (255, 214, 168, 120), 3.0)

    # fur on the back of the palm
    fr = random.Random(31)
    for _ in range(90):
        px_, py_ = _prot((fr.uniform(618, 786), fr.uniform(838, 884)))
        px_, py_ = R([(px_, py_)])[0]
        a = math.pi / 2 + fr.uniform(-0.45, 0.45)
        L = fr.uniform(3, 8)
        col = FUR_LIT if px_ > 706 else FUR_MID
        c.fill_poly(taper_polygon([(px_, py_), (px_ + math.cos(a) * L, py_ + math.sin(a) * L)],
                                  fr.uniform(0.7, 1.5), fr.uniform(0.7, 1.5)), col, clip=paw_mask)

    # back-of-palm light
    cx, cy = R([(698.0, 861.0)])[0]
    c.soft_ellipse(cx, cy, 102, 31, (255, 216, 164, 82), soft=16.0, clip=paw_mask, mode="screen")

    # outline + rim lights
    c.stroke_closed(paw, INK, 3.6)
    rl = new_layer_mask(0)
    _arc_clip(c, rl, (700, 836, 812, 944), -62, 26, (158, 218, 252, 210), 5.0, paw_mask, R)
    _arc_clip(c, rl, (604, 856, 726, 950), 128, 212, (255, 176, 112, 110), 4.0, paw_mask, R)
    _log("cat")


def new_layer_mask(v=0):
    return bytearray(W * H) if v == 0 else bytearray([v]) * (W * H)


def _not_mask(mask):
    inv = bytearray(W * H)
    for i in range(W * H):
        inv[i] = 255 - mask[i]
    return inv


def _arc_clip(c, tmp, box, a0, a1, color, width, clip, R):
    c.stroke(R(arc_pts(box, a0, a1, 20)), color, width, clip=clip)


def halftone(c, mask, pitch=7.0, angle=26.0, strength=0.42, tint=(76, 38, 23)):
    """Halftone dot screen multiplied into the image over `mask`."""
    p = max(1.0, pitch)
    n = int(p) + 1
    lut = []
    ca = math.cos(math.radians(angle))
    sa = math.sin(math.radians(angle))
    for j in range(n):
        for i in range(n):
            dots = ((0.5 + 0.5 * math.cos(i * math.tau / p))
                    * (0.5 + 0.5 * math.cos(j * math.tau / p)))
            v = (dots - 0.30) / 0.70
            if v < 0:
                v = 0.0
            lut.append(v ** 1.05)
    px = c.px
    x0, x1 = 0, W
    y0, y1 = 0, H
    tr, tg, tb = tint
    for y in range(y0, y1):
        ny = y / (H - 1.0)
        ky = (ny - 0.28) * 1.6
        if ky <= 0:
            continue
        if ky > 1:
            ky = 1.0
        base = y * W
        row = y * W * 3
        for x in range(x0, x1):
            nx = x / (W - 1.0)
            kx = (0.60 - nx) * 1.9
            if kx <= 0:
                continue
            if kx > 1:
                kx = 1.0
            m = mask[base + x]
            if not m:
                continue
            u = x * ca + y * sa
            v = -x * sa + y * ca
            du = u - math.floor(u / p) * p
            dv = v - math.floor(v / p) * p
            dots = lut[int(du) * n + int(dv)]
            k = dots * kx * ky * (m / 255.0) * strength
            if k <= 0.002:
                continue
            j = row + x * 3
            px[j] = int(px[j] * (1 - k) + tr * k)
            px[j + 1] = int(px[j + 1] * (1 - k) + tg * k)
            px[j + 2] = int(px[j + 2] * (1 - k) + tb * k)


def draw_question_mark(c, cx, cy, s, fill, dark):
    """A thick comic '?' built from strokes - no font involved."""
    pts = [(cx - 0.44 * s, cy - 0.26 * s), (cx - 0.40 * s, cy - 0.64 * s),
           (cx - 0.04 * s, cy - 0.88 * s), (cx + 0.34 * s, cy - 0.62 * s),
           (cx + 0.30 * s, cy - 0.20 * s), (cx + 0.06 * s, cy + 0.08 * s),
           (cx + 0.02 * s, cy + 0.30 * s)]
    path = catmull_rom_open(pts, 18)
    w = 0.175 * s
    c.fill_poly(taper_polygon(path, w * 1.55, w * 1.45), dark)
    c.fill_poly(taper_polygon(path, w, w * 0.90), fill)
    r = 0.105 * s
    dy = cy + 0.56 * s
    c.ell((cx - r * 1.6, dy - r * 1.6, cx + r * 1.6, dy + r * 1.6), fill=dark)
    c.ell((cx - r, dy - r, cx + r, dy + r), fill=fill)


def add_comic_symbols(c):
    """A floating '?' and a sweat drop - wordless shorthand for 'I didn't do it'."""
    draw_question_mark(c, 146, 250, 168, (255, 246, 226, 255), (46, 23, 16, 255))
    drop = [(168, 470), (186, 508), (188, 534), (170, 546), (152, 534), (152, 506)]
    c.fill_poly(catmull_rom_closed(drop, 14), (196, 228, 240, 235))
    c.stroke_closed(catmull_rom_closed(drop, 14), (70, 110, 130, 235), 2.6)
    c.ell((160, 500, 172, 516), fill=(255, 255, 255, 220))


def add_motes(c):
    """Floating dust in the screen light."""
    rnd = random.Random(5)
    for _ in range(90):
        x = rnd.uniform(300, 1024)
        y = rnd.uniform(60, 900)
        if rnd.random() > math.exp(-((x - 760) ** 2 + (y - 260) ** 2) / (2 * 300.0 ** 2)):
            continue
        r = rnd.uniform(0.8, 3.0)
        a = int(rnd.uniform(40, 150))
        c.soft_ellipse(x, y, r, r, (255, 216, 160, a), soft=1.4, mode="add")


# --------------------------------------------------------------------------
# 5. Grade, bloom, grain
# --------------------------------------------------------------------------

def _box_blur_small(src, w, h, r, passes=3):
    """Separable box blur (running sums) of a small float grid.

    Three passes approximate a Gaussian with sigma ~= r.
    """
    out = [row[:] for row in src]
    den = 2 * r + 1
    for _ in range(passes):
        tmp = [[0.0] * w for _ in range(h)]
        for y in range(h):
            row = out[y]
            dst = tmp[y]
            acc = 0.0
            for k in range(-r, r + 1):
                acc += row[k if k >= 0 else 0]
            for x in range(w):
                dst[x] = acc / den
                xo = x - r
                xi = x + r + 1
                acc += row[xi if xi < w else w - 1] - row[xo if xo >= 0 else 0]
        tmp2 = [[0.0] * w for _ in range(h)]
        for x in range(w):
            acc = 0.0
            for k in range(-r, r + 1):
                acc += tmp[k if k >= 0 else 0][x]
            for y in range(h):
                tmp2[y][x] = acc / den
                yo = y - r
                yi = y + r + 1
                acc += tmp[yi if yi < h else h - 1][x] - tmp[yo if yo >= 0 else 0][x]
        out = tmp2
    return out


def post_process(c):
    px = c.px

    # --- bloom from bright areas (bright pass at 1/4 resolution) ----------
    f = 4
    sw, sh = W // f, H // f
    bright = [[0.0] * sw for _ in range(sh)]
    for sy in range(sh):
        dst = bright[sy]
        for sx in range(sw):
            sr = sg = sb = 0.0
            for yy in range(sy * f, sy * f + f):
                base = yy * W * 3
                for xx in range(sx * f, sx * f + f):
                    j = base + xx * 3
                    r = px[j] / 255.0
                    g = px[j + 1] / 255.0
                    b = px[j + 2] / 255.0
                    lum = (r + g + b) / 3.0
                    k = (lum - 0.62) / 0.38
                    if k < 0:
                        k = 0.0
                    elif k > 1:
                        k = 1.0
                    sr += r * k
                    sg += g * k
                    sb += b * k
            inv = 1.0 / (f * f)
            dst[sx] = (sr * inv, sg * inv, sb * inv)
    # two blur scales
    def blur_field(ch):
        g = [[bright[y][x][ch] for x in range(sw)] for y in range(sh)]
        return g

    b1 = [_box_blur_small(blur_field(0), sw, sh, 6),
          _box_blur_small(blur_field(1), sw, sh, 6),
          _box_blur_small(blur_field(2), sw, sh, 6)]
    b2 = [_box_blur_small(blur_field(0), sw, sh, 16),
          _box_blur_small(blur_field(1), sw, sh, 16),
          _box_blur_small(blur_field(2), sw, sh, 16)]
    for y in range(H):
        fy = y / float(f)
        iy = int(fy)
        if iy > sh - 2:
            iy = sh - 2
        wy = fy - iy
        row = y * W * 3
        for x in range(W):
            fx = x / float(f)
            ix = int(fx)
            if ix > sw - 2:
                ix = sw - 2
            wx = fx - ix
            j = row + x * 3
            for ch in range(3):
                v1 = (b1[ch][iy][ix] * (1 - wx) + b1[ch][iy][ix + 1] * wx) * (1 - wy) \
                     + (b1[ch][iy + 1][ix] * (1 - wx) + b1[ch][iy + 1][ix + 1] * wx) * wy
                v2 = (b2[ch][iy][ix] * (1 - wx) + b2[ch][iy][ix + 1] * wx) * (1 - wy) \
                     + (b2[ch][iy + 1][ix] * (1 - wx) + b2[ch][iy + 1][ix + 1] * wx) * wy
                v = px[j + ch] / 255.0 + v1 * 0.30 + v2 * 0.22
                if v > 1.0:
                    v = 1.0
                px[j + ch] = int(v * 255 + 0.5)

    # --- grade LUTs --------------------------------------------------------
    luts = []
    lift = (0.030, 0.014, 0.006)
    gam = (0.98, 1.0, 1.03)
    for ch in range(3):
        lut = []
        for v in range(256):
            c0 = v / 255.0
            c0 = c0 + lift[ch] * (1.0 - c0) * 0.8
            dark = 1.0 - c0 * 3.0
            if dark < 0:
                dark = 0.0
            tint = (-0.010, 0.004, 0.020)[ch]
            c0 = c0 + dark * tint
            c0 = (c0 - 0.5) * 1.075 + 0.5
            if c0 < 0:
                c0 = 0.0
            elif c0 > 1:
                c0 = 1.0
            c0 = c0 ** gam[ch]
            lut.append(int(c0 * 255 + 0.5))
        luts.append(lut)

    # vignette LUT indexed by s = dx^2+dy^2 scaled
    vxs = [((x / (W - 1.0) - 0.5) * 1.12) ** 2 for x in range(W)]
    vys = [((y / (H - 1.0) - 0.5) * 1.10) ** 2 for y in range(H)]
    vmax = max(vxs) + max(vys)
    vlut = []
    for i in range(1025):
        s = vmax * i / 1024.0
        vd = math.sqrt(s)
        v = 1.0 - (vd ** 3.2) * 0.95
        if v < 0.35:
            v = 0.35
        elif v > 1.0:
            v = 1.0
        vlut.append(v)

    # grain tile
    rnd = random.Random(SEED + 7)
    gtile = [[rnd.gauss(0.0, 0.010) for _ in range(128)] for _ in range(128)]

    for y in range(H):
        vy = vys[y]
        row = y * W * 3
        g0 = gtile[y & 127]
        for x in range(W):
            s = vxs[x] + vy
            vi = int(s / vmax * 1024.0)
            if vi > 1024:
                vi = 1024
            vig = vlut[vi]
            j = row + x * 3
            gr = gtile[(x + y * 7) & 127][(x * 3 + y) & 127]
            r = luts[0][px[j]] * vig / 255.0 + gr
            g = luts[1][px[j + 1]] * vig / 255.0 + gr
            b = luts[2][px[j + 2]] * vig / 255.0 + gr
            px[j] = 0 if r < 0 else (255 if r > 1 else int(r * 255 + 0.5))
            px[j + 1] = 0 if g < 0 else (255 if g > 1 else int(g * 255 + 0.5))
            px[j + 2] = 0 if b < 0 else (255 if b > 1 else int(b * 255 + 0.5))
    _log("post")


# --------------------------------------------------------------------------
# 6. Compose & save
# --------------------------------------------------------------------------

def render():
    c = Canvas()
    build_background(c)
    add_monitor_bloom(c)
    draw_monitor(c)
    draw_keyboard(c)
    draw_cat_shadow(c)
    draw_cat(c)
    add_comic_symbols(c)
    add_motes(c)
    post_process(c)
    return c


def save_all(c):
    here = os.path.dirname(os.path.abspath(__file__))
    main_path = os.path.join(here, "entry.png")
    c.write_png(main_path)
    print("[ok] wrote %s  (%dx%d)" % (main_path, W, H))

    alt_dir = "/output"
    try:
        # On a POSIX grading sandbox /output is usually pre-mounted; create it
        # when it is missing so the convention still holds. Elsewhere (Windows)
        # never invent a root-level directory.
        if not os.path.isdir(alt_dir) and os.name == "posix":
            try:
                os.makedirs(alt_dir, exist_ok=True)
            except OSError:
                pass
        if os.path.isdir(alt_dir) and os.access(alt_dir, os.W_OK):
            alt_path = os.path.join(alt_dir, "entry.png")
            c.write_png(alt_path)
            print("[ok] wrote %s" % alt_path)
        else:
            print("[skip] %s not a writable directory" % alt_dir)
    except Exception as exc:
        print("[skip] could not write %s: %s" % (alt_dir, exc))


def main():
    print("rendering cat-on-keyboard illustration ...")
    c = render()
    save_all(c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
