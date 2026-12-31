#!/usr/bin/env python3
"""Euan Paint - a toddler-proof painting app.

Mouse:
  left button / middle button   paint, stamp
  scroll wheel                  change colour
  right button                  next stamp shape
Keyboard: every key stamps a random shape somewhere on the page. With the
text tool (ABC), tap the page or drag out a box and type into it, like the text
tool in Windows Paint.

Grown-ups: hold Ctrl + Shift + Q (and nothing else) for 3 seconds to exit.
Pictures are saved automatically to ~/Pictures/Euan Paint when the page is
cleared and when the app exits.
"""
import argparse
import bisect
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

# These must be set before SDL starts.
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")
os.environ.setdefault("SDL_GRAB_KEYBOARD", "1")
os.environ.setdefault("SDL_ALLOW_ALT_TAB_WHILE_GRABBED", "0")
# Windows: draw at the real screen resolution instead of letting display scaling blur it.
os.environ.setdefault("SDL_WINDOWS_DPI_AWARENESS", "permonitorv2")

import pygame

SAVE_DIR = Path.home() / "Pictures" / "Euan Paint"
EXIT_HOLD_SECONDS = 3.0

WHITE = (255, 255, 255)
INK = (35, 30, 40)

PALETTE = [
    ("red", (235, 45, 45)),
    ("orange", (255, 140, 0)),
    ("yellow", (255, 214, 0)),
    ("light green", (130, 215, 40)),
    ("green", (20, 160, 70)),
    ("turquoise", (0, 195, 195)),
    ("light blue", (60, 170, 255)),
    ("blue", (35, 70, 225)),
    ("purple", (140, 60, 210)),
    ("pink", (255, 105, 180)),
    ("brown", (140, 85, 40)),
    ("grey", (150, 150, 150)),
    ("black", (25, 25, 25)),
    ("white", (255, 255, 255)),
]
RAINBOW = [(230, 40, 40), (255, 140, 0), (255, 215, 0), (60, 190, 60),
           (40, 140, 255), (70, 60, 200), (150, 70, 210)]
SIZES = [
    dict(brush=7, stripe=4, stamp=70, eraser=16, gauge=11),
    dict(brush=16, stripe=7, stamp=110, eraser=32, gauge=16),
    dict(brush=30, stripe=11, stamp=160, eraser=56, gauge=24),
]
STAMPS = ["star", "heart", "smiley", "flower", "sun",
          "fish", "car", "train", "butterfly", "rocket"]
# Extra stamps that get their own column in the run up to Christmas.
CHRISTMAS_STAMPS = ["tree", "snowman", "present", "candycane", "bell"]


def is_christmas_season(today=None):
    """1 to 25 December."""
    today = today or date.today()
    return today.month == 12 and today.day <= 25


TOOLS = ["brush", "rainbow", "railway", "music", "glitter", "text", "bucket", "eraser", "size",
         "undo", "clear"]
# Tools the size button changes. With any other tool picked, a tap on the size
# button picks the brush instead: little ones often press it wanting to paint.
SIZED_TOOLS = {"brush", "rainbow", "railway", "music", "text", "eraser", "stamp"}
# Musical notes go up the scale, one per tap, then start again at the bottom.
# Each has its own colour (like a children's xylophone) so they're easy to tell apart.
SOLFA = [("do", (230, 40, 40)), ("re", (255, 140, 0)), ("mi", (255, 200, 0)),
         ("fa", (60, 180, 60)), ("so", (0, 185, 190)), ("la", (40, 110, 255)),
         ("ti", (150, 70, 210)), ("do", (230, 40, 40))]
SOLFA_STEPS = [0, 2, 4, 5, 7, 9, 11, 12]
BOUNCE_SECONDS = 0.45
UNDO_STEPS = 20
GOLD = (255, 205, 40)

# The window dressing: a wooden paintbox around the paper.
BIRCH = (236, 200, 142)
BIRCH_DARK = (176, 128, 74)
TRAY = (112, 190, 206)         # the painted inside of the box
CHRISTMAS_TRAY = (36, 122, 78)
BLOCK = (255, 251, 242)        # tool and stamp blocks
CARD = (255, 251, 242)         # message panels
# Buttons that do something once (rather than being picked) are round.
ACTIONS = {"size": BLOCK, "undo": (64, 146, 240), "clear": (240, 88, 88)}
BLOCK_SIDE = (222, 190, 142)
BLOCK_SCALE = 0.9              # blocks are drawn a bit smaller than the area that can be tapped
PICKED_SCALE = 1.14
# Icons that change with the current colour.
COLORED_TOOLS = {"brush", "glitter", "text", "bucket", "size"}

CTRL_KEYS = {pygame.K_LCTRL, pygame.K_RCTRL}
SHIFT_KEYS = {pygame.K_LSHIFT, pygame.K_RSHIFT}
MODIFIER_KEYS = CTRL_KEYS | SHIFT_KEYS | {
    getattr(pygame, name) for name in
    ("K_LALT", "K_RALT", "K_LMETA", "K_RMETA", "K_LGUI", "K_RGUI",
     "K_LSUPER", "K_RSUPER", "K_CAPSLOCK", "K_NUMLOCK", "K_MODE")
    if hasattr(pygame, name)}


def _sdl_key(scancode):
    """SDL keycode for a key that has no character, from its scancode."""
    return scancode | 1 << 30


KEY_VOLUME_UP, KEY_VOLUME_DOWN = _sdl_key(128), _sdl_key(129)
MUTE_KEYS = {_sdl_key(127), _sdl_key(262)}  # Mute, AudioMute
# Volume and media keys never stamp shapes.
MEDIA_KEYS = {KEY_VOLUME_UP, KEY_VOLUME_DOWN} | MUTE_KEYS | {_sdl_key(c) for c in (258, 259, 260, 261)}


# ---------------------------------------------------------------- helpers

def darker(c, f=0.55):
    return tuple(int(x * f) for x in c[:3])


def lighter(c, f=0.5):
    return tuple(int(x + (255 - x) * f) for x in c[:3])


def luma(c):
    return 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]


def ease_out_back(t):
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def smooth_down(big, size):
    """Scale a supersampled SRCALPHA surface down to size with clean, fringe-free edges.

    A plain smoothscale averages in the black of transparent pixels and leaves dark
    halos; working in premultiplied alpha avoids that.
    """
    try:
        import numpy as np
    except ImportError:
        return pygame.transform.smoothscale(big, size)
    small = pygame.transform.smoothscale(big.premul_alpha(), size)
    rgb = pygame.surfarray.pixels3d(small)
    alpha = pygame.surfarray.pixels_alpha(small)
    a = alpha.astype(np.float32)[..., None]
    with np.errstate(divide="ignore", invalid="ignore"):
        rgb[:] = np.where(a > 0, np.minimum(255, rgb * (255.0 / np.maximum(a, 1))), 0).astype(np.uint8)
    del rgb, alpha
    return small


def draw_sparkle(s, color, center, r, angle=0.0):
    """Four-pointed twinkle star."""
    cx, cy = center
    pts = []
    for i in range(8):
        a = angle + i * math.pi / 4
        rr = r if i % 2 == 0 else r * 0.28
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    pygame.draw.polygon(s, color, pts)
    pygame.draw.aalines(s, color, True, pts)


def rotated_rect_points(cx, cy, w, h, angle):
    ca, sa = math.cos(angle), math.sin(angle)
    pts = []
    for x, y in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        pts.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    return pts


def fat_polygon(s, color, pts, r):
    """A polygon grown by r with rounded corners."""
    pygame.draw.polygon(s, color, pts)
    for a, b in zip(pts, pts[1:] + pts[:1]):
        fat_line(s, color, a, b, r)


def fat_line(s, color, a, b, r):
    """A line of half-width r with round ends."""
    d = math.hypot(b[0] - a[0], b[1] - a[1])
    if d > 0:
        nx, ny = -(b[1] - a[1]) / d * r, (b[0] - a[0]) / d * r
        pygame.draw.polygon(s, color, [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny),
                                       (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)])
    pygame.draw.circle(s, color, a, r)
    pygame.draw.circle(s, color, b, r)


def soften(s, amount):
    """Blur by scaling down and up again (works in any pygame version)."""
    w, h = s.get_size()
    small = pygame.transform.smoothscale(s, (max(1, round(w / amount)), max(1, round(h / amount))))
    return pygame.transform.smoothscale(small, (w, h))


def draw_paintbrush(s, tip, length, color, angle):
    """A chunky paintbrush whose bristles end at tip; the handle points along angle."""
    ca, sa = math.cos(angle), math.sin(angle)
    u = length / 100

    def shape(profile, col, edge):
        side = [(t, w) for t, w in profile] + [(t, -w) for t, w in reversed(profile)]
        pts = [(tip[0] + (t * ca - w * sa) * u, tip[1] + (t * sa + w * ca) * u) for t, w in side]
        fat_polygon(s, edge, pts, 3.2 * u)
        fat_polygon(s, col, pts, 0.8 * u)

    def shine(t0, t1, w, col):
        a, b = [(tip[0] + (t * ca - w * sa) * u, tip[1] + (t * sa + w * ca) * u) for t in (t0, t1)]
        fat_line(s, col, a, b, 1.5 * u)

    shape([(48, 6), (58, 7.5), (72, 6), (96, 3)], (255, 178, 54), (158, 92, 22))
    shine(56, 80, -3, (255, 222, 150))
    shape([(3, 0.5), (10, 5), (18, 9), (26, 11), (34, 10)], color, darker(color))
    shine(17, 28, -5, lighter(color, 0.6))
    shape([(35, 9), (48, 6.5)], (198, 206, 218), (92, 100, 116))


def make_wood(w, h, seed):
    """A birch plank with the grain running along its longer side."""
    if h > w:
        return pygame.transform.rotate(make_wood(h, w, seed), 90)
    s = pygame.Surface((w, h))
    s.fill(BIRCH)
    rnd = random.Random(seed)
    u = h / 100
    knots = [(rnd.uniform(0.1, 0.9) * w, rnd.uniform(0.1, 0.9) * h) for _ in range(max(1, round(w / h / 5)))]
    waves = [(rnd.uniform(3, 8), rnd.uniform(1.0, 2.5) * u, rnd.uniform(0, 6)) for _ in range(3)]
    n = 34
    step = max(4, round(8 * u))
    for i in range(n):
        y0 = (i + rnd.uniform(-0.3, 0.3)) * h / n
        col = tuple(round(a + (b - a) * rnd.uniform(0.05, 0.26)) for a, b in zip(BIRCH, BIRCH_DARK))
        if i % 5 == 0:
            col = lighter(BIRCH, 0.3)
        pts = []
        for x in range(-step, w + 2 * step, step):
            y = y0 + sum(a * math.sin(x / w * f * 2 * math.pi + p) for f, a, p in waves)
            for kx, ky in knots:  # the grain flows around knots
                near = math.exp(-((x - kx) / (26 * u)) ** 2 - ((y0 - ky) / (18 * u)) ** 2)
                y += (9 * u if y0 > ky else -9 * u) * near
            pts.append((x, y))
        pygame.draw.lines(s, col, False, pts, max(1, round(rnd.uniform(0.6, 1.8) * u)))
    return s


# ----------------------------------------------------------------- drawing

def draw_train(s, ox, oy, k, color):
    """Cartoon steam engine facing right, in a 200 x 140 design box scaled by k."""
    def R(x, y, w, h):
        return pygame.Rect(round(ox + x * k), round(oy + y * k),
                           max(1, round(w * k)), max(1, round(h * k)))

    def P(x, y):
        return (ox + x * k, oy + y * k)

    ow = max(1, round(3 * k))
    br = max(1, round(6 * k))
    dark = darker(color)
    catcher = [P(170, 96), P(198, 126), P(158, 126)]
    pygame.draw.polygon(s, dark, catcher)
    pygame.draw.polygon(s, INK, catcher, ow)
    pygame.draw.circle(s, (255, 200, 40), P(112, 54), 13 * k)
    pygame.draw.circle(s, INK, P(112, 54), 13 * k, ow)
    for rect in (R(140, 22, 18, 34), R(133, 14, 32, 11)):
        pygame.draw.rect(s, dark, rect, border_radius=br // 2)
        pygame.draw.rect(s, INK, rect, ow, border_radius=br // 2)
    for rect, col in ((R(72, 50, 102, 50), color), (R(14, 26, 64, 74), color),
                      (R(6, 18, 80, 12), dark), (R(28, 38, 36, 28), (170, 225, 255)),
                      (R(8, 96, 174, 14), dark)):
        pygame.draw.rect(s, col, rect, border_radius=br)
        pygame.draw.rect(s, INK, rect, ow, border_radius=br)
    pygame.draw.circle(s, (235, 235, 235), P(172, 74), 24 * k)
    pygame.draw.circle(s, INK, P(172, 74), 24 * k, ow)
    pygame.draw.circle(s, INK, P(165, 68), 3.5 * k)
    pygame.draw.circle(s, INK, P(180, 68), 3.5 * k)
    pygame.draw.arc(s, INK, R(160, 68, 24, 16), math.pi + 0.3, 2 * math.pi - 0.3,
                    max(1, round(2.5 * k)))
    for x in (44, 94, 144):
        pygame.draw.circle(s, INK, P(x, 112), 20 * k)
    pygame.draw.line(s, (190, 190, 200), P(44, 112), P(144, 112), max(1, round(5 * k)))
    for x in (44, 94, 144):
        pygame.draw.circle(s, (190, 190, 200), P(x, 112), 8 * k)


def draw_carriage(s, ox, oy, k, color):
    """Cartoon passenger carriage in the same 200 x 140 design box as the engine."""
    def R(x, y, w, h):
        return pygame.Rect(round(ox + x * k), round(oy + y * k),
                           max(1, round(w * k)), max(1, round(h * k)))

    ow = max(1, round(3 * k))
    br = max(1, round(8 * k))
    pygame.draw.line(s, INK, (ox, oy + 104 * k), (ox + 200 * k, oy + 104 * k), max(1, round(5 * k)))
    for rect, col in ((R(10, 40, 180, 64), color), (R(4, 28, 192, 16), darker(color))):
        pygame.draw.rect(s, col, rect, border_radius=br)
        pygame.draw.rect(s, INK, rect, ow, border_radius=br)
    for x in (24, 82, 140):
        win = R(x, 52, 36, 26)
        pygame.draw.rect(s, (170, 225, 255), win, border_radius=br // 2)
        pygame.draw.rect(s, INK, win, ow, border_radius=br // 2)
    for x in (52, 148):
        pygame.draw.circle(s, INK, (ox + x * k, oy + 112 * k), 18 * k)
        pygame.draw.circle(s, (190, 190, 200), (ox + x * k, oy + 112 * k), 7 * k)


def make_carriage_sprite(width, color):
    height = round(width * 0.7)
    big = pygame.Surface((width * 3, height * 3), pygame.SRCALPHA)
    draw_carriage(big, 0, 0, width * 3 / 200, color)
    return smooth_down(big, (width, height))


SLEEPER = (150, 100, 60)
RAIL = (95, 100, 115)
RAIL_SHINE = (205, 210, 222)


def draw_track(s, pts, heads, gauge, start=0, offset=(0, 0), phase=0):
    """Railway track along pts: sleepers every 16 px, then two steel rails on top.

    phase shifts which points get sleepers, so redrawing part of a track whose
    points were renumbered lands the sleepers in the same places."""
    ox, oy = offset
    half = gauge / 2
    for i in range(start, len(pts)):
        if (i - phase) % 4:
            continue
        (x, y), (tx, ty) = pts[i], heads[i]
        x, y = x + ox, y + oy
        a, c = gauge * 0.22, gauge * 0.85
        sleeper = [(x + tx * a - ty * c, y + ty * a + tx * c), (x - tx * a - ty * c, y - ty * a + tx * c),
                   (x - tx * a + ty * c, y - ty * a - tx * c), (x + tx * a + ty * c, y + ty * a - tx * c)]
        pygame.draw.polygon(s, SLEEPER, sleeper)
        pygame.draw.polygon(s, darker(SLEEPER, 0.7), sleeper, 1)
    seg = range(max(0, start - 1), len(pts))
    if len(seg) < 2:
        return
    width = max(2, round(gauge / 5))
    for side in (-1, 1):
        rail = [(pts[i][0] + ox - heads[i][1] * half * side, pts[i][1] + oy + heads[i][0] * half * side)
                for i in seg]
        pygame.draw.lines(s, RAIL, False, rail, width)
        pygame.draw.lines(s, RAIL_SHINE, False, rail, max(1, width // 3))


TUNNEL_ANCHOR = (0.36, 0.76)  # where the track ends, deep inside the opening
TUNNEL_SIZE = 10               # tunnel width in track gauges


def make_tunnel_sprites(width):
    """Upright grassy hill with a stone tunnel mouth on its left, in a 100 x 80 design box.

    The track runs in level from the left. Returns (front, interior): the
    interior is the dark inside of the tunnel, painted under the track and
    trains; the front is the hill and arch with a see-through opening that gets
    darker the deeper it goes, drawn over them so trains roll into the dark.
    Flip both horizontally for a tunnel that faces right.
    """
    height = round(width * 0.8)
    W, H = width * 2, height * 2
    k = W / 100

    def P(x, y):
        return (x * k, y * k)

    def R(x, y, w, h):
        return pygame.Rect(round(x * k), round(y * k), round(w * k), round(h * k))

    def opening(surf, col):
        pygame.draw.circle(surf, col, P(24, 52), 18 * k, draw_top_left=True, draw_top_right=True)
        pygame.draw.rect(surf, col, R(6, 52, 36, 29))

    ow = max(2, round(1.6 * k))
    grass, grass_dark = (120, 195, 85), (70, 140, 55)
    stone, stone_dark = (175, 170, 165), (105, 100, 98)
    s = pygame.Surface((W, H), pygame.SRCALPHA)
    pygame.draw.ellipse(s, grass, R(2, 6, 104, 150))
    pygame.draw.ellipse(s, grass_dark, R(2, 6, 104, 150), ow)
    for x, y in ((60, 22), (84, 34), (74, 56), (90, 70), (46, 14)):
        pygame.draw.arc(s, grass_dark, R(x - 3, y - 2, 6, 6), math.pi * 0.1, math.pi * 0.9, ow)
    for (x, y), col in (((66, 34), (255, 215, 0)), ((86, 52), (255, 120, 180)),
                        ((58, 66), (255, 255, 255)), ((78, 20), (255, 140, 0))):
        pygame.draw.circle(s, col, P(x, y), 2.6 * k)
        pygame.draw.circle(s, darker(col), P(x, y), 2.6 * k, max(1, ow // 2))
    # Stone arch over the opening, standing on a pillar on the deep (right) side.
    pygame.draw.circle(s, stone, P(24, 52), 27 * k, draw_top_left=True, draw_top_right=True)
    pygame.draw.rect(s, stone, R(42, 52, 9, 29))
    pygame.draw.circle(s, stone_dark, P(24, 52), 27 * k, ow, draw_top_left=True, draw_top_right=True)
    pygame.draw.line(s, stone_dark, P(51, 52), P(51, 80), ow)
    for i in range(7):
        ang = math.pi * i / 6
        pygame.draw.line(s, stone_dark, P(24 + 18 * math.cos(ang), 52 - 18 * math.sin(ang)),
                         P(24 + 27 * math.cos(ang), 52 - 27 * math.sin(ang)), ow)
    for y in (60, 70):
        pygame.draw.line(s, stone_dark, P(42, y), P(51, y), ow)
    # Cut out the opening, plus a clear way in on the left so arriving trains
    # stay in view until they reach the dark.
    opening(s, (0, 0, 0, 0))
    pygame.draw.rect(s, (0, 0, 0, 0), R(0, 44, 7, 37))
    shade = pygame.Surface((W, H), pygame.SRCALPHA)
    for x in range(W):
        depth = max(0.0, min(1.0, (x / k - 8) / 30))
        pygame.draw.line(shade, (20, 15, 25, round(255 * depth ** 1.2)), (x, 0), (x, H))
    mask = pygame.Surface((W, H), pygame.SRCALPHA)
    opening(mask, (255, 255, 255, 255))
    shade.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    s.blit(shade, (0, 0))
    pygame.draw.circle(s, stone_dark, P(24, 52), 18 * k, ow, draw_top_left=True, draw_top_right=True)
    pygame.draw.line(s, stone_dark, P(42, 52), P(42, 80), ow)

    inside = pygame.Surface((W, H), pygame.SRCALPHA)
    opening(inside, (70, 60, 75, 255))
    size = (width, height)
    return smooth_down(s, size), smooth_down(inside, size)


def draw_track_smooth(dest, pts, heads, gauge, start=0, phase=0):
    """draw_track, rendered at 2x around the new part and scaled down for smooth rails."""
    s0 = max(0, start - 1)
    sub, sub_heads = pts[s0:], heads[s0:]
    if not sub:
        return
    m = gauge * 1.2 + 3
    x0, y0 = min(p[0] for p in sub) - m, min(p[1] for p in sub) - m
    x1, y1 = max(p[0] for p in sub) + m, max(p[1] for p in sub) + m
    box = pygame.Rect(math.floor(x0), math.floor(y0), math.ceil(x1 - x0) + 1, math.ceil(y1 - y0) + 1)
    if not box.colliderect(dest.get_rect()):
        return
    big = pygame.Surface((box.w * 2, box.h * 2), pygame.SRCALPHA)
    draw_track(big, [(x * 2, y * 2) for x, y in sub], sub_heads, gauge * 2, start - s0,
               offset=(-box.x * 2, -box.y * 2), phase=phase - s0)
    dest.blit(smooth_down(big, box.size), box.topleft)


def make_train_sprite(width, color=(230, 40, 40)):
    height = round(width * 0.7)
    big = pygame.Surface((width * 3, height * 3), pygame.SRCALPHA)
    draw_train(big, 0, 0, width * 3 / 200, color)
    return smooth_down(big, (width, height))


def render_stamp(shape, color, size):
    """Render a stamp at 2x and scale down, which gives smooth edges."""
    S = size * 2
    s = pygame.Surface((S, S), pygame.SRCALPHA)
    u = S / 100
    dark = darker(color)
    feature = WHITE if luma(color) < 90 else INK
    ow = max(2, round(2.6 * u))

    def P(x, y):
        return (x * u, y * u)

    def R(x, y, w, h):
        return pygame.Rect(round(x * u), round(y * u), round(w * u), round(h * u))

    def poly(col, pts):
        pygame.draw.polygon(s, col, pts)
        pygame.draw.polygon(s, dark, pts, ow)

    def circle(col, x, y, r, outline=True):
        pygame.draw.circle(s, col, P(x, y), r * u)
        if outline:
            pygame.draw.circle(s, dark, P(x, y), r * u, ow)

    def ellipse(col, rect, outline=True):
        pygame.draw.ellipse(s, col, rect)
        if outline:
            pygame.draw.ellipse(s, dark, rect, ow)

    def face(cx, cy, k=1.0):
        pygame.draw.circle(s, feature, P(cx - 7 * k, cy - 4 * k), 3.2 * k * u)
        pygame.draw.circle(s, feature, P(cx + 7 * k, cy - 4 * k), 3.2 * k * u)
        pygame.draw.arc(s, feature, R(cx - 8 * k, cy - 3 * k, 16 * k, 12 * k),
                        math.pi + 0.3, 2 * math.pi - 0.3, max(2, round(2.2 * k * u)))

    if shape == "star":
        pts = []
        for i in range(10):
            a = -math.pi / 2 + i * math.pi / 5
            r = 48 if i % 2 == 0 else 21
            pts.append(P(50 + r * math.cos(a), 54 + r * math.sin(a)))
        poly(color, pts)
        face(50, 54)
    elif shape == "heart":
        pts = []
        for i in range(72):
            t = i / 72 * 2 * math.pi
            x = 16 * math.sin(t) ** 3
            y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
            pts.append(P(50 + x * 2.8, 50 + (y - 2.5) * 2.8))
        poly(color, pts)
        face(50, 44, 1.1)
    elif shape == "smiley":
        circle(color, 50, 50, 46)
        pygame.draw.ellipse(s, feature, R(33, 26, 10, 18))
        pygame.draw.ellipse(s, feature, R(57, 26, 10, 18))
        pygame.draw.arc(s, feature, R(26, 32, 48, 44), math.pi + 0.25, 2 * math.pi - 0.25,
                        round(4 * u))
    elif shape == "flower":
        for i in range(6):
            a = i * math.pi / 3
            circle(color, 50 + 28 * math.cos(a), 50 + 28 * math.sin(a), 19)
        near_yellow = abs(color[0] - 255) + abs(color[1] - 214) + color[2] < 120
        circle((255, 130, 0) if near_yellow else (255, 210, 0), 50, 50, 18)
        face(50, 52, 0.9)
    elif shape == "sun":
        for i in range(12):
            a = i * math.pi / 6
            poly(color, [P(50 + 30 * math.cos(a - 0.2), 50 + 30 * math.sin(a - 0.2)),
                         P(50 + 48 * math.cos(a), 50 + 48 * math.sin(a)),
                         P(50 + 30 * math.cos(a + 0.2), 50 + 30 * math.sin(a + 0.2))])
        circle(color, 50, 50, 31)
        face(50, 52, 1.4)
    elif shape == "fish":
        poly(color, [P(44, 30), P(56, 12), P(66, 32)])
        poly(color, [P(30, 50), P(4, 26), P(12, 50), P(4, 74)])
        ellipse(color, R(22, 26, 64, 48))
        circle(WHITE, 70, 44, 8)
        pygame.draw.circle(s, INK, P(72, 45), 4 * u)
        pygame.draw.arc(s, dark, R(70, 52, 12, 10), math.pi + 0.3, 2 * math.pi - 0.3, ow)
    elif shape == "car":
        poly(color, [P(22, 48), P(32, 24), P(68, 24), P(80, 48)])
        body = R(6, 46, 88, 28)
        pygame.draw.rect(s, color, body, border_radius=round(8 * u))
        pygame.draw.rect(s, dark, body, ow, border_radius=round(8 * u))
        poly((170, 225, 255), [P(31, 46), P(37, 29), P(48, 29), P(48, 46)])
        poly((170, 225, 255), [P(53, 46), P(53, 29), P(64, 29), P(72, 46)])
        circle((255, 230, 90), 89, 56, 4)
        for x in (28, 72):
            pygame.draw.circle(s, (40, 40, 45), P(x, 76), 13 * u)
            pygame.draw.circle(s, (200, 200, 205), P(x, 76), 5 * u)
    elif shape == "train":
        draw_train(s, 0, 15 * u, 0.5 * u, color)
    elif shape == "butterfly":
        for rect in (R(6, 10, 42, 44), R(52, 10, 42, 44), R(14, 48, 34, 36), R(52, 48, 34, 36)):
            ellipse(color, rect)
        spot = lighter(color, 0.55)
        for x, y, r in ((27, 32, 9), (73, 32, 9), (31, 66, 6), (69, 66, 6)):
            circle(spot, x, y, r, outline=False)
        pygame.draw.line(s, INK, P(48, 22), P(38, 6), ow)
        pygame.draw.line(s, INK, P(52, 22), P(62, 6), ow)
        pygame.draw.circle(s, INK, P(38, 6), 3 * u)
        pygame.draw.circle(s, INK, P(62, 6), 3 * u)
        pygame.draw.ellipse(s, INK, R(44, 18, 12, 66))
    elif shape == "rocket":
        pygame.draw.polygon(s, (255, 140, 0), [P(40, 76), P(50, 98), P(60, 76)])
        pygame.draw.polygon(s, (255, 220, 0), [P(44, 76), P(50, 90), P(56, 76)])
        poly(dark, [P(36, 54), P(20, 82), P(38, 76)])
        poly(dark, [P(64, 54), P(80, 82), P(62, 76)])
        ellipse(color, R(33, 4, 34, 80))
        circle((170, 225, 255), 50, 36, 9)
    elif shape == "tree":
        pygame.draw.rect(s, (130, 80, 40), R(42, 80, 16, 16))
        pygame.draw.rect(s, (80, 45, 20), R(42, 80, 16, 16), ow)
        for top, bottom, half in ((14, 42, 22), (28, 62, 32), (44, 84, 42)):
            poly(color, [P(50, top), P(50 + half, bottom), P(50 - half, bottom)])
        for x, y, col in ((34, 78, (255, 60, 60)), (68, 76, (60, 150, 255)),
                          (62, 56, (255, 215, 0)), (38, 57, (230, 90, 230)), (52, 38, (255, 140, 0))):
            circle(col, x, y, 4.5)
        face(50, 64, 0.9)
        star = []
        for i in range(10):
            a = -math.pi / 2 + i * math.pi / 5
            r = 13 if i % 2 == 0 else 5.5
            star.append(P(50 + r * math.cos(a), 13 + r * math.sin(a)))
        pygame.draw.polygon(s, GOLD, star)
        pygame.draw.polygon(s, (190, 130, 0), star, ow)
    elif shape == "snowman":
        snow, snow_edge = (250, 252, 255), (150, 170, 200)
        for x, y, r in ((50, 72, 25), (50, 38, 18)):
            pygame.draw.circle(s, snow, P(x, y), r * u)
            pygame.draw.circle(s, snow_edge, P(x, y), r * u, ow)
        for y in (64, 76):
            pygame.draw.circle(s, INK, P(50, y), 3 * u)
        hat = R(36, 4, 28, 20)
        pygame.draw.rect(s, color, hat, border_radius=round(3 * u))
        pygame.draw.rect(s, dark, hat, ow, border_radius=round(3 * u))
        brim = R(28, 21, 44, 6)
        pygame.draw.rect(s, color, brim, border_radius=round(3 * u))
        pygame.draw.rect(s, dark, brim, ow, border_radius=round(3 * u))
        pygame.draw.circle(s, INK, P(43, 35), 2.8 * u)
        pygame.draw.circle(s, INK, P(57, 35), 2.8 * u)
        pygame.draw.polygon(s, (255, 140, 0), [P(49, 39), P(49, 44), P(64, 42)])
        pygame.draw.arc(s, INK, R(42, 38, 16, 11), math.pi + 0.4, 2 * math.pi - 0.4,
                        max(2, round(2 * u)))
        scarf = R(32, 51, 36, 8)
        pygame.draw.rect(s, color, scarf, border_radius=round(4 * u))
        pygame.draw.rect(s, dark, scarf, ow, border_radius=round(4 * u))
        tail = R(56, 54, 9, 18)
        pygame.draw.rect(s, color, tail, border_radius=round(3 * u))
        pygame.draw.rect(s, dark, tail, ow, border_radius=round(3 * u))
    elif shape == "present":
        ribbon = WHITE if abs(color[0] - 255) + abs(color[1] - 205) + color[2] < 150 else GOLD
        box = R(12, 40, 76, 54)
        lid = R(8, 30, 84, 16)
        for rect in (box, lid):
            pygame.draw.rect(s, color, rect, border_radius=round(4 * u))
            pygame.draw.rect(s, dark, rect, ow, border_radius=round(4 * u))
        pygame.draw.rect(s, ribbon, R(43, 31, 14, 62))
        pygame.draw.rect(s, ribbon, R(13, 60, 74, 12))
        for side in (-1, 1):
            loop = [P(50, 30), P(50 + side * 26, 8), P(50 + side * 30, 26)]
            pygame.draw.polygon(s, ribbon, loop)
            pygame.draw.polygon(s, darker(ribbon, 0.7), loop, ow)
        pygame.draw.circle(s, ribbon, P(50, 29), 7 * u)
        pygame.draw.circle(s, darker(ribbon, 0.7), P(50, 29), 7 * u, ow)
    elif shape == "candycane":
        # A walking-stick hook: a half circle on top of a straight stick.
        # Points about 3 units apart, so the stripes come out evenly spaced.
        path = [(66 - 16 * math.cos(math.pi * i / 16), 30 - 16 * math.sin(math.pi * i / 16))
                for i in range(17)]
        path = path[::-1] + [(50, 30 + 3.2 * i) for i in range(1, 21)]
        path = [P(x, y) for x, y in path][::-1]
        width = round(15 * u)
        pygame.draw.lines(s, dark, False, path, width + 2 * ow)
        for p in (path[0], path[-1]):
            pygame.draw.circle(s, dark, p, width / 2 + ow)
        for i in range(len(path) - 1):
            col = color if (i // 3) % 2 == 0 else WHITE
            pygame.draw.line(s, col, path[i], path[i + 1], width)
            pygame.draw.circle(s, col, path[i + 1], width / 2)
        pygame.draw.circle(s, color, path[0], width / 2)
    elif shape == "bell":
        pts = [P(50, 14)]
        for i in range(1, 9):
            t = i / 8
            pts.append(P(50 + (12 + 30 * t ** 1.8), 14 + 66 * t))
        pts += [P(50 - (12 + 30 * (i / 8) ** 1.8), 14 + 66 * i / 8) for i in range(8, 0, -1)]
        circle(GOLD, 50, 84, 8)
        poly(color, pts)
        rim = R(6, 74, 88, 12)
        pygame.draw.ellipse(s, color, rim)
        pygame.draw.ellipse(s, dark, rim, ow)
        for dx in (-9, 9):
            pygame.draw.ellipse(s, (60, 170, 70), R(50 + dx - 9, 6, 18, 10))
            pygame.draw.ellipse(s, (25, 100, 40), R(50 + dx - 9, 6, 18, 10), ow)
        circle((230, 30, 40), 50, 10, 5)
        face(50, 50)
    return smooth_down(s, (size, size))


def letter_outline(font):
    return max(2, round(font.get_height() * 0.04))


def render_letter(font, ch, color):
    """A big letter in colour with a darker outline, like the stamps."""
    face = font.render(ch, True, color)
    edge = font.render(ch, True, darker(color))
    ow = letter_outline(font)
    w, h = face.get_size()
    s = pygame.Surface((w + 2 * ow, h + 2 * ow), pygame.SRCALPHA)
    for i in range(16):
        a = i * math.pi / 8
        s.blit(edge, (round(ow + ow * math.cos(a)), round(ow + ow * math.sin(a))))
    s.blit(face, (ow, ow))
    return s


def draw_dashed_rect(s, color, rect, dash, width):
    x0, y0, x1, y1 = rect.left, rect.top, rect.right - 1, rect.bottom - 1
    for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        for i in range(0, int(length), 2 * dash):
            t0, t1 = i / length, min(1.0, (i + dash) / length)
            pygame.draw.line(s, color, (a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                             (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1), width)


def render_note(i, size, font=None):
    """A smiling quaver in note i's colour, with its name underneath when a font is given."""
    k = 3
    S = size * k
    s = pygame.Surface((S, S), pygame.SRCALPHA)
    u = S / 100
    color = SOLFA[i][1]
    dark = darker(color)

    def P(x, y):
        return (x * u, y * u)

    def curve(a, b, c, d, n=16):
        """Points along a Bezier curve."""
        pts = []
        for j in range(n + 1):
            t = j / n
            w = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
            pts.append(P(*(sum(q * v[axis] for q, v in zip(w, (a, b, c, d))) for axis in (0, 1))))
        return pts

    ca, sa = math.cos(-0.35), math.sin(-0.35)
    head = []
    for j in range(48):
        x, y = 25 * math.cos(j * math.pi / 24), 19.5 * math.sin(j * math.pi / 24)
        head.append(P(37 + x * ca - y * sa, 63 + x * sa + y * ca))
    flag = (curve((59, 11), (62, 29), (90, 30), (80, 57))
            + curve((80, 57), (82, 43), (70, 39), (59, 36)))

    # Every part in the outline colour first, then every part in the note's own
    # colour: the parts melt into one shape with a single outline round it.
    for col, grow in ((dark, 2.8), (color, 0)):
        fat_polygon(s, col, head, (1 + grow) * u)
        fat_line(s, col, P(58.5, 11), P(58.5, 58), (4.2 + grow) * u)
        fat_polygon(s, col, flag, (1.6 + grow) * u)
    shine = lighter(color, 0.6)
    gleam = curve((19, 63), (20, 54), (26, 50), (33, 48.5))
    for a, b in zip(gleam, gleam[1:]):
        fat_line(s, shine, a, b, 1.7 * u)
    fat_line(s, shine, P(57.3, 14), P(57.3, 34), 1.1 * u)

    feature = WHITE if luma(color) < 90 else INK
    for x in (30, 46):
        pygame.draw.circle(s, feature, P(x, 61), 3.5 * u)
        pygame.draw.circle(s, WHITE if feature == INK else color, P(x - 1.1, 59.8), 1.1 * u)
    smile = curve((32, 68), (35, 74.5), (41, 74.5), (44, 68))
    for a, b in zip(smile, smile[1:]):
        fat_line(s, feature, a, b, 1.3 * u)
    if font is not None:
        label = font.render(SOLFA[i][0], True, dark)
        h = round(12.5 * u)
        label = pygame.transform.smoothscale(label, (round(label.get_width() * h / label.get_height()), h))
        s.blit(label, label.get_rect(center=P(37, 93.7)))
    return smooth_down(s, (size, size))


def make_icon(size):
    s = pygame.Surface((size, size), pygame.SRCALPHA)
    pygame.draw.rect(s, BIRCH_DARK, s.get_rect(), border_radius=size // 5)
    pygame.draw.rect(s, BIRCH, s.get_rect().inflate(-size // 32, -size // 32), border_radius=size // 6)
    pygame.draw.rect(s, (255, 250, 235), s.get_rect().inflate(-size // 7, -size // 7), border_radius=size // 8)
    cx, cy = size / 2, size * 0.62
    band = size * 0.045
    for i, col in enumerate(RAINBOW):
        pygame.draw.circle(s, col, (cx, cy), size * 0.4 - i * band,
                           draw_top_left=True, draw_top_right=True)
    pygame.draw.circle(s, (255, 250, 235), (cx, cy), size * 0.4 - 7 * band,
                       draw_top_left=True, draw_top_right=True)
    train = make_train_sprite(round(size * 0.6))
    s.blit(train, train.get_rect(center=(cx, size * 0.74)))
    return s


# ------------------------------------------------------------------- sound

class Sounds:
    def __init__(self, enabled=True):
        self.ok = False
        self.snd = {}
        if not enabled:
            return
        try:
            import numpy as np
            self.np = np
            pygame.mixer.init(44100, -16, 2, 512, allowedchanges=0)
            pygame.mixer.set_num_channels(24)
            self.rate, _, self.channels = pygame.mixer.get_init()
            self._build()
            self.ok = True
        except Exception as exc:  # no audio device, no numpy... paint quietly
            print(f"Euan Paint: sound disabled ({exc})", file=sys.stderr)

    def _t(self, dur):
        return self.np.arange(int(self.rate * dur)) / self.rate

    def _make(self, wave, vol):
        np = self.np
        peak = np.max(np.abs(wave)) or 1
        data = (np.clip(wave / peak * vol, -1, 1) * 32767).astype(np.int16)
        if self.channels > 1:
            data = np.repeat(data[:, None], self.channels, axis=1)
        return pygame.sndarray.make_sound(np.ascontiguousarray(data))

    def _build(self):
        np = self.np
        tau = 2 * np.pi
        rng = np.random.default_rng(7)

        def noise(n, smooth):
            return np.convolve(rng.standard_normal(n), np.ones(smooth) / smooth, mode="same")

        # Pentatonic xylophone notes, one per colour.
        steps = [0, 2, 4, 7, 9, 12, 14, 16, 19, 21, 24, 26, 28, 31]
        self.notes = []
        for st in steps[:len(PALETTE)]:
            f = 523.25 * 2 ** (st / 12)
            t = self._t(0.45)
            w = np.sin(tau * f * t) + 0.35 * np.sin(2 * tau * f * t) + 0.12 * np.sin(3 * tau * f * t)
            w *= np.exp(-t * 7) * np.minimum(1, t / 0.004)
            self.notes.append(self._make(w, 0.35))

        t = self._t(0.13)
        f = 260 + 1400 * (t / 0.13) ** 1.5
        self.snd["pop"] = self._make(np.sin(tau * np.cumsum(f) / self.rate)
                                     * np.exp(-t * 22) * np.minimum(1, t / 0.003), 0.45)

        t = self._t(0.16)
        self.snd["chuff"] = [self._make(noise(len(t), 10 + 4 * i) * np.exp(-t * 28), 0.3)
                             for i in range(3)]

        t = self._t(0.8)
        vib = 1 + 0.008 * np.sin(tau * 5.5 * t)
        w = sum(np.sin(tau * np.cumsum(f0 * vib) / self.rate) for f0 in (587, 740, 880))
        w = w + 0.4 * noise(len(t), 3)
        env = np.minimum(1, t / 0.04) * np.clip((0.8 - t) / 0.2, 0, 1)
        self.snd["whistle"] = self._make(w * env, 0.3)

        t = self._t(0.6)
        self.snd["whoosh"] = self._make(noise(len(t), 6) * np.sin(np.pi * t / 0.6) ** 2, 0.4)

        t = self._t(0.06)
        self.snd["click"] = self._make(np.sin(tau * 1300 * t) * np.exp(-t * 70), 0.3)

        def semi(st, base=523.25):
            return base * 2 ** (st / 12)

        def bell(f, dur=0.5, decay=8.0):
            t = self._t(dur)
            return ((np.sin(tau * f * t) + 0.3 * np.sin(2 * tau * f * t))
                    * np.exp(-t * decay) * np.minimum(1, t / 0.003))

        def sweep(f0, f1, dur, curve=1.0):
            t = self._t(dur)
            f = f0 + (f1 - f0) * (t / dur) ** curve
            return np.sin(tau * np.cumsum(f) / self.rate), t

        # Musical notes: a soft music-box tone for each note of the scale.
        self.snd["solfa"] = []
        for st in SOLFA_STEPS:
            f = semi(st)
            t = self._t(1.0)
            w = (np.sin(tau * f * t) + 0.45 * np.sin(2 * tau * f * t) * np.exp(-t * 6)
                 + 0.15 * np.sin(3 * tau * f * t) * np.exp(-t * 10))
            self.snd["solfa"].append(self._make(w * np.exp(-t * 3.5) * np.minimum(1, t / 0.005), 0.4))

        def seq(parts, total):
            out = np.zeros(int(self.rate * total))
            for start, w in parts:
                i = int(start * self.rate)
                n = min(len(w), len(out) - i)
                out[i:i + n] += w[:n]
            return out

        # Glitter: little high bell tinkles.
        self.snd["tinkle"] = [self._make(seq([(0, bell(semi(st, 1046.5), 0.4, 14)),
                                              (0.05, bell(semi(st + 7, 1046.5), 0.35, 16))], 0.45),
                                         0.18)
                              for st in (0, 2, 4, 7, 9, 12)]

        # Paint bucket: a downward "bloop" with a bubbly splash.
        w, t = sweep(900, 170, 0.32, 0.6)
        self.snd["sploosh"] = self._make(w * np.exp(-t * 9) + 0.25 * noise(len(t), 4)
                                         * np.exp(-t * 20), 0.45)

        # Undo: a quick two-step "bwoop" down.
        w1, t1 = sweep(880, 620, 0.09)
        w2, t2 = sweep(620, 380, 0.12)
        self.snd["undo"] = self._make(seq([(0, w1 * np.sin(np.pi * t1 / 0.09)),
                                           (0.1, w2 * np.sin(np.pi * t2 / 0.12))], 0.24), 0.35)

        # A noise for every stamp.
        stamp = {}
        stamp["star"] = seq([(i * 0.07, bell(semi(st, 1046.5), 0.5, 9))
                             for i, st in enumerate((0, 4, 7, 12))], 0.8)
        thump, t = sweep(120, 55, 0.18)
        thump *= np.exp(-t * 16)
        stamp["heart"] = seq([(0, thump), (0.2, thump * 0.8)], 0.42)
        chirps = []
        for i, base in enumerate((950, 900, 850, 800)):
            w, t = sweep(base, base * 1.35, 0.07)
            chirps.append((i * 0.09, w * np.sin(np.pi * t / 0.07)))
        stamp["smiley"] = seq(chirps, 0.4)
        stamp["flower"] = seq([(i * 0.05, bell(semi(st), 0.6, 6))
                               for i, st in enumerate((24, 21, 19, 16, 14, 12))], 0.9)
        t = self._t(0.8)
        stamp["sun"] = (sum(np.sin(tau * semi(st) * t) for st in (0, 4, 7, 12))
                        * np.minimum(1, t / 0.15) * np.exp(-np.maximum(0, t - 0.15) * 5))
        bubbles = []
        for i in range(3):
            w, t = sweep(300 + 150 * i, 1300 + 200 * i, 0.06, 2)
            bubbles.append((i * 0.09, w * np.sin(np.pi * t / 0.06)))
        stamp["fish"] = seq(bubbles, 0.3)
        t = self._t(0.13)
        beep = sum(np.sin(tau * 520 * k * t) / k for k in (1, 3, 5)) * np.minimum(1, t / 0.01) \
            * np.clip((0.13 - t) / 0.02, 0, 1)
        stamp["car"] = seq([(0, beep), (0.19, beep)], 0.34)
        t = self._t(0.45)
        stamp["train"] = (sum(np.sin(tau * f0 * t) for f0 in (587, 740, 880))
                          * np.minimum(1, t / 0.03) * np.clip((0.45 - t) / 0.12, 0, 1))
        t = self._t(0.4)
        stamp["butterfly"] = (np.sin(tau * 1500 * t) * (0.5 + 0.5 * np.sin(tau * 22 * t))
                              * np.sin(np.pi * t / 0.4))
        w, t = sweep(150, 1400, 0.7, 1.5)
        stamp["rocket"] = (w + 0.6 * noise(len(t), 3)) * np.minimum(1, t / 0.1) \
            * np.clip((0.7 - t) / 0.25, 0, 1)
        # Christmas stamps.
        stamp["tree"] = seq([(i * 0.06, bell(semi(st, 1046.5), 0.6, 8))
                             for i, st in enumerate((12, 7, 4, 0, 4, 7, 12))], 1.0)
        boof, t = sweep(260, 120, 0.22)
        boof = (boof + 0.5 * noise(len(t), 12)) * np.exp(-t * 14)
        stamp["snowman"] = seq([(0, boof), (0.16, boof * 0.7), (0.3, boof * 0.5)], 0.55)

        def chord(sts, dur):
            t = self._t(dur)
            w = sum(np.sin(tau * semi(st, 392) * t) + 0.4 * np.sin(2 * tau * semi(st, 392) * t)
                    for st in sts)
            return w * np.minimum(1, t / 0.02) * np.clip((dur - t) / (dur * 0.4), 0, 1)
        stamp["present"] = seq([(0, chord((0, 4, 7), 0.12)), (0.16, chord((5, 9, 12), 0.5))], 0.7)
        w, t = sweep(500, 1600, 0.35, 0.8)
        stamp["candycane"] = w * np.sin(np.pi * t / 0.35)
        jingle = [(0.05 * i + rng.uniform(0, 0.03),
                   bell(rng.uniform(2200, 3400), 0.25, 22) + 0.4 * noise(int(self.rate * 0.25), 2)
                   * np.exp(-self._t(0.25) * 40))
                  for i in range(10)]
        stamp["bell"] = seq(jingle, 0.8)
        for name, wave in stamp.items():
            self.snd["stamp_" + name] = self._make(wave, 0.4)

    def solfa(self, i):
        if self.ok:
            self.snd["solfa"][i].play()

    def play(self, name):
        if not self.ok:
            return
        snd = self.snd[name]
        if isinstance(snd, list):
            snd = random.choice(snd)
        snd.play()

    def note(self, i):
        if self.ok:
            self.notes[i % len(self.notes)].play()


# ------------------------------------------------------------------ volume

class SystemVolume:
    """Turns the computer's volume up and down.

    While the app holds the keyboard (so a toddler can't escape), the desktop
    never sees the volume keys, so the app does their job itself. On Windows
    the volume keys still reach Windows, so nothing is done here.
    """
    STEP = 5  # percent per key press, like GNOME

    def __init__(self):
        self.tool = next((t for t in ("wpctl", "pactl", "amixer") if shutil.which(t)), None)
        self.enabled = sys.platform.startswith("linux") and self.tool is not None

    def _run(self, *args):
        try:
            return subprocess.run(args, capture_output=True, text=True, timeout=1).stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    def change(self, step):
        sign = "+" if step > 0 else "-"
        if self.tool == "wpctl":
            self._run("wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{self.STEP}%{sign}")
        elif self.tool == "pactl":
            level, _ = self.level()
            if step < 0 or level is None or level < 1.0:
                self._run("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{sign}{self.STEP}%")
        elif self.tool == "amixer":
            self._run("amixer", "-q", "sset", "Master", f"{self.STEP}%{sign}")

    def toggle_mute(self):
        if self.tool == "wpctl":
            self._run("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle")
        elif self.tool == "pactl":
            self._run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle")
        elif self.tool == "amixer":
            self._run("amixer", "-q", "sset", "Master", "toggle")

    def level(self):
        """(volume from 0 to 1, or None if unknown; muted)."""
        if self.tool == "wpctl":
            out = self._run("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@")
            m = re.search(r"Volume:\s*([\d.]+)", out)
            return (float(m.group(1)) if m else None), "MUTED" in out
        if self.tool == "pactl":
            m = re.search(r"(\d+)%", self._run("pactl", "get-sink-volume", "@DEFAULT_SINK@"))
            muted = "yes" in self._run("pactl", "get-sink-mute", "@DEFAULT_SINK@")
            return (int(m.group(1)) / 100 if m else None), muted
        if self.tool == "amixer":
            out = self._run("amixer", "sget", "Master")
            m = re.search(r"\[(\d+)%\]", out)
            return (int(m.group(1)) / 100 if m else None), "[off]" in out
        return None, False


# --------------------------------------------------------------------- app

class App:
    def __init__(self, screen, sounds, voice=True, windowed=False, window=None, mouse_scale=1.0,
                 volume=None, christmas=None):
        self.screen = screen
        self.christmas = is_christmas_season() if christmas is None else christmas
        self.stamps = STAMPS + CHRISTMAS_STAMPS if self.christmas else list(STAMPS)
        self.volume = volume if volume is not None else SystemVolume()
        self.volume_osd = None      # (level, muted, shown until)
        self.volume_repeat_at = 0.0
        self.window = window
        self.W, self.H = screen.get_size()
        # Mouse events arrive in window units; the screen surface is in real pixels.
        self.mouse_scale = mouse_scale
        # How many real pixels make one "design" pixel, so everything keeps the
        # same size on screen however dense the monitor is.
        self.S = mouse_scale if mouse_scale > 1.01 else max(1.0, self.H / 1200)
        self.sizes = [{k: v * self.S for k, v in sz.items()} for sz in SIZES]
        for sz in self.sizes:
            sz["stamp"] = round(sz["stamp"])
        self.sounds = sounds
        self.voice = voice and shutil.which("spd-say") is not None
        self.windowed = windowed
        self.layout()

        self.canvas = pygame.Surface(self.canvas_rect.size).convert(screen)
        # Keep undo history to roughly 400 MB, however big the screen is.
        self.undo_steps = max(5, min(UNDO_STEPS, int(4e8 / (self.canvas_rect.w * self.canvas_rect.h * 4))))
        self.canvas.fill(WHITE)
        self.dirty = False

        self.tool = "brush"
        self.color_i = 0
        self.size_i = 1
        self.stamp_i = 0
        self.bounces = {}     # tool name or stamp number -> time it was last bounced
        self.notes = []       # musical notes: dict(pos (canvas-local), i, size, played)
        self.note_i = 0       # which note of the scale the next tap adds
        self.note_under = None  # note the pointer is on while dragging, so it plays once

        self.drawing = False
        self.mouse = self.prev = self.canvas_rect.center
        self.last_stamp_pos = None
        self.tdir = (1.0, 0.0)
        self.chuff_travel = 0.0
        self.smoke_travel = 0.0

        self.anims = []       # [surface, canvas-local centre, start time]
        self.confetti = []    # [x, y, vx, vy, life, max_life, colour, radius]
        self.smoke = []       # [x, y, vx, vy, life, max_life, radius]
        self.twinkles = []    # [x, y, life, max_life, radius, colour, angle]
        self.fills = []       # [surface, canvas-local rect, canvas-local origin, start, duration]
        self.clear_fx = None  # (old canvas, start time)
        self.undo_fx = None   # (canvas before undo, start time)
        self.undo_stack = []  # canvas snapshots, oldest first
        self.help_until = -1.0
        self.glitter_travel = 0.0
        self.track = None     # railway being drawn: dict(pts, heads, gauge)
        self.railways = []    # finished railways: dict(pts, heads, gauge, cum)
        self.trains = []      # trains running along railways
        self.rainbow = None   # rainbow being drawn: dict(pts, stripe)
        self.rainbows = []    # finished rainbows: dict(pts, stripe, cum)
        self.sparkle_runs = []  # bursts of sparkles racing along rainbows
        self.next_sparkle_at = 0.0
        self.sparkle_target = None
        self.train_next = None  # newly drawn railway the train should visit next
        self.sprite_cache = {}
        self.tunnel_cache = {}
        self.text_box = None   # box being typed in: dict(rect (canvas-local), text, typed_at)
        self.text_drag = None  # canvas-local corner of a box being dragged out
        self.letter_cache = {}
        self.letter_fonts = {}

        self.pressed = set()
        self.shake = []          # recent (time, dx, dy) mouse moves
        self.cursor_boost = 0.0  # 0..1, how big the "here I am" pointer is
        self.exit_hold = 0.0
        self.running = True

        self.now = 0.0
        self.color_changed_at = -10.0
        self.speech = None  # (when, spd-say arguments)
        self.last_wheel = self.last_pop = self.last_key_stamp = -10.0
        self.last_whistle = -10.0

        self.stamp_cache = {}
        self.ui_cache = {}
        self.lift = {}        # button -> how raised it is, 0 (flat) to 1 (picked)
        self.last_button = {}  # button -> cache key of the picture it last showed
        self.build_until = 0.0
        self.frame = self._make_frame()
        self.puff_cache = {}
        self.puff = self._make_puff()
        self.font = pygame.font.Font(None, max(26, self.H // 30))
        self.splash = self._make_splash()

    # ----------------------------------------------------------- layout
    def layout(self):
        W, H, S = self.W, self.H, self.S
        self.TOOL_W = round(max(96 * S, min(150 * S, W // 13)))
        self.BAR_H = round(max(90 * S, min(130 * S, H // 9)))
        avail = H - self.BAR_H
        # At Christmas a second stamp column sits between the canvas and the
        # usual stamps, so the everyday stamps keep their place and size.
        right = 2 * self.TOOL_W if self.christmas else self.TOOL_W
        self.canvas_rect = pygame.Rect(self.TOOL_W, 0, W - self.TOOL_W - right, avail)

        def column(n, x0):
            b = int(min(self.TOOL_W - 20 * S, avail / n - 12 * S))
            gap = (avail - b * n) / (n + 1)
            x = x0 + (self.TOOL_W - b) // 2
            return b, [pygame.Rect(x, round(gap * (i + 1) + b * i), b, b) for i in range(n)]

        self.tool_size, rects = column(len(TOOLS), 0)
        self.tool_buttons = list(zip(TOOLS, rects))
        self.stamp_size, rects = column(len(STAMPS), W - self.TOOL_W)
        self.stamp_buttons = list(zip(range(len(STAMPS)), rects))
        if self.christmas:
            # Same button size as the everyday stamps, spread down the column.
            n, b = len(CHRISTMAS_STAMPS), self.stamp_size
            gap = (avail - b * n) / (n + 1)
            x = W - 2 * self.TOOL_W + (self.TOOL_W - b) // 2
            self.stamp_buttons += [(len(STAMPS) + i, pygame.Rect(x, round(gap * (i + 1) + b * i), b, b))
                                   for i in range(n)]

        spacing = W / len(PALETTE)
        cy = H - self.BAR_H / 2
        self.swatch_r = min(self.BAR_H * 0.3, spacing * 0.36)
        # Drawn a touch in from the ends, so the first and last fit inside the tray.
        m = 10 * S
        self.swatches = [(m + (W - 2 * m) * (i + 0.5) / len(PALETTE), cy) for i in range(len(PALETTE))]
        self.swatch_spacing = spacing

    @property
    def color(self):
        return PALETTE[self.color_i][1]

    @property
    def size(self):
        return self.sizes[self.size_i]

    def grab(self):
        if self.windowed:
            return
        if self.window is not None:
            self.window.grab_mouse = True
            self.window.grab_keyboard = True
            return
        pygame.event.set_grab(True)
        try:
            pygame.event.set_keyboard_grab(True)
        except (AttributeError, pygame.error):
            pass

    # ----------------------------------------------------------- events
    def handle(self, e):
        t = e.type
        pos = getattr(e, "pos", None)
        if pos is not None and self.mouse_scale != 1.0:
            pos = (round(pos[0] * self.mouse_scale), round(pos[1] * self.mouse_scale))
        if t == pygame.QUIT:
            # Alt+F4 and friends: ignored in fullscreen, only a grown-up exits.
            if self.windowed:
                self.running = False
        elif t == pygame.WINDOWFOCUSLOST:
            self.pressed.clear()
            self.end_stroke()
        elif t == pygame.WINDOWFOCUSGAINED:
            self.grab()
        elif t == pygame.KEYDOWN:
            self.pressed.add(e.key)
            self.on_key(e.key, e.unicode)
        elif t == pygame.KEYUP:
            self.pressed.discard(e.key)
        elif t == pygame.MOUSEWHEEL:
            v = e.y or -e.x
            if v and self.now - self.last_wheel > 0.05:
                self.last_wheel = self.now
                self.set_color((self.color_i + (1 if v < 0 else -1)) % len(PALETTE))
        elif t == pygame.MOUSEBUTTONDOWN:
            self.mouse = pos
            if e.button in (1, 2):
                self.press(pos)
            elif e.button == 3:
                if self.tool == "stamp":
                    self.stamp_i = (self.stamp_i + 1) % len(self.stamps)
                self.bounces[self.stamp_i] = self.now
                self.tool = "stamp"
                self.sounds.play("click")
        elif t == pygame.MOUSEBUTTONUP:
            if e.button in (1, 2):
                self.end_stroke()
        elif t == pygame.MOUSEMOTION:
            self.shake.append((self.now, pos[0] - self.mouse[0], pos[1] - self.mouse[1]))
            self.mouse = pos
            self.motion(pos)

    def on_key(self, key, text=""):
        if key == pygame.K_ESCAPE:
            self.help_until = self.now + 6
            return
        if key == pygame.K_z and self.pressed & CTRL_KEYS:
            self.undo()
            return
        if key in (KEY_VOLUME_UP, KEY_VOLUME_DOWN) or key in MUTE_KEYS:
            self.volume_key(key)
            self.volume_repeat_at = self.now + 0.45
            return
        if key in MEDIA_KEYS or key in MODIFIER_KEYS or self.pressed & CTRL_KEYS:
            return
        if self.tool == "text":
            self.type_key(key, text)
            return
        if self.now - self.last_key_stamp < 0.07:
            return
        self.last_key_stamp = self.now
        size = round(random.randint(80, 150) * self.S)
        area = self.canvas_rect.inflate(-size, -size)
        pos = (random.randint(area.left, area.right), random.randint(area.top, area.bottom))
        color = random.choice(PALETTE[:-1])[1]
        self.push_undo()
        self.place_stamp(pos, random.choice(self.stamps), color, size, rot=random.uniform(-15, 15))

    def volume_key(self, key):
        """Do what the volume keys would do on the desktop, with a volume bar on screen."""
        if not self.volume.enabled:
            return
        if key in MUTE_KEYS:
            self.volume.toggle_mute()
        else:
            _, muted = self.volume.level()
            if muted and key == KEY_VOLUME_UP:
                self.volume.toggle_mute()
            self.volume.change(1 if key == KEY_VOLUME_UP else -1)
        level, muted = self.volume.level()
        self.volume_osd = (level, muted, self.now + 1.5)
        if not muted:
            self.sounds.play("click")

    def press(self, pos):
        if not self.canvas_rect.collidepoint(pos):
            self.click_ui(pos)
            return
        self.drawing = True
        self.prev = pos
        if self.tool not in ("bucket", "text"):
            self.push_undo()
        if self.tool in ("brush", "eraser"):
            self.paint_segment(pos, pos)
        elif self.tool == "glitter":
            self.glitter_segment(pos, pos)
            self.sounds.play("tinkle")
        elif self.tool == "railway":
            self.track = dict(pts=[self.to_canvas(pos)], heads=[self.tdir],
                              gauge=self.size["gauge"])
        elif self.tool == "bucket":
            self.drawing = False
            self.flood_fill(pos)
        elif self.tool == "rainbow":
            self.rainbow = dict(pts=[], stripe=self.size["stripe"])
            self.sounds.play("tinkle")
        elif self.tool == "stamp":
            self.place_stamp(pos, self.stamps[self.stamp_i], self.color, self.size["stamp"])
        elif self.tool == "text":
            self.commit_text()
            self.text_drag = self.to_canvas(pos)
        elif self.tool == "music":
            note = self.note_at(pos)
            if note:
                self.undo_stack.pop()  # just playing a note changes nothing
                self.play_note(note)
            else:
                self.add_note(pos)
                note = self.notes[-1]
            self.note_under = note

    def motion(self, pos):
        a, self.prev = self.prev, pos
        if self.tool == "rainbow":
            self.train_segment(a, pos, draw=self.drawing)
        elif self.tool == "railway":
            if self.drawing and self.track:
                self.rail_segment(pos)
            else:
                self.train_segment(a, pos, draw=False)
        if not self.drawing:
            return
        if self.tool in ("brush", "eraser"):
            self.paint_segment(a, pos)
        elif self.tool == "glitter":
            self.glitter_segment(a, pos)
        elif self.tool == "music":
            # Running a finger across the notes plays each one, like a xylophone.
            note = self.note_at(pos)
            if note is not None and note is not self.note_under:
                self.play_note(note)
            self.note_under = note
        elif self.tool == "stamp" and self.canvas_rect.collidepoint(pos):
            lx, ly = self.last_stamp_pos or (-9999, -9999)
            if math.hypot(pos[0] - lx, pos[1] - ly) > self.size["stamp"] * 0.9:
                self.place_stamp(pos, self.stamps[self.stamp_i], self.color, self.size["stamp"])

    def click_ui(self, pos):
        for name, rect in self.tool_buttons:
            if rect.collidepoint(pos):
                if name in ("clear", "undo"):
                    self.bounces[name] = self.now
                if name == "clear":
                    self.clear()
                elif name == "undo":
                    self.undo()
                elif name == "size" and self.tool not in SIZED_TOOLS:
                    # Size does nothing for this tool, so they most likely wanted
                    # to paint: hand them the brush and bounce it so they see it.
                    self.tool = "brush"
                    self.bounces["brush"] = self.now
                    self.sounds.play("click")
                elif name == "size":
                    self.size_i = (self.size_i + 1) % len(SIZES)
                    self.bounces["size"] = self.now
                    self.sounds.play("click")
                else:
                    self.tool = name
                    self.bounces[name] = self.now
                    if name == "music":
                        self.sounds.solfa(self.note_i)
                    else:
                        self.sounds.play({"rainbow": "tinkle", "glitter": "tinkle",
                                          "bucket": "sploosh"}.get(name, "click"))
                return
        for i, rect in self.stamp_buttons:
            if rect.collidepoint(pos):
                self.tool = "stamp"
                self.stamp_i = i
                self.bounces[i] = self.now
                self.sounds.play("stamp_" + self.stamps[i])
                return
        if pos[1] > self.H - self.BAR_H:
            i = int(pos[0] // self.swatch_spacing)
            if 0 <= i < len(PALETTE):
                self.set_color(i)

    def set_color(self, i):
        self.color_i = i
        self.color_changed_at = self.now
        if self.tool == "eraser":
            self.tool = "brush"
        self.sounds.note(i)
        self.speech = (self.now + 0.5, ["spd-say", "-r", "-20", PALETTE[i][0]])

    # ---------------------------------------------------------- painting
    def to_canvas(self, p):
        return (p[0] - self.canvas_rect.x, p[1] - self.canvas_rect.y)

    def paint_segment(self, a, b):
        if self.tool == "eraser" and self.notes:
            r = self.size["eraser"]
            self.notes = [n for n in self.notes
                          if math.hypot(self.canvas_rect.x + n["pos"][0] - b[0],
                                        self.canvas_rect.y + n["pos"][1] - b[1]) > r + n["size"] * 0.2]
        if self.tool == "eraser":
            radius, color = self.size["eraser"], WHITE
        else:
            radius, color = self.size["brush"], self.color
        a, b = self.to_canvas(a), self.to_canvas(b)
        dist = math.hypot(b[0] - a[0], b[1] - a[1])
        steps = max(1, int(dist / max(1.0, radius * 0.35)))
        for i in range(steps + 1):
            t = i / steps
            pygame.draw.aacircle(self.canvas, color,
                                 (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), radius)
        self.dirty = True

    def train_segment(self, a, b, draw):
        """Move the train from a to b, laying rainbow track behind it when drawing."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        dist = math.hypot(dx, dy)
        if dist < 0.01:
            return
        ux, uy = dx / dist, dy / dist
        tx, ty = self.tdir
        sw = self.size["stripe"]
        ox, oy = self.canvas_rect.topleft
        n = max(1, int(dist / (2 * self.S)))
        for i in range(1, n + 1):
            # Ease the heading so the stripes bend smoothly instead of kinking.
            tx, ty = tx * 0.86 + ux * 0.14, ty * 0.86 + uy * 0.14
            norm = math.hypot(tx, ty) or 1
            tx, ty = tx / norm, ty / norm
            if draw:
                px = a[0] + dx * i / n - ox
                py = a[1] + dy * i / n - oy
                rb = self.rainbow
                if rb is not None and (not rb["pts"] or math.hypot(px - rb["pts"][-1][0],
                                                                  py - rb["pts"][-1][1]) >= 6):
                    rb["pts"].append((px, py))
                for k, col in enumerate(RAINBOW):
                    off = (k - 3) * sw
                    pygame.draw.aacircle(self.canvas, col, (px - ty * off, py + tx * off), sw * 0.5 + self.S)
        self.tdir = (tx, ty)
        if not draw:
            return
        self.dirty = True
        self.chuff_travel += dist
        if self.chuff_travel > 90 * self.S:
            self.chuff_travel = 0
            self.sounds.play("tinkle")
        # The star leaves a trail of twinkles over the rainbow behind it.
        self.smoke_travel += dist
        while self.smoke_travel > 12 * self.S:
            self.smoke_travel -= 12 * self.S
            off = random.uniform(-3.5, 3.5) * sw
            back = random.uniform(15, 40) * self.S
            self.twinkles.append([b[0] - tx * back - ty * off, b[1] - ty * back + tx * off, 0.6, 0.6,
                                  random.uniform(6, 12) * self.S, random.choice((WHITE, GOLD, (255, 240, 170))),
                                  random.uniform(0, math.pi / 4)])

    def stamp_surface(self, shape, color, size):
        key = (shape, color, size)
        surf = self.stamp_cache.get(key)
        if surf is None:
            if len(self.stamp_cache) > 400:
                self.stamp_cache.clear()
            surf = self.stamp_cache[key] = render_stamp(shape, color, size)
        return surf

    def place_stamp(self, pos, shape, color, size, rot=0.0):
        surf = self.stamp_surface(shape, color, size)
        if rot:
            surf = pygame.transform.rotozoom(surf, rot, 1)
        self.anims.append([surf, self.to_canvas(pos), self.now])
        self.last_stamp_pos = pos
        self.dirty = True
        for _ in range(16):
            a = random.uniform(0, 2 * math.pi)
            sp = random.uniform(150, 420) * self.S
            col = color if random.random() < 0.4 else random.choice(RAINBOW)
            self.confetti.append([pos[0], pos[1], math.cos(a) * sp, math.sin(a) * sp - 150 * self.S,
                                  0.7, 0.7, col, random.uniform(4, 8) * self.S])
        if self.now - self.last_pop > 0.05:
            self.last_pop = self.now
            self.sounds.play("stamp_" + shape)

    # ------------------------------------------------------------ typing
    def type_key(self, key, text):
        """Typing mode: keys go into the text box, like the text tool in Windows Paint."""
        box = self.text_box
        if key == pygame.K_BACKSPACE:
            if box and box["text"]:
                box["text"] = box["text"][:-1]
                box["typed_at"] = self.now - 0.2  # no pop for the letter left at the end
                self.sounds.play("click")
            return
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            ch = "\n"
        else:
            # As typed: small letters, capitals with Shift or Caps Lock.
            ch = text
            if len(ch) != 1 or not ch.isprintable():
                return
        if box is None:
            box = self.open_text_box()
        new = box["text"] + ch
        if box["rect"].top + self.text_height(new, box["rect"].w) > self.canvas_rect.h:
            self.sounds.play("click")  # the box is full to the bottom of the page
            return
        box["text"] = new
        box["typed_at"] = self.now
        if ch.isalnum():
            self.sounds.note(ord(ch.lower()) - ord("a") if ch.isalpha() else int(ch) if ch.isdigit() else 0)
            self.speech = (self.now + 0.15, ["spd-say", "-r", "-20", "-c", ch])
        elif ch.strip():
            self.sounds.play("click")

    def letter_font(self):
        """The font for typed letters, sized by the Size button."""
        px = round(self.size["stamp"] * 1.2)
        font = self.letter_fonts.get(px)
        if font is None:
            font = self.letter_fonts[px] = pygame.font.Font(None, px)
        return font

    def glyph(self, ch):
        font = self.letter_font()
        key = (ch, self.color, font.get_height())
        surf = self.letter_cache.get(key)
        if surf is None:
            if len(self.letter_cache) > 400:
                self.letter_cache.clear()
            surf = self.letter_cache[key] = render_letter(font, ch, self.color)
        return surf

    def text_metrics(self):
        """(outline width, line height, padding inside the box)."""
        font = self.letter_font()
        return letter_outline(font), font.get_height(), round(10 * self.S)

    def text_width(self, line):
        ow = letter_outline(self.letter_font())
        return sum(self.glyph(ch).get_width() - ow for ch in line) + ow

    def text_lines(self, text, width):
        """Break text into lines that fit width, wrapping between words where it can."""
        width -= 2 * self.text_metrics()[2]
        lines = []
        for para in text.split("\n"):
            line = ""
            for ch in para:
                if not line or self.text_width(line + ch) <= width:
                    line += ch
                    continue
                cut = line.rfind(" ")
                if ch != " " and cut > 0:
                    lines.append(line[:cut])
                    line = line[cut + 1:] + ch
                else:
                    lines.append(line)
                    line = "" if ch == " " else ch
            lines.append(line)
        return lines

    def text_height(self, text, width):
        _, line_h, pad = self.text_metrics()
        return len(self.text_lines(text, width)) * line_h + 2 * pad

    def open_text_box(self, rect=None):
        """Start a text box: the rectangle dragged out, or one line across the page at the pointer."""
        self.commit_text()
        S = self.S
        _, line_h, pad = self.text_metrics()
        m = round(16 * S)
        cw, ch = self.canvas_rect.size
        if rect is None or rect.w < 40 * S:
            if self.canvas_rect.collidepoint(self.mouse):
                x, y = self.to_canvas(self.mouse)
                x, y = x - pad, y - line_h / 2 - pad  # the pointer sits in the first line
            else:
                x, y = m, m
            rect = pygame.Rect(round(x), round(y), round(cw - m - x), 0)
        rect.w = max(rect.w, self.letter_font().size("MMMM")[0] + 2 * pad)
        rect.h = max(rect.h, line_h + 2 * pad)
        rect = rect.clamp(pygame.Rect(0, 0, cw, ch)).clip(pygame.Rect(0, 0, cw, ch))
        self.text_box = dict(rect=rect, text="", typed_at=self.now)
        self.sounds.play("click")
        return self.text_box

    def commit_text(self):
        """Paint the text box into the picture."""
        box, self.text_box = self.text_box, None
        if not box or not box["text"].strip():
            return
        self.push_undo()
        self.draw_text(self.canvas, box, (0, 0), final=True)
        self.dirty = True
        self.sounds.play("pop")

    def draw_text(self, dest, box, offset, final=False):
        ow, line_h, pad = self.text_metrics()
        rect = box["rect"].move(offset)
        lines = self.text_lines(box["text"], rect.w)
        t = (self.now - box["typed_at"]) / 0.2
        for i, line in enumerate(lines):
            x, y = rect.x + pad, rect.y + pad + i * line_h
            for j, ch in enumerate(line):
                surf = self.glyph(ch)
                last = i == len(lines) - 1 and j == len(line) - 1
                if last and not final and t < 1 and box["text"].endswith(ch):
                    # The newest letter pops in like a stamp.
                    k = max(0.01, ease_out_back(t))
                    img = pygame.transform.smoothscale(
                        surf, (max(1, round(surf.get_width() * k)), max(1, round(surf.get_height() * k))))
                    dest.blit(img, img.get_rect(center=(x + surf.get_width() / 2, y + surf.get_height() / 2)))
                else:
                    dest.blit(surf, (x, y))
                x += surf.get_width() - ow
        return lines

    def draw_text_ui(self):
        """The text box being typed in, with its dashed frame and blinking caret,
        or the box being dragged out."""
        scr, S, cr = self.screen, self.S, self.canvas_rect
        dash, width = round(12 * S), max(2, round(3 * S))
        if self.text_drag is not None:
            (x0, y0), (x1, y1) = self.text_drag, self.to_canvas(self.mouse)
            rect = pygame.Rect(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)).move(cr.topleft)
            draw_dashed_rect(scr, (60, 150, 255), rect, dash, width)
        box = self.text_box
        if box is None:
            return
        ow, line_h, pad = self.text_metrics()
        frame = box["rect"].move(cr.topleft)
        frame.h = max(frame.h, self.text_height(box["text"], frame.w))
        draw_dashed_rect(scr, (60, 150, 255), frame, dash, width)
        lines = self.draw_text(scr, box, cr.topleft)
        if self.now - box["typed_at"] > 0.5 and (self.now * 2) % 1 > 0.6:
            return
        font = self.letter_font()
        cap = font.metrics("H")[0][3]
        x = frame.x + pad + self.text_width(lines[-1])
        y = frame.y + pad + (len(lines) - 1) * line_h + ow + font.get_ascent() - cap
        bar = pygame.Rect(round(x), round(y), round(8 * S), round(cap))
        pygame.draw.rect(scr, INK, bar.inflate(round(4 * S), round(4 * S)), border_radius=round(5 * S))
        pygame.draw.rect(scr, self.color, bar, border_radius=round(4 * S))

    def glitter_segment(self, a, b):
        """Scatter sparkles and glitter dots along the stroke."""
        S = self.S
        spread = self.size["brush"] * 2 + 10 * S
        if self.color == WHITE:
            tints = [(225, 225, 235), (200, 205, 220), GOLD]
        else:
            tints = [self.color, lighter(self.color, 0.45), darker(self.color, 0.8), GOLD]
        dist = math.hypot(b[0] - a[0], b[1] - a[1])
        steps = max(1, int(dist / (7 * S)))
        for i in range(steps + 1):
            t = i / steps
            px, py = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
            for _ in range(3):
                ang = random.uniform(0, 2 * math.pi)
                rad = spread * math.sqrt(random.random())
                cx = px + math.cos(ang) * rad - self.canvas_rect.x
                cy = py + math.sin(ang) * rad - self.canvas_rect.y
                col = random.choice(tints)
                if random.random() < 0.35:
                    draw_sparkle(self.canvas, col, (cx, cy), random.uniform(4, 9) * S,
                                 random.uniform(0, math.pi / 4))
                else:
                    pygame.draw.aacircle(self.canvas, col, (cx, cy), random.uniform(1.5, 3.5) * S)
            if random.random() < 0.3:
                ang = random.uniform(0, 2 * math.pi)
                rad = spread * 1.2 * random.random()
                self.twinkles.append([px + math.cos(ang) * rad, py + math.sin(ang) * rad,
                                      0.6, 0.6, random.uniform(10, 18) * S,
                                      random.choice((WHITE, GOLD, lighter(self.color, 0.6))),
                                      random.uniform(0, math.pi / 4)])
        self.dirty = True
        self.glitter_travel += dist
        if self.glitter_travel > 70 * S:
            self.glitter_travel = 0
            self.sounds.play("tinkle")

    def flood_fill(self, pos):
        """Fill the area under pos with the current colour, revealed as a growing ripple."""
        try:
            import numpy as np
        except ImportError:
            return
        self.commit_anims()
        self.commit_fills()
        x, y = (int(v) for v in self.to_canvas(pos))
        px = pygame.surfarray.pixels3d(self.canvas)  # a view, indexed [x, y]
        target = [int(v) for v in px[x, y]]
        if sum(abs(t - c) for t, c in zip(target, self.color)) < 30:
            del px
            self.sounds.play("click")
            return
        # Tolerance soaks up the soft edges of strokes, stamps and sparkles.
        diff = np.abs(px[..., 0].astype(np.int16) - target[0])
        diff += np.abs(px[..., 1].astype(np.int16) - target[1])
        diff += np.abs(px[..., 2].astype(np.int16) - target[2])
        del px
        free_full = (diff <= 90).T  # [y, x]
        del diff
        h, w = free_full.shape

        def grow(m):
            g = m.copy()
            g[1:] |= m[:-1]
            g[:-1] |= m[1:]
            g[:, 1:] |= m[:, :-1]
            g[:, :-1] |= m[:, 1:]
            return g

        def scan(free, sx, sy):
            """Scanline fill of the open cells connected to (sx, sy); consumes free."""
            fh, fw = free.shape
            filled = np.zeros_like(free)
            stack = [(sx, sy)]
            while stack:
                cx, cy = stack.pop()
                row = free[cy]
                if not row[cx]:
                    continue
                blocked = np.flatnonzero(~row[:cx])
                left = blocked[-1] + 1 if blocked.size else 0
                blocked = np.flatnonzero(~row[cx:])
                right = cx + blocked[0] if blocked.size else fw
                filled[cy, left:right] = True
                row[left:right] = False
                for ny in (cy - 1, cy + 1):
                    if 0 <= ny < fh:
                        seg = free[ny, left:right].astype(np.int8)
                        starts = np.flatnonzero(np.diff(np.concatenate(([0], seg))) == 1)
                        stack.extend((left + st, ny) for st in starts)
            return filled

        # Trace the region at half resolution, where it's 4x quicker. A 2x2 block
        # only counts as open if all four pixels are, so thin lines can't be
        # skipped and leaked through; the result is then refined at full size.
        h2, w2 = h // 2, w // 2
        coarse = free_full[:h2 * 2, :w2 * 2].reshape(h2, 2, w2, 2).all(axis=(1, 3))
        cx2, cy2 = min(x // 2, w2 - 1), min(y // 2, h2 - 1)
        if coarse[cy2, cx2]:
            half = scan(coarse, cx2, cy2)
            filled = np.zeros((h, w), dtype=bool)
            filled[:h2 * 2, :w2 * 2] = half.repeat(2, axis=0).repeat(2, axis=1)
            filled &= free_full
            for _ in range(2):  # reclaim open pixels in blocks that touched a line
                filled |= grow(filled) & free_full
        else:
            # Tapped a sliver too thin for the quick search: do it at full size.
            filled = scan(free_full.copy(), x, y)
        # Grow one more pixel so the fill tucks under anti-aliased outlines.
        grown = grow(filled)
        rows = np.flatnonzero(grown.any(axis=1))
        cols = np.flatnonzero(grown.any(axis=0))
        box = pygame.Rect(cols[0], rows[0], cols[-1] - cols[0] + 1, rows[-1] - rows[0] + 1)
        mask = grown[box.top:box.bottom, box.left:box.right]
        self.push_undo()
        surf = pygame.Surface(box.size, pygame.SRCALPHA)
        surf.fill(self.color)
        alpha = pygame.surfarray.pixels_alpha(surf)
        alpha[:] = (mask.T * 255).astype(np.uint8)
        del alpha
        reach = max(math.hypot(cx - x, cy - y) for cx, cy in
                    (box.topleft, box.topright, box.bottomleft, box.bottomright))
        self.fills.append([surf, box, (x, y), self.now, min(0.6, max(0.25, reach / (1800 * self.S)))])
        self.dirty = True
        self.sounds.play("sploosh")

    def commit_anims(self):
        for surf, (x, y), _ in self.anims:
            self.canvas.blit(surf, surf.get_rect(center=(round(x), round(y))))
        self.anims.clear()

    def commit_fills(self):
        for surf, box, _, _, _ in self.fills:
            self.canvas.blit(surf, box)
        self.fills.clear()

    def end_stroke(self):
        self.note_under = None
        self.drawing = False
        if self.text_drag is not None:
            (x0, y0), (x1, y1) = self.text_drag, self.to_canvas(self.mouse)
            self.text_drag = None
            self.open_text_box(pygame.Rect(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)))
        rb, self.rainbow = self.rainbow, None
        if rb and len(rb["pts"]) > 1:
            cum = [0.0]
            for (x0, y0), (x1, y1) in zip(rb["pts"], rb["pts"][1:]):
                cum.append(cum[-1] + math.hypot(x1 - x0, y1 - y0))
            if cum[-1] >= 80 * self.S:
                rb["cum"] = cum
                self.rainbows.append(rb)
                self.next_sparkle_at = self.now + 1.0
                self.sparkle_target = rb
        track, self.track = self.track, None
        if not track or len(track["pts"]) < 2:
            return
        # Redraw the whole line so rails sit cleanly on top of every sleeper.
        draw_track_smooth(self.canvas, track["pts"], track["heads"], track["gauge"])
        cum = [0.0]
        for (x0, y0), (x1, y1) in zip(track["pts"], track["pts"][1:]):
            cum.append(cum[-1] + math.hypot(x1 - x0, y1 - y0))
        if cum[-1] < track["gauge"] * 12:
            return
        self.add_tunnel_approaches(track, cum)
        cum = track["cum"]
        pts, heads, g, L = track["pts"], track["heads"], track["gauge"], cum[-1]
        track["tunnels"] = [self.build_tunnel(track, 0), self.build_tunnel(track, -1)]
        # Paint the tunnels into the picture: dark inside, the track running into
        # it, then the hill and arch on top.
        for _, inside, pos in track["tunnels"]:
            self.canvas.blit(inside, pos)
        reach = g * TUNNEL_SIZE
        head = bisect.bisect_right(cum, reach) + 1
        phase = track["phase"]
        draw_track_smooth(self.canvas, pts[:head], heads[:head], g, phase=phase)
        draw_track_smooth(self.canvas, pts, heads, g, max(1, bisect.bisect_left(cum, L - reach)), phase=phase)
        for front, _, pos in track["tunnels"]:
            self.canvas.blit(front, pos)
        self.railways.append(track)
        if self.trains:
            self.train_next = track
        else:
            self.launch_train(track)

    def add_tunnel_approaches(self, track, cum):
        """Curve each end of the track round so it runs level into an upright tunnel."""
        pts, g = track["pts"], track["gauge"]
        L = cum[-1]

        def outward(from_end):
            # Direction leaving the track at one end, measured over a few gauges.
            if from_end:
                j = max(0, bisect.bisect_right(cum, L - 3 * g) - 1)
                a, b = pts[j], pts[-1]
            else:
                j = min(len(pts) - 1, bisect.bisect_left(cum, 3 * g))
                a, b = pts[j], pts[0]
            n = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
            return (b[0] - a[0]) / n, (b[1] - a[1]) / n

        def approach(end, u):
            side = 1 if u[0] >= 0 else -1
            # Keep the whole hill on the page vertically.
            h = g * TUNNEL_SIZE * 0.8
            gy = end[1] + u[1] * 2.5 * g
            gy = max(h * TUNNEL_ANCHOR[1] + 2, min(self.canvas_rect.h - h * (1 - TUNNEL_ANCHOR[1]) - 2, gy))
            goal = (end[0] + side * 5 * g, gy)
            c = 2.2 * g
            ctrl = [end, (end[0] + u[0] * c, end[1] + u[1] * c), (goal[0] - side * c, goal[1]), goal]
            out, last, acc = [], end, 0.0
            for i in range(1, 201):
                t = i / 200
                m = 1 - t
                x = m ** 3 * ctrl[0][0] + 3 * m * m * t * ctrl[1][0] + 3 * m * t * t * ctrl[2][0] + t ** 3 * ctrl[3][0]
                y = m ** 3 * ctrl[0][1] + 3 * m * m * t * ctrl[1][1] + 3 * m * t * t * ctrl[2][1] + t ** 3 * ctrl[3][1]
                acc += math.hypot(x - last[0], y - last[1])
                last = (x, y)
                if acc >= self.rail_step or i == 200:
                    out.append((x, y))
                    acc = 0.0
            return out, side

        head, side0 = approach(pts[0], outward(False))
        tail, side1 = approach(pts[-1], outward(True))
        new = head[::-1] + pts + tail
        heads = []
        for i in range(len(new)):
            if len(head) <= i < len(head) + len(pts):
                heads.append(track["heads"][i - len(head)])
                continue
            a, b = new[max(0, i - 1)], new[min(len(new) - 1, i + 1)]
            n = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
            heads.append(((b[0] - a[0]) / n, (b[1] - a[1]) / n))
        cum = [0.0]
        for (x0, y0), (x1, y1) in zip(new, new[1:]):
            cum.append(cum[-1] + math.hypot(x1 - x0, y1 - y0))
        track.update(pts=new, heads=heads, cum=cum, sides=(side0, side1), phase=len(head) % 4)

    def build_tunnel(self, rail, end_i):
        """Upright tunnel at one end of a railway, its mouth facing the track.

        Returns (front, interior, canvas top-left)."""
        side = rail["sides"][end_i]
        width = round(rail["gauge"] * TUNNEL_SIZE)
        key = (width, side)
        if key not in self.tunnel_cache:
            front, inside = make_tunnel_sprites(width)
            if side < 0:
                front = pygame.transform.flip(front, True, False)
                inside = pygame.transform.flip(inside, True, False)
            self.tunnel_cache[key] = (front, inside)
        front, inside = self.tunnel_cache[key]
        w, h = front.get_size()
        ax = TUNNEL_ANCHOR[0] if side > 0 else 1 - TUNNEL_ANCHOR[0]
        x, y = rail["pts"][end_i]
        return front, inside, (round(x - w * ax), round(y - h * TUNNEL_ANCHOR[1]))

    @property
    def rail_step(self):
        """Spacing of railway sample points; a sleeper goes on every fourth one."""
        return 4 * self.S

    def rail_segment(self, pos):
        """Extend the railway being drawn towards pos, a sample every rail_step pixels."""
        tr = self.track
        step = self.rail_step
        bx, by = self.to_canvas(pos)
        lx, ly = tr["pts"][-1]
        dist = math.hypot(bx - lx, by - ly)
        n = int(dist // step)
        if n == 0:
            return
        ux, uy = (bx - lx) / dist, (by - ly) / dist
        tx, ty = self.tdir
        if len(tr["pts"]) == 1:
            tx, ty = ux, uy
            tr["heads"][0] = (ux, uy)
        start = len(tr["pts"])
        for i in range(1, n + 1):
            tx, ty = tx * 0.8 + ux * 0.2, ty * 0.8 + uy * 0.2
            norm = math.hypot(tx, ty) or 1
            tx, ty = tx / norm, ty / norm
            tr["pts"].append((lx + ux * step * i, ly + uy * step * i))
            tr["heads"].append((tx, ty))
        self.tdir = (tx, ty)
        draw_track_smooth(self.canvas, tr["pts"], tr["heads"], tr["gauge"], start)
        self.dirty = True
        self.chuff_travel += dist
        if self.chuff_travel > 70 * self.S:
            self.chuff_travel = 0
            self.sounds.play("click")

    def launch_train(self, rail):
        """Start the one and only train, coming out of a tunnel on rail."""
        cars = random.sample(RAINBOW[1:], k=random.randint(2, 4))
        self.trains = [dict(cars=cars, chuff=0.0, puff=0.0, wait=0.0)]
        self.put_train_on(self.trains[0], rail)

    def put_train_on(self, train, rail):
        train.update(rail=rail, d=0.0, dir=random.choice((1, -1)),
                     width=round(rail["gauge"] * 5.5), speed=rail["gauge"] * 9)
        if self.now - self.last_whistle > 1.5:
            self.last_whistle = self.now
            self.sounds.play("whistle")

    def next_railway(self, rail):
        """Where the train comes out after going into a tunnel: a new track first, else the next one."""
        nxt, self.train_next = self.train_next, None
        if any(nxt is r for r in self.railways):
            return nxt
        i = next((i for i, r in enumerate(self.railways) if r is rail), -1)
        return self.railways[(i + 1) % len(self.railways)]

    def rail_point(self, rail, s):
        """Canvas position and travel heading at distance s along a railway."""
        cum, pts = rail["cum"], rail["pts"]
        s = max(0.0, min(cum[-1], s))
        i = max(1, min(len(cum) - 1, bisect.bisect_left(cum, s)))
        seg = cum[i] - cum[i - 1] or 1
        t = (s - cum[i - 1]) / seg
        (x0, y0), (x1, y1) = pts[i - 1], pts[i]
        return x0 + (x1 - x0) * t, y0 + (y1 - y0) * t

    def train_cars(self, train):
        """Each vehicle of a train as (sprite kind, colour, position, heading), engine first."""
        rail, L = train["rail"], train["rail"]["cum"][-1]
        gap = train["width"] * 0.92
        out = []
        for i, col in enumerate([None] + train["cars"]):
            along = train["d"] - i * gap
            if not 0 <= along <= L:
                continue
            s = along if train["dir"] > 0 else L - along
            x, y = self.rail_point(rail, s)
            ax, ay = self.rail_point(rail, s - 6 * train["dir"])
            bx, by = self.rail_point(rail, s + 6 * train["dir"])
            norm = math.hypot(bx - ax, by - ay) or 1
            out.append(("engine" if col is None else "car", col, (x, y),
                        ((bx - ax) / norm, (by - ay) / norm)))
        return out

    def sprite(self, kind, color, width, left):
        key = (kind, color, width, left)
        img = self.sprite_cache.get(key)
        if img is None:
            if kind == "engine":
                img = make_train_sprite(width)
            else:
                img = make_carriage_sprite(width, color)
            if left:
                img = pygame.transform.flip(img, True, False)
            self.sprite_cache[key] = img
        return img

    def update_trains(self, dt):
        ox, oy = self.canvas_rect.topleft
        for tr in self.trains:
            if tr["wait"] > 0:
                # Underground between tunnels.
                tr["wait"] -= dt
                if tr["wait"] <= 0:
                    self.put_train_on(tr, self.next_railway(tr["rail"]))
                continue
            if tr["d"] - len(tr["cars"]) * tr["width"] > tr["rail"]["cum"][-1] + 10:
                tr["wait"] = 1.0
                continue
            tr["d"] += tr["speed"] * dt
            tr["chuff"] += dt
            tr["puff"] += dt
            if tr["chuff"] > 0.4:
                tr["chuff"] = 0
                self.sounds.play("chuff")
            if tr["puff"] > 0.14:
                tr["puff"] = 0
                cars = self.train_cars(tr)
                if cars and cars[0][0] == "engine":
                    _, _, (x, y), (tx, ty) = cars[0]
                    w = tr["width"]
                    up = (ty, -tx) if tx >= 0 else (-ty, tx)
                    self.smoke.append([ox + x + tx * 0.24 * w + up[0] * 0.27 * w,
                                       oy + y + ty * 0.24 * w + up[1] * 0.27 * w,
                                       up[0] * 40 - tx * 25, up[1] * 40 - ty * 25,
                                       1.0, 1.0, w * 0.1])
        if self.railways and not self.trains:
            self.launch_train(random.choice(self.railways))

    def update_sparkle_runs(self, dt):
        """Every so often a burst of sparkles races along one of the rainbows."""
        if self.rainbows and self.now >= self.next_sparkle_at:
            rb = self.sparkle_target if self.sparkle_target in self.rainbows else random.choice(self.rainbows)
            self.sparkle_target = None
            self.sparkle_runs.append(dict(rb=rb, d=0.0, dir=random.choice((1, -1)),
                                          speed=random.uniform(450, 650) * self.S, spin=0.0))
            self.next_sparkle_at = self.now + random.uniform(3, 6)
            self.sounds.play("tinkle")
        ox, oy = self.canvas_rect.topleft
        for run in self.sparkle_runs:
            rb, L = run["rb"], run["rb"]["cum"][-1]
            run["d"] += run["speed"] * dt
            run["spin"] += 6 * dt
            s = run["d"] if run["dir"] > 0 else L - run["d"]
            x, y = self.rail_point(rb, s)
            ax, ay = self.rail_point(rb, s - 4)
            bx, by = self.rail_point(rb, s + 4)
            n = math.hypot(bx - ax, by - ay) or 1
            nx, ny = -(by - ay) / n, (bx - ax) / n
            band = rb["stripe"] * 3.5
            for _ in range(4):
                off = random.uniform(-band, band)
                self.twinkles.append([ox + x + nx * off, oy + y + ny * off, 0.7, 0.7,
                                      random.uniform(5, 11) * self.S * (1 + rb["stripe"] / (10 * self.S)),
                                      random.choice((WHITE, WHITE, GOLD, (255, 240, 170))),
                                      random.uniform(0, math.pi / 4)])
            run["head"] = (ox + x, oy + y)
        self.sparkle_runs = [r for r in self.sparkle_runs if r["d"] < r["rb"]["cum"][-1]]

    def draw_sparkle_heads(self):
        for run in self.sparkle_runs:
            if "head" not in run:
                continue
            r = 10 * self.S + run["rb"]["stripe"] * 2.2
            draw_sparkle(self.screen, GOLD, run["head"], r * 1.25, run["spin"])
            draw_sparkle(self.screen, WHITE, run["head"], r, run["spin"])

    def draw_trains(self):
        ox, oy = self.canvas_rect.topleft
        for tr in self.trains:
            # Draw back to front so the engine sits on top of its carriages.
            if tr["wait"] > 0:
                continue
            for kind, col, (x, y), (tx, ty) in reversed(self.train_cars(tr)):
                deg = -math.degrees(math.atan2(ty, tx))
                img = self.sprite(kind, col, tr["width"], tx < 0)
                img = pygame.transform.rotozoom(img, deg + (180 if tx < 0 else 0), 1)
                self.screen.blit(img, img.get_rect(center=(ox + x, oy + y)))
        # Tunnels go on top so trains vanish inside them.
        for rail in self.railways:
            for front, _, (x, y) in rail["tunnels"]:
                self.screen.blit(front, (ox + x, oy + y))

    # ------------------------------------------------------- musical notes
    def note_surface(self, i, size, label=True):
        key = ("note", i, size, label)
        surf = self.stamp_cache.get(key)
        if surf is None:
            surf = self.stamp_cache[key] = render_note(i, size, self.font if label else None)
        return surf

    def note_at(self, pos):
        """The note under the pointer, if any (the newest one if they overlap)."""
        x, y = self.to_canvas(pos)
        for n in reversed(self.notes):
            if math.hypot(n["pos"][0] - x, n["pos"][1] - y) < n["size"] * 0.5:
                return n
        return None

    def add_note(self, pos):
        note = dict(pos=self.to_canvas(pos), i=self.note_i, size=self.size["stamp"], added=self.now)
        self.notes.append(note)
        self.note_i = (self.note_i + 1) % len(SOLFA)
        self.dirty = True
        self.play_note(note)

    def play_note(self, note):
        note["played"] = self.now
        self.sounds.solfa(note["i"])
        x, y = self.canvas_rect.x + note["pos"][0], self.canvas_rect.y + note["pos"][1]
        col = SOLFA[note["i"]][1]
        for _ in range(5):
            a = random.uniform(0, 2 * math.pi)
            d = note["size"] * random.uniform(0.45, 0.65)
            life = random.uniform(0.35, 0.6)
            self.twinkles.append([x + d * math.cos(a), y + d * math.sin(a), life, life,
                                  random.uniform(6, 11) * self.S, col, random.uniform(0, 1)])

    def draw_notes(self, dest, offset, now=None):
        for n in self.notes:
            surf = self.note_surface(n["i"], n["size"])
            k = 1.0
            if now is not None:
                k = ease_out_back(min(1.0, (now - n["added"]) / 0.3))
                t = now - n.get("played", -10.0)
                if t < 0.4:
                    k *= 1 + 0.25 * math.sin(math.pi * t / 0.4) * (1 - t / 0.4)
            if k != 1.0:
                w, h = surf.get_size()
                surf = pygame.transform.smoothscale(surf, (max(1, round(w * k)), max(1, round(h * k))))
            dest.blit(surf, surf.get_rect(center=(offset[0] + n["pos"][0], offset[1] + n["pos"][1])))

    def push_undo(self):
        """Remember the page as it looks now, including stamps and fills still animating."""
        snap = self.canvas.copy()
        for surf, (x, y), _ in self.anims:
            snap.blit(surf, surf.get_rect(center=(round(x), round(y))))
        for surf, box, _, _, _ in self.fills:
            snap.blit(surf, box)
        self.undo_stack.append((snap, list(self.railways), list(self.rainbows),
                                list(self.notes), self.note_i))
        del self.undo_stack[:-self.undo_steps]

    def undo(self):
        self.commit_text()  # so undo takes back the whole text box
        if not self.undo_stack:
            self.sounds.play("click")
            return
        self.drawing = False
        self.anims.clear()
        self.fills.clear()
        self.clear_fx = None
        self.undo_fx = (self.canvas, self.now)
        self.canvas, self.railways, self.rainbows, self.notes, self.note_i = self.undo_stack.pop()
        self.rainbow = None
        self.sparkle_runs = [r for r in self.sparkle_runs if any(r["rb"] is b for b in self.rainbows)]
        self.track = None
        self.trains = [tr for tr in self.trains if any(tr["rail"] is r for r in self.railways)]
        self.dirty = True
        self.sounds.play("undo")

    def clear(self):
        self.commit_text()
        self.commit_anims()
        self.commit_fills()
        self.push_undo()
        self.autosave()
        self.clear_fx = (self.canvas.copy(), self.now)
        self.canvas.fill(WHITE)
        self.railways = []
        self.trains = []
        self.rainbows = []
        self.sparkle_runs = []
        self.notes = []
        self.note_i = 0
        self.dirty = False
        self.sounds.play("whoosh")

    def autosave(self):
        if not self.dirty:
            return
        try:
            SAVE_DIR.mkdir(parents=True, exist_ok=True)
            path = SAVE_DIR / time.strftime("euan-%Y-%m-%d-%H%M%S.png")
            picture = self.canvas
            if self.notes:
                picture = self.canvas.copy()
                self.draw_notes(picture, (0, 0))
            pygame.image.save(picture, str(path))
        except (OSError, pygame.error) as exc:
            print(f"Euan Paint: could not save picture ({exc})", file=sys.stderr)

    # ------------------------------------------------------------ update
    def update(self, dt):
        still = []
        for anim in self.anims:
            if self.now - anim[2] >= 0.3:
                surf, (x, y), _ = anim
                self.canvas.blit(surf, surf.get_rect(center=(round(x), round(y))))
            else:
                still.append(anim)
        self.anims = still
        if self.fills and self.now - self.fills[0][3] >= self.fills[0][4]:
            self.commit_fills()

        for p in self.confetti:
            p[3] += 900 * self.S * dt
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[4] -= dt
        self.confetti = [p for p in self.confetti if p[4] > 0]
        for p in self.smoke:
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[2] *= 0.97
            p[3] = p[3] * 0.97 - 25 * dt
            p[4] -= dt
        self.smoke = [p for p in self.smoke if p[4] > 0]
        for p in self.twinkles:
            p[2] -= dt
            p[6] += 3 * dt
        self.twinkles = [p for p in self.twinkles if p[2] > 0]

        if self.clear_fx and self.now - self.clear_fx[1] > 0.6:
            self.clear_fx = None
        if self.undo_fx and self.now - self.undo_fx[1] > 0.3:
            self.undo_fx = None

        if self.speech is not None and self.now >= self.speech[0]:
            _, args = self.speech
            self.speech = None
            if self.voice:
                try:
                    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError:
                    self.voice = False

        if self.tool != "text":
            # Picking another tool finishes the text box, as in Windows Paint.
            self.commit_text()
            self.text_drag = None
        self.update_trains(dt)
        self.update_lift(dt)
        # Holding a volume key keeps changing the volume, like on the desktop.
        held = self.pressed & {KEY_VOLUME_UP, KEY_VOLUME_DOWN}
        if held and self.now >= self.volume_repeat_at:
            self.volume_key(next(iter(held)))
            self.volume_repeat_at = self.now + 0.1
        # Wiggling the mouse back and forth (looking for it) makes the pointer pop
        # up big. Painting strokes and single long moves don't count.
        self.shake = [m for m in self.shake if self.now - m[0] < 0.6]
        if not self.drawing and self.is_wiggle():
            self.cursor_boost = min(1.0, self.cursor_boost + dt * 6)
        else:
            self.cursor_boost = max(0.0, self.cursor_boost - dt * 1.2)
        self.update_sparkle_runs(dt)

        # Exit only on Ctrl + Shift + Q held together, with no other keys, for 3 s.
        keys = pygame.key.get_pressed()
        self.pressed = {k for k in self.pressed if keys[k]}
        combo = (len(self.pressed) == 3 and self.pressed & CTRL_KEYS
                 and self.pressed & SHIFT_KEYS and pygame.K_q in self.pressed)
        if combo:
            self.exit_hold += dt
            if self.exit_hold >= EXIT_HOLD_SECONDS:
                self.running = False
        else:
            self.exit_hold = 0.0

    # -------------------------------------------------------------- draw
    def draw(self):
        scr = self.screen
        cr = self.canvas_rect
        scr.blit(self.canvas, cr)
        scr.set_clip(cr)

        if self.clear_fx:
            old, start = self.clear_fx
            t = min(1.0, (self.now - start) / 0.6)
            old.set_alpha(round(255 * (1 - t)))
            scr.blit(old, (cr.x, cr.y + round(t * t * cr.h)))

        if self.undo_fx:
            # The undone change fades away rather than vanishing.
            old, start = self.undo_fx
            old.set_alpha(round(255 * (1 - min(1.0, (self.now - start) / 0.3))))
            scr.blit(old, cr)
            old.set_alpha(None)

        for surf, box, (x, y), start, dur in self.fills:
            # Reveal the fill through a circle growing from where it was tapped.
            reach = max(math.hypot(cx - x, cy - y) for cx, cy in
                        (box.topleft, box.topright, box.bottomleft, box.bottomright))
            r = reach * min(1.0, (self.now - start) / dur) ** 0.7
            # Copy the circle across in thin strips; much cheaper than masking
            # the whole fill each frame on a big screen.
            band = max(2, round(3 * self.S))
            top, bottom = max(box.top, int(y - r)), min(box.bottom, int(y + r) + 1)
            for yy in range(top, bottom, band):
                dy = yy + band / 2 - y
                if abs(dy) >= r:
                    continue
                half = math.sqrt(r * r - dy * dy)
                x0, x1 = max(box.left, int(x - half)), min(box.right, int(x + half) + 1)
                if x1 > x0:
                    scr.blit(surf, (cr.x + x0, cr.y + yy),
                             pygame.Rect(x0 - box.x, yy - box.y, x1 - x0, min(band, bottom - yy)))

        for surf, (x, y), start in self.anims:
            k = ease_out_back(min(1.0, (self.now - start) / 0.3))
            w, h = surf.get_size()
            sw, sh = max(1, round(w * k)), max(1, round(h * k))
            img = pygame.transform.smoothscale(surf, (sw, sh))
            scr.blit(img, img.get_rect(center=(cr.x + x, cr.y + y)))

        self.draw_notes(scr, cr.topleft, self.now)
        self.draw_trains()
        self.draw_text_ui()

        for x, y, _, _, life, max_life, r in self.smoke:
            frac = life / max_life
            d = max(4, round((r + (1 - frac) * 22 * self.S) * 2 / 4) * 4)
            puff = self.puff_cache.get(d)
            if puff is None:
                puff = self.puff_cache[d] = pygame.transform.smoothscale(self.puff, (d, d))
            puff.set_alpha(round(220 * frac))
            scr.blit(puff, (x - d / 2, y - d / 2))

        for x, y, _, _, life, max_life, col, r in self.confetti:
            pygame.draw.aacircle(scr, col, (x, y), max(1, r * life / max_life))

        for x, y, life, max_life, r, col, ang in self.twinkles:
            k = math.sin(math.pi * life / max_life)
            draw_sparkle(scr, col, (x, y), r * k, ang)
        self.draw_sparkle_heads()

        self.draw_splash()
        scr.set_clip(None)

        self.draw_frame()
        self.build_until = time.perf_counter() + 0.005
        self.draw_toolbar()
        self.draw_stampbar()
        self.draw_palette()
        self.draw_cursor()
        self.draw_locator()
        if self.exit_hold > 0:
            self.draw_exit_progress()
        elif self.now < self.help_until:
            self.draw_exit_help()
        if self.volume_osd and self.now < self.volume_osd[2]:
            self.draw_volume_osd()

    def _make_puff(self):
        s = pygame.Surface((64, 64), pygame.SRCALPHA)
        for r in range(32, 0, -1):
            a = int(210 * (1 - r / 32) ** 0.6)
            pygame.draw.circle(s, (196, 198, 210, a), (32, 32), r)
        return s

    def _make_splash(self):
        """Fat bubble letters for the title, and the grown-ups' hint.

        Each letter is (its white border and shadow, the letter itself, its width).
        """
        size = max(80, self.H // 4)
        font = pygame.font.Font(None, size * 2)  # drawn at 2x, then scaled down smooth
        ow = round(font.get_height() * 0.05)
        letters = []
        for i, ch in enumerate("Euan Paint"):
            col = RAINBOW[i % len(RAINBOW)]
            w, h = font.size(ch)
            box = (w + 6 * ow, h + 6 * ow)

            def fatten(dest, color, r, dy=0):
                stencil = font.render(ch, True, color)
                for a in range(48):
                    a *= math.pi / 24
                    dest.blit(stencil, (round(3 * ow + r * math.cos(a)), round(3 * ow + dy + r * math.sin(a))))
                dest.blit(stencil, (3 * ow, 3 * ow + dy))

            back = pygame.Surface(box, pygame.SRCALPHA)
            fatten(back, BIRCH_DARK, 1.7 * ow, ow)
            fatten(back, BIRCH, 1.7 * ow)
            front = pygame.Surface(box, pygame.SRCALPHA)
            fatten(front, darker(col, 0.62), 0.4 * ow, 0.35 * ow)
            fatten(front, col, 0.4 * ow)
            half = (box[0] // 2, box[1] // 2)
            letters.append((smooth_down(back, half), smooth_down(front, half), round((w + 1.3 * ow) / 2)))
        hint = self.font.render("Grown-ups: hold Ctrl + Shift + Q for 3 seconds to exit",
                                True, (120, 120, 130))
        return letters, hint

    def draw_splash(self):
        """The title drops in letter by letter, sits for a moment, then hops away."""
        t = self.now
        if t > 6:
            return
        letters, hint = self.splash
        cr, S = self.canvas_rect, self.S
        x = cr.centerx - sum(w for *_, w in letters) / 2
        places = []
        for i, (back, front, w) in enumerate(letters):
            inn = min(1.0, max(0.0, (t - 0.1 - i * 0.06) / 0.45))
            out = max(0.0, (t - 2.8 - i * 0.05) / 0.45)
            y = cr.centery - cr.h * 0.08 + math.sin(i * 0.9) * 10 * S
            y -= (1 - ease_out_back(inn)) * cr.h * 0.7
            y += (out * out * 1.6 - out * 0.5) * cr.h * 0.7
            if inn > 0 and y - back.get_height() < cr.bottom:
                places.append((back, front, back.get_rect(center=(x + w / 2, y))))
            x += w
        for layer in (0, 1):  # all the borders first, so none covers a neighbour
            for place in places:
                self.screen.blit(place[layer], place[2])
        hint.set_alpha(round(255 * max(0.0, min(1.0, 6 - t))))
        self.screen.blit(hint, hint.get_rect(midbottom=(cr.centerx, cr.bottom - 24 * S)))

    def _make_frame(self):
        """The paintbox: wooden strips with painted trays let into them, and their
        shadow on the paper. Returns [(surface, position)], drawn over the page."""
        S, W, H, cr = self.S, self.W, self.H, self.canvas_rect
        avail = H - self.BAR_H
        right = W - cr.right
        pieces = [(make_wood(cr.x, avail, 3), (0, 0)), (make_wood(right, avail, 8), (cr.right, 0)),
                  (make_wood(W, self.BAR_H, 5), (0, avail))]
        lip = max(2, round(3 * S))
        for (s, _), edge in zip(pieces, ("left", "right", "top")):
            # A light line along the edge next to the paper.
            r = pygame.Rect(0, 0, s.get_width() if edge == "top" else lip,
                            lip if edge == "top" else s.get_height())
            if edge == "left":
                r.right = s.get_width()
            pygame.draw.rect(s, lighter(BIRCH, 0.55), r)
        m = round(7 * S)
        trays = [(pieces[0][0], pygame.Rect(m, m, self.TOOL_W - 2 * m, avail - m), TRAY),
                 (pieces[1][0], pygame.Rect(right - self.TOOL_W + m, m, self.TOOL_W - 2 * m, avail - m), TRAY),
                 (pieces[2][0], pygame.Rect(m, m + lip, W - 2 * m, self.BAR_H - 2 * m - lip), TRAY)]
        if self.christmas:
            trays.append((pieces[1][0], pygame.Rect(m, m, self.TOOL_W - 2 * m, avail - m), CHRISTMAS_TRAY))
        for s, r, col in trays:
            self._carve_tray(s, r, col)
        pieces = [(s.convert(self.screen), pos) for s, pos in pieces]

        # Soft shadow on the paper, and wood filling its two bottom corners.
        d = round(14 * S)
        for x, w, flip in ((cr.x, d, False), (cr.right - d, d, True)):
            s = pygame.Surface((w, cr.h), pygame.SRCALPHA)
            for i in range(d):
                a = round(70 * (1 - i / d) ** 2)
                pygame.draw.line(s, (90, 60, 30, a), (w - 1 - i if flip else i, 0), (w - 1 - i if flip else i, cr.h))
            pieces.append((s, (x, 0)))
        s = pygame.Surface((cr.w, d), pygame.SRCALPHA)
        for i in range(d):
            pygame.draw.line(s, (90, 60, 30, round(50 * (1 - i / d) ** 2)), (0, d - 1 - i), (cr.w, d - 1 - i))
        pieces.append((s, (cr.x, cr.bottom - d)))
        c = round(30 * S)
        big = pygame.Surface((c * 3, c * 3), pygame.SRCALPHA)
        big.fill(BIRCH)
        pygame.draw.circle(big, lighter(BIRCH, 0.55), (c * 3, 0), c * 3)
        pygame.draw.circle(big, (0, 0, 0, 0), (c * 3, 0), c * 3 - lip * 3)
        corner = smooth_down(big, (c, c))
        pieces.append((corner, (cr.x, cr.bottom - c)))
        pieces.append((pygame.transform.flip(corner, True, False), (cr.right - c, cr.bottom - c)))
        return pieces

    def _carve_tray(self, s, rect, color):
        """Paint a sunken, round-cornered tray into a plank."""
        S = self.S
        k = 2
        w, h = rect.w * k, rect.h * k
        radius = round(26 * S * k)
        big = pygame.Surface((w, h), pygame.SRCALPHA)
        full = big.get_rect()
        pygame.draw.rect(big, BIRCH_DARK, full, border_radius=radius)
        pygame.draw.rect(big, lighter(BIRCH, 0.6), full.move(0, round(3 * S * k)).clip(full), border_radius=radius)
        inner = full.inflate(-round(5 * S * k), -round(5 * S * k))
        steps = max(4, round(8 * S))
        for i in range(steps):  # shaded at the top and sides, as if lit from above
            f = 0.72 + 0.28 * ((i + 1) / steps) ** 0.6
            r = inner.inflate(-i * k, 0)
            r.y, r.h = inner.y + i * k, inner.h - i * k
            pygame.draw.rect(big, darker(color, f), r, border_radius=max(1, radius - round(3 * S * k)))
        s.blit(smooth_down(big, rect.size), rect)

    def draw_frame(self):
        for surf, pos in self.frame:
            self.screen.blit(surf, pos)

    def pick_color(self):
        """The current colour, or something that shows up when that is white."""
        return (150, 146, 160) if self.color == WHITE else self.color

    def block(self, size, shape, base, picked):
        """An empty button with its shadow: square blocks for tools, round for actions."""
        ring = self.pick_color() if picked else None
        key = ("block", size, shape, base, ring)
        img = self.ui_cache.get(key)
        if img is None:
            k = 2
            pad, b = round(size * 0.32) * k, size * k
            big = pygame.Surface((b + 2 * pad, b + 2 * pad), pygame.SRCALPHA)
            face = pygame.Rect(pad, pad, b, b)
            depth = round(b * 0.07)
            radius = b // 2 if shape == "round" else round(b * 0.24)
            shadow = pygame.Surface(big.get_size(), pygame.SRCALPHA)
            shadow.fill((20, 50, 70, 0))
            pygame.draw.rect(shadow, (20, 50, 70, 130 if picked else 95),
                             face.move(0, round(depth * (2.4 if picked else 2))), border_radius=radius)
            big.blit(soften(shadow, max(2, b * 0.06)), (0, 0))
            side = BLOCK_SIDE if base == BLOCK and not ring else darker(ring or base, 0.72)
            pygame.draw.rect(big, side, face.move(0, depth), border_radius=radius)
            pygame.draw.rect(big, ring or lighter(base, 0.45), face, border_radius=radius)
            if ring:
                m = round(b * 0.075)
                pygame.draw.rect(big, BLOCK, face.inflate(-2 * m, -2 * m), border_radius=radius - m)
            else:
                m = max(1, round(b * 0.025))
                pygame.draw.rect(big, base, pygame.Rect(face.x + m, face.y + m, b - 2 * m, b - m),
                                 border_radius=max(1, radius - m))
            side = big.get_width() // k
            img = self.ui_cache[key] = smooth_down(big, (side, side))
        return img

    def draw_button(self, key, rect, picked, icon, base=BLOCK, shape="square"):
        """Draw a block with an icon. icon is (cache key, function(size) -> surface).

        Each one is built a bit oversized and kept, then scaled to however raised it is.
        """
        scale = 1.2
        size = rect.w * BLOCK_SCALE
        b = round(size * scale)
        name = ("button", icon[0], b, picked, self.pick_color() if picked else None)
        master = self.ui_cache.get(name)
        if master is None and time.perf_counter() > self.build_until and key in self.last_button:
            # Changing colour repaints most icons. Doing a few per frame keeps the
            # pointer moving smoothly; the rest wear the old colour for a moment.
            name = self.last_button[key]
            master = self.ui_cache.get(name)
        if master is None:
            if len(self.ui_cache) > 500:
                # Drop old pictures, but keep the ones on screen right now.
                keep = set(self.last_button.values())
                self.ui_cache = {n: img for n, img in self.ui_cache.items() if n in keep}
            master = self.block(b, shape, base, picked).copy()
            art = icon[1](b)
            master.blit(art, art.get_rect(center=master.get_rect().center))
            self.ui_cache[name] = master = master.premul_alpha()
        self.last_button[key] = name
        k = 1 + (PICKED_SCALE - 1) * self.lift.get(key, 0.0)
        t = self.now - self.bounces.get(key, -10.0)
        if t < BOUNCE_SECONDS:
            # Pushed in, then a springy "boing" back out.
            k *= 1 + 0.2 * math.sin(2.4 * math.pi * t / BOUNCE_SECONDS - 0.6) * (1 - t / BOUNCE_SECONDS)
        side = round(master.get_width() / scale * k)
        small = self.ui_cache.get((name, side))
        if small is None:
            small = self.ui_cache[name, side] = pygame.transform.smoothscale(master, (side, side))
        self.screen.blit(small, small.get_rect(center=rect.center), special_flags=pygame.BLEND_PREMULTIPLIED)

    def update_lift(self, dt):
        """Raise the picked tool or stamp, and nudge up whatever the pointer is over."""
        over = None if self.drawing else self.mouse
        for key, rect in self.tool_buttons + self.stamp_buttons:
            picked = key == self.tool or (self.tool == "stamp" and key == self.stamp_i)
            goal = 1.0 if picked else 0.5 if over and rect.collidepoint(over) else 0.0
            now = self.lift.get(key, 0.0)
            step = dt * 8
            self.lift[key] = min(goal, now + step) if goal > now else max(goal, now - step)

    def tool_icon(self, name, s):
        """A toolbar icon, drawn at 3x and scaled down so its edges are smooth."""
        big = pygame.Surface((s * 3, s * 3), pygame.SRCALPHA)
        self.draw_tool_icon(big, name, s * 1.5, s * 1.5, s * 3)
        return smooth_down(big, (s, s))

    def draw_toolbar(self):
        # The picked one goes last, so it sits on top of its neighbours.
        for name, r in sorted(self.tool_buttons, key=lambda b: b[0] == self.tool):
            icon = ((name, self.color if name in COLORED_TOOLS else None, self.size_i if name == "size" else 0),
                    lambda s, name=name: self.tool_icon(name, s))
            self.draw_button(name, r, name == self.tool, icon, ACTIONS.get(name, BLOCK),
                             "round" if name in ACTIONS else "square")

    def draw_tool_icon(self, scr, name, cx, cy, s):
        """Draw one toolbar icon centred on (cx, cy) in a box s wide."""
        u = s / 100

        def P(x, y):
            return (cx + x * u, cy + y * u)

        def shape(col, pts, edge=None, r=3.0):
            """Rounded shape with an outline, in hundredths of the icon."""
            pts = [P(*p) for p in pts]
            fat_polygon(scr, edge or darker(col), pts, (r + 2.4) * u)
            fat_polygon(scr, col, pts, r * u)

        if name == "brush":
            draw_paintbrush(scr, P(-31, 31), 88 * u, self.color, -math.pi / 4)
        elif name == "rainbow":
            band = 4.2 * u
            c = P(0, 14)
            for i, col in enumerate(RAINBOW):
                pygame.draw.circle(scr, col, c, 41 * u - i * band, draw_top_left=True, draw_top_right=True)
            pygame.draw.circle(scr, (0, 0, 0, 0), c, 41 * u - 7 * band, draw_top_left=True, draw_top_right=True)
            star = self.stamp_surface("star", GOLD, round(46 * u))
            scr.blit(star, star.get_rect(center=P(0, 16)))
        elif name == "railway":
            n = 13
            pts = [P(-37 + i * 74 / (n - 1), 21 - 6 * math.sin(i / (n - 1) * math.pi)) for i in range(n)]
            heads = []
            for i in range(n):
                a, b = pts[max(0, i - 1)], pts[min(n - 1, i + 1)]
                d = math.hypot(b[0] - a[0], b[1] - a[1])
                heads.append(((b[0] - a[0]) / d, (b[1] - a[1]) / d))
            draw_track(scr, pts, heads, 14 * u)
            icon = self.sprite("engine", None, round(62 * u), False)
            scr.blit(icon, icon.get_rect(midbottom=P(0, 17)))
        elif name == "glitter":
            for dx, dy, r, col in ((-9, 4, 31, self.color), (24, -22, 16, GOLD), (24, 25, 12, GOLD)):
                pts = []
                for i in range(8):
                    a, rr = i * math.pi / 4, r if i % 2 == 0 else r * 0.36
                    pts.append((dx + rr * math.cos(a), dy + rr * math.sin(a)))
                shape(col, pts, r=1.2)
        elif name == "text":
            font = pygame.font.Font(None, round(80 * u))
            letter = render_letter(font, "A", self.color)
            scr.blit(letter, letter.get_rect(center=P(-8, 3)))
            fat_line(scr, INK, P(29, -20), P(29, 20), 2.6 * u)
        elif name == "bucket":
            steel, edge = (188, 200, 216), (78, 88, 108)
            ring = pygame.Rect(0, 0, 58 * u, 62 * u)
            ring.center = P(0, -12)
            pygame.draw.arc(scr, edge, ring, 0, math.pi, round(4.5 * u))
            shape(steel, [(-27, -10), (27, -10), (20, 30), (-20, 30)], edge, 2.0)
            fat_line(scr, lighter(steel, 0.7), P(-17, 4), P(-14, 25), 2.4 * u)
            # Paint brimming over and running down the front.
            runs = ((-9, 8), (4, 21), (17, 3))
            col, dark = self.color, darker(self.color)
            rim = pygame.Rect(0, 0, 62 * u, 18 * u)
            rim.center = P(0, -11)
            for c, grow in ((dark, 2.4), (col, 0)):
                pygame.draw.ellipse(scr, c, rim.inflate(2 * grow * u, 2 * grow * u))
                for x, y in runs:
                    fat_line(scr, c, P(x, -8), P(x, y), (5.2 + grow) * u)
            pygame.draw.ellipse(scr, col, rim)
            fat_line(scr, lighter(col, 0.6), P(-17, -13), P(-4, -15), 1.8 * u)
        elif name == "eraser":
            def box(a, b):
                ca, sa = math.cos(-0.65), math.sin(-0.65)
                return [(x * ca - y * sa, x * sa + y * ca) for x, y in ((a, -14), (b, -14), (b, 14), (a, 14))]
            shape((255, 142, 170), box(-32, 8), (168, 62, 96), 4.0)
            shape((86, 142, 246), box(-2, 32), (40, 74, 164), 4.0)
            a, b, *_ = box(4, 27)
            fat_line(scr, (190, 214, 255), P(a[0] + 3, a[1] + 4), P(b[0] + 3, b[1] + 4), 1.9 * u)
        elif name == "music":
            for i, x, y, k in ((0, -15, 7, 64), (5, 18, -9, 50)):
                note = self.note_surface(i, round(k * u), label=False)
                scr.blit(note, note.get_rect(center=P(x, y)))
        elif name == "size":
            for i, (x, r) in enumerate(((-28, 6), (-9, 10), (20, 16))):
                col = self.color if i == self.size_i else (212, 212, 220)
                pygame.draw.circle(scr, darker(col, 0.55 if i == self.size_i else 0.82), P(x, 0), (r + 2.4) * u)
                pygame.draw.circle(scr, col, P(x, 0), r * u)
        elif name == "undo":
            # An arrow curling back to the left.
            arc = [P(24 * math.cos(a), 4 - 24 * math.sin(a))
                   for a in (math.radians(-75 + i * 5) for i in range(46))]
            for a, b in zip(arc, arc[1:]):
                fat_line(scr, WHITE, a, b, 5 * u)
            fat_polygon(scr, WHITE, [P(-37, -8), P(-7, -14), P(-24, 12)], 3 * u)
        elif name == "clear":
            fat_polygon(scr, WHITE, [P(-18, -10), P(18, -10), P(14, 27), P(-14, 27)], 4 * u)
            for x in (-8, 0, 8):
                fat_line(scr, ACTIONS["clear"], P(x, 0), P(x * 0.85, 20), 2 * u)
            fat_line(scr, WHITE, P(-23, -23), P(23, -23), 4 * u)
            fat_line(scr, WHITE, P(-6, -31), P(6, -31), 3.4 * u)

    def draw_stampbar(self):
        if self.christmas:
            self.draw_christmas_snow()
        for i, r in sorted(self.stamp_buttons, key=lambda b: b[0] == self.stamp_i):
            shape = self.stamps[i]
            icon = ((shape, self.color), lambda s, shape=shape: self.stamp_surface(shape, self.color, round(s * 0.8)))
            self.draw_button(i, r, self.tool == "stamp" and i == self.stamp_i, icon)

    def draw_christmas_snow(self):
        """Snow falling gently in the green tray behind the Christmas stamps."""
        S = self.S
        m = round(12 * S)
        strip = pygame.Rect(self.W - 2 * self.TOOL_W + m, m, self.TOOL_W - 2 * m, self.H - self.BAR_H - m)
        self.screen.set_clip(strip)
        rnd = random.Random(25)
        for _ in range(40):
            x = strip.x + rnd.uniform(0, strip.w)
            speed = rnd.uniform(12, 30) * S
            y = strip.y + (rnd.uniform(0, strip.h) + self.now * speed) % strip.h
            x += math.sin(self.now * 0.8 + y * 0.02) * 4 * S
            pygame.draw.circle(self.screen, (235, 245, 255), (x, y), rnd.uniform(1.5, 3.5) * S)
        self.screen.set_clip(None)

    def paint_pot(self, i, w, h, picked):
        """A white china pan of wet paint, like the ones in a watercolour tin."""
        key = ("pot", i, w, h, picked)
        img = self.ui_cache.get(key)
        if img is None:
            col = PALETTE[i][1]
            pale = luma(col) > 235
            k = 2
            pad = round(h * 0.3) * k
            W, H = w * k, h * k
            big = pygame.Surface((W + 2 * pad, H + 2 * pad), pygame.SRCALPHA)
            pan = pygame.Rect(pad, pad, W, H)
            shadow = pygame.Surface(big.get_size(), pygame.SRCALPHA)
            shadow.fill((20, 50, 70, 0))
            pygame.draw.rect(shadow, (20, 50, 70, 120), pan.move(0, round(H * 0.12)), border_radius=H // 2)
            big.blit(soften(shadow, max(2, H * 0.08)), (0, 0))
            if picked:
                m = round(H * 0.075)
                ring = self.pick_color()
                pygame.draw.rect(big, darker(ring, 0.72), pan.inflate(2 * m, 2 * m).move(0, round(H * 0.05)),
                                 border_radius=H // 2 + m)
                pygame.draw.rect(big, ring, pan.inflate(2 * m, 2 * m), border_radius=H // 2 + m)
            else:
                pygame.draw.rect(big, (200, 194, 188), pan.move(0, round(H * 0.05)), border_radius=H // 2)
            pygame.draw.rect(big, (255, 253, 248), pan, border_radius=H // 2)
            m = round(H * 0.1)
            well = pan.inflate(-2 * m, -2 * m)
            pygame.draw.rect(big, (200, 196, 192) if pale else darker(col, 0.62), well, border_radius=well.h // 2)
            # The paint sits a little below the rim, lit from the top left.
            d = round(H * 0.06)
            paint = pygame.Rect(well.x + d // 2, well.y + d, well.w - d, well.h - d)
            pygame.draw.rect(big, col, paint, border_radius=paint.h // 2)
            shine = (226, 224, 230) if pale else lighter(col, 0.7)
            R = paint.h * 0.33
            cx, cy = paint.x + paint.h / 2, paint.centery
            arc = [(cx + R * math.cos(a), cy + R * math.sin(a)) for a in
                   (math.radians(190 + j * 8) for j in range(11))]
            if paint.w > paint.h * 1.3:
                arc.append((cx + paint.w * 0.12, cy - R))
            for a, b in zip(arc, arc[1:]):
                fat_line(big, shine, a, b, H * 0.027)
            dot = arc[-1][0] + H * 0.13
            pygame.draw.circle(big, shine, (dot, cy - R * (1 if paint.w > paint.h * 1.3 else 0.85)), H * 0.027)
            img = self.ui_cache[key] = smooth_down(big, (big.get_width() // k, big.get_height() // k))
        return img

    def draw_palette(self):
        h = self.swatch_r * 2.1
        w = max(h, min(self.swatch_spacing * 0.76, h * 2))
        age = max(0.0, self.now - self.color_changed_at)
        order = sorted(range(len(PALETTE)), key=lambda i: i == self.color_i)
        for i in order:
            k = 1.0
            if i == self.color_i:
                # The chosen pan jumps up bigger, ringed in its own colour.
                k = 1 + 0.18 * ease_out_back(min(1.0, age / 0.25))
            pot = self.paint_pot(i, round(w * k), round(h * k), i == self.color_i)
            self.screen.blit(pot, pot.get_rect(center=self.swatches[i]))

    def draw_cursor(self):
        scr = self.screen
        x, y = self.mouse
        S = self.S
        if not self.canvas_rect.collidepoint(self.mouse):
            # Kept fully on screen, even right at the edges.
            r = 20 * S
            x, y = self.locator_pos(r)
            pygame.draw.aacircle(scr, INK, (x, y), r + 7 * S)
            pygame.draw.aacircle(scr, WHITE, (x, y), r + 5 * S)
            pygame.draw.aacircle(scr, self.color, (x, y), r)
            pygame.draw.aacircle(scr, lighter(self.color, 0.7), (x - r * 0.35, y - r * 0.35), r * 0.22)
            return
        if self.tool == "brush":
            r = self.size["brush"]
            pygame.draw.aacircle(scr, self.color, (x, y), r)
            pygame.draw.aacircle(scr, INK, (x, y), r + 2 * S, round(2 * S))
            pygame.draw.aacircle(scr, WHITE, (x, y), r + 3 * S, max(1, round(S)))
            brush = self.brush_cursor()
            scr.blit(brush, brush.get_rect(bottomleft=(x - 8 * S, y + 8 * S)))
        elif self.tool == "railway":
            tx, ty = self.tdir
            step = self.rail_step
            pts = [(x + tx * (i - 6) * step, y + ty * (i - 6) * step) for i in range(13)]
            draw_track_smooth(scr, pts, [self.tdir] * 13, self.size["gauge"])
            pygame.draw.aacircle(scr, INK, (x, y), 5 * S)
            pygame.draw.aacircle(scr, WHITE, (x, y), 3 * S)
        elif self.tool == "glitter":
            r = self.size["brush"] + 10 * S
            draw_sparkle(scr, INK, (x, y), r + 4 * S, self.now * 2)
            draw_sparkle(scr, self.color if self.color != WHITE else GOLD, (x, y), r, self.now * 2)
        elif self.tool == "bucket":
            # A paint drop hanging under the pointer tip.
            def P(dx, dy):
                return (x + dx * S, y + dy * S)
            pygame.draw.aacircle(scr, INK, P(0, 36), 21 * S)
            outline = [P(0, -6), P(-21, 30), P(21, 30)]
            pygame.draw.polygon(scr, INK, outline)
            pygame.draw.aalines(scr, INK, True, outline)
            pygame.draw.aacircle(scr, self.color, P(0, 36), 17 * S)
            drop = [P(0, 0), P(-17, 31), P(17, 31)]
            pygame.draw.polygon(scr, self.color, drop)
            pygame.draw.aalines(scr, self.color, True, drop)
            pygame.draw.aacircle(scr, WHITE, P(-6, 32), 4 * S)
        elif self.tool == "eraser":
            r = self.size["eraser"]
            pygame.draw.aacircle(scr, WHITE, (x, y), r)
            pygame.draw.aacircle(scr, (150, 60, 90), (x, y), r, round(3 * S))
        elif self.tool == "stamp":
            ghost = self.stamp_surface(self.stamps[self.stamp_i], self.color, self.size["stamp"])
            ghost.set_alpha(150)
            scr.blit(ghost, ghost.get_rect(center=(x, y)))
            ghost.set_alpha(255)
        elif self.tool == "text":
            # An I-beam, like a text pointer.
            h, w = 34 * S, 12 * S
            for col, lw in ((WHITE, round(7 * S)), (INK, round(3 * S))):
                pygame.draw.line(scr, col, (x, y - h / 2), (x, y + h / 2), lw)
                for dy in (-h / 2, h / 2):
                    pygame.draw.line(scr, col, (x - w / 2, y + dy), (x + w / 2, y + dy), lw)
        elif self.tool == "music":
            note = self.note_at(self.mouse)
            if note is None:
                ghost = self.note_surface(self.note_i, self.size["stamp"])
                ghost.set_alpha(130)
                scr.blit(ghost, ghost.get_rect(center=(x, y)))
                ghost.set_alpha(255)
            else:
                # Over a note: a ring says "tap me to play".
                c = (self.canvas_rect.x + note["pos"][0], self.canvas_rect.y + note["pos"][1])
                pygame.draw.aacircle(scr, SOLFA[note["i"]][1], c, note["size"] * 0.55,
                                     round(4 * S))
        elif self.tool == "rainbow":
            star = self.stamp_surface("star", GOLD, round(60 * S + self.size["stripe"] * 4))
            star = pygame.transform.rotozoom(star, math.sin(self.now * 3) * 12, 1)
            scr.blit(star, star.get_rect(center=(x, y)))

    def brush_cursor(self):
        """A paintbrush dipped in the current colour, its tip 8 design pixels in from the bottom left."""
        key = ("brush cursor", self.color)
        img = self.ui_cache.get(key)
        if img is None:
            side, m = round(110 * self.S), 8 * self.S
            big = pygame.Surface((side * 3, side * 3), pygame.SRCALPHA)
            draw_paintbrush(big, (m * 3, (side - m) * 3), 130 * self.S * 3, self.color, -math.pi / 4)
            img = self.ui_cache[key] = smooth_down(big, (side, side))
        return img

    def is_wiggle(self):
        dist = sum(math.hypot(dx, dy) for _, dx, dy in self.shake)
        turns = 0
        for axis in (1, 2):
            signs = [1 if m[axis] > 0 else -1 for m in self.shake if abs(m[axis]) > 4 * self.S]
            turns += sum(1 for a, b in zip(signs, signs[1:]) if a != b)
        return turns >= 4 and dist > 600 * self.S

    def locator_pos(self, r):
        x, y = self.mouse
        m = 6 * self.S
        return min(max(x, r + m), self.W - r - m), min(max(y, r + m), self.H - r - m)

    def draw_locator(self):
        """Rainbow ripples around the pointer near the screen edges or when the mouse is wiggled."""
        scr = self.screen
        x, y = self.mouse
        S = self.S
        edge = min(x, y, self.W - 1 - x, self.H - 1 - y)
        strength = max(self.cursor_boost, 1 - edge / (70 * S))
        if strength <= 0:
            return
        for k in range(3):
            ph = (self.now * 1.1 + k / 3) % 1
            r = (24 + ph * 110 * (0.6 + 0.4 * strength)) * S
            col = RAINBOW[(int(self.now * 4) + k * 2) % len(RAINBOW)]
            pygame.draw.aacircle(scr, col, (x, y), r, max(2, round(9 * S * (1 - ph))))
        if self.cursor_boost > 0:
            r = (18 + 42 * self.cursor_boost) * S
            pos = self.locator_pos(r)
            pygame.draw.aacircle(scr, INK, pos, r + 5 * S)
            pygame.draw.aacircle(scr, WHITE, pos, r + 2 * S)
            pygame.draw.aacircle(scr, self.color, pos, r)

    def draw_card(self, s, radius):
        """Fill s with a message card: the same painted block as the buttons."""
        r = s.get_rect()
        edge, depth = max(2, round(3 * self.S)), round(8 * self.S)
        pygame.draw.rect(s, BIRCH_DARK, r, border_radius=radius)
        pygame.draw.rect(s, BIRCH, (r.x, r.y, r.w, r.h - depth + edge), border_radius=radius)
        pygame.draw.rect(s, CARD, (r.x + edge, r.y + edge, r.w - 2 * edge, r.h - depth - edge),
                         border_radius=max(1, radius - edge))

    def draw_volume_osd(self):
        """A little speaker and volume bar at the top of the screen."""
        scr, S = self.screen, self.S
        level, muted, until = self.volume_osd
        panel = pygame.Rect(0, 0, round(420 * S), round(90 * S))
        panel.midtop = (self.W // 2, round(30 * S))
        shade = pygame.Surface(panel.size, pygame.SRCALPHA)
        shade.set_alpha(round(255 * min(1.0, (until - self.now) / 0.3)))
        self.draw_card(shade, round(24 * S))
        # Speaker.
        cx, cy = 48 * S, panel.h / 2
        body = [(cx - 22 * S, cy - 10 * S), (cx - 10 * S, cy - 10 * S), (cx + 6 * S, cy - 24 * S),
                (cx + 6 * S, cy + 24 * S), (cx - 10 * S, cy + 10 * S), (cx - 22 * S, cy + 10 * S)]
        pygame.draw.polygon(shade, INK, body)
        pygame.draw.aalines(shade, INK, True, body)
        if muted:
            for d in (-1, 1):
                pygame.draw.line(shade, (255, 90, 90), (cx + 14 * S, cy - 12 * S * d),
                                 (cx + 36 * S, cy + 12 * S * d), round(5 * S))
        else:
            for i in range(1, 3):
                ring = pygame.Rect(0, 0, 26 * S * i, 26 * S * i)
                ring.center = (cx + 4 * S, cy)
                pygame.draw.arc(shade, INK, ring, -0.8, 0.8, round(4 * S))
        # Bar.
        bar = pygame.Rect(round(100 * S), 0, panel.w - round(130 * S), round(18 * S))
        bar.centery = panel.h // 2
        pygame.draw.rect(shade, (224, 214, 198), bar, border_radius=bar.h // 2)
        if level is not None and level > 0:
            fill = bar.copy()
            fill.w = max(bar.h, round(bar.w * min(1.0, level)))
            pygame.draw.rect(shade, (150, 150, 160) if muted else (255, 170, 0), fill,
                             border_radius=bar.h // 2)
        scr.blit(shade, panel)

    def draw_exit_progress(self):
        scr = self.screen
        S = self.S
        panel = pygame.Rect(0, 0, round(620 * S), round(120 * S))
        panel.midtop = (self.W // 2, round(30 * S))
        shade = pygame.Surface(panel.size, pygame.SRCALPHA)
        self.draw_card(shade, round(24 * S))
        scr.blit(shade, panel)
        ring = pygame.Rect(0, 0, round(80 * S), round(80 * S))
        ring.midleft = (panel.x + round(24 * S), panel.centery)
        pygame.draw.aacircle(scr, (224, 214, 198), ring.center, 40 * S, round(8 * S))
        p = min(1.0, self.exit_hold / EXIT_HOLD_SECONDS)
        pygame.draw.arc(scr, (255, 170, 0), ring, math.pi / 2 - 2 * math.pi * p, math.pi / 2, round(8 * S))
        msg = self.font.render("Keep holding to exit...", True, INK)
        sub = self.font.render("(the picture will be saved)", True, (110, 104, 116))
        scr.blit(msg, (ring.right + 24 * S, panel.centery - msg.get_height() - 2 * S))
        scr.blit(sub, (ring.right + 24 * S, panel.centery + 4 * S))

    def draw_exit_help(self):
        scr = self.screen
        fade = min(1.0, self.help_until - self.now)
        S = self.S
        panel = pygame.Rect(0, 0, round(max(720 * S, self.font.size("x" * 52)[0])), round(250 * S))
        panel.center = self.canvas_rect.center
        shade = pygame.Surface(panel.size, pygame.SRCALPHA)
        self.draw_card(shade, round(28 * S))
        title = self.font.render("To close Euan Paint, hold these keys together:", True, INK)
        shade.blit(title, title.get_rect(midtop=(panel.w / 2, 28 * S)))
        big = pygame.font.Font(None, round(64 * S))
        caps = [big.render(k, True, INK) for k in ("Ctrl", "Shift", "Q")]
        plus = big.render("+", True, INK)
        pad, gap = round(44 * S), round(30 * S)
        widths = [c.get_width() + pad for c in caps]
        x = (panel.w - sum(widths) - 2 * (plus.get_width() + gap)) / 2
        for i, (cap, w) in enumerate(zip(caps, widths)):
            key = pygame.Rect(round(x), round(88 * S), w, round(82 * S))
            pygame.draw.rect(shade, (150, 150, 165), key.move(0, round(6 * S)), border_radius=round(14 * S))
            pygame.draw.rect(shade, WHITE, key, border_radius=round(14 * S))
            shade.blit(cap, cap.get_rect(center=key.center))
            x += w
            if i < 2:
                shade.blit(plus, plus.get_rect(center=(x + (plus.get_width() + gap) / 2, key.centery)))
                x += plus.get_width() + gap
        sub = self.font.render(f"for {EXIT_HOLD_SECONDS:g} seconds. The picture is saved automatically.",
                               True, (110, 104, 116))
        shade.blit(sub, sub.get_rect(midbottom=(panel.w / 2, panel.h - 26 * S)))
        shade.set_alpha(round(255 * fade))
        scr.blit(shade, panel)

    # --------------------------------------------------------------- run
    def run(self):
        self.grab()
        clock = pygame.time.Clock()
        start = time.monotonic()
        while self.running:
            dt = clock.tick(60) / 1000
            self.now = time.monotonic() - start
            for e in pygame.event.get():
                self.handle(e)
            self.update(dt)
            self.draw()
            if self.window is not None:
                self.window.flip()
            else:
                pygame.display.flip()
        self.commit_text()
        self.commit_anims()
        self.commit_fills()
        self.autosave()


def open_display(windowed):
    """Open the app window. Returns (window or None, screen surface, mouse scale).

    The window asks for high-DPI rendering, so on a scaled desktop (say 5K at
    166%) the app draws at the monitor's real resolution instead of being
    stretched up blurry and jagged. Mouse events still arrive in window units,
    hence the mouse scale.
    """
    # Prefer native Wayland: it lets us inhibit desktop shortcuts (Super, Alt+Tab).
    if "SDL_VIDEODRIVER" not in os.environ and os.environ.get("WAYLAND_DISPLAY"):
        os.environ["SDL_VIDEODRIVER"] = "wayland"
        try:
            pygame.display.init()
        except pygame.error:
            del os.environ["SDL_VIDEODRIVER"]
    if not pygame.display.get_init():
        pygame.display.init()
    pygame.mouse.set_visible(False)
    if not hasattr(pygame, "Window"):  # plain pygame: no high-DPI window
        pygame.display.set_caption("Euan Paint")
        pygame.display.set_icon(make_icon(64))
        flags = 0 if windowed else pygame.FULLSCREEN
        return None, pygame.display.set_mode((1280, 800) if windowed else (0, 0), flags), 1.0
    size = (1280, 800) if windowed else pygame.display.get_desktop_sizes()[0]
    window = pygame.Window("Euan Paint", size, allow_high_dpi=True, fullscreen_desktop=not windowed)
    window.set_icon(make_icon(64))
    # Give the desktop a moment to settle the window at its final size.
    last = None
    for _ in range(20):
        pygame.event.pump()
        current = (window.size, window.get_surface().get_size())
        if current == last:
            break
        last = current
        pygame.time.wait(25)
    screen = window.get_surface()
    pygame.mouse.set_visible(False)
    return window, screen, screen.get_width() / window.size[0]


def main():
    ap = argparse.ArgumentParser(description="Euan Paint - a painting app for little ones")
    ap.add_argument("--windowed", action="store_true",
                    help="run in a normal window that can be closed (for grown-ups testing)")
    ap.add_argument("--no-sound", action="store_true", help="turn off sound effects")
    ap.add_argument("--no-voice", action="store_true", help="don't speak colour names")
    ap.add_argument("--christmas", choices=["auto", "on", "off"], default="auto",
                    help="Christmas stamps: auto shows them 1-25 December (default)")
    ap.add_argument("--make-icon", metavar="PNG", help="write the app icon to PNG and exit")
    args = ap.parse_args()

    if args.make_icon:
        pygame.image.save(make_icon(256), args.make_icon)
        return

    window, screen, mouse_scale = open_display(args.windowed)
    pygame.font.init()
    sounds = Sounds(enabled=not args.no_sound)
    App(screen, sounds, voice=not args.no_voice, windowed=args.windowed,
        window=window, mouse_scale=mouse_scale,
        christmas={"auto": None, "on": True, "off": False}[args.christmas]).run()
    pygame.quit()


if __name__ == "__main__":
    main()
