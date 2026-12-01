#!/usr/bin/env python3
"""Generate the FdeFa desktop icons and buttons as raw GFX1 pixel files.

FdeFa ("Fancy Desktop Environment For Anokos") draws Windows 7 Aero-style
icons, the Start orb, window caption buttons and Explorer navigation
buttons. Anokos can't read PNG, so this script draws every asset with
signed-distance shapes (supersampled, then box-filtered down) and writes:

    src/DesktopEnvironments/FdeFa/Icons/<Name><Size>.GFX

File format: ASCII "GFX1", int32 LE width, int32 LE height, then
width*height uint32 LE pixels, row by row from the top, each 0xAARRGGBB
with straight (not premultiplied) alpha. Fully transparent pixels are 0.

The Anokos logo art comes from docs/assets/logo.webp. The output is
deterministic: re-running the script reproduces identical files.

Usage (from the repo root):

    python tools/fdefa_art.py              # write the assets
    python tools/fdefa_art.py --preview    # also write build/fdefa_art_preview.png

Requires Python 3, numpy and Pillow.
"""

import math
import os
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, 'src', 'DesktopEnvironments', 'FdeFa', 'Icons')
LOGO = os.path.join(ROOT, 'docs', 'assets', 'logo.webp')
PREVIEW = os.path.join(ROOT, 'build', 'fdefa_art_preview.png')

SS = 4  # supersampling factor

ICON_SIZES = (16, 24, 32, 48, 64, 96)
TRAY_SIZES = (16, 24, 32, 48)
ORB_SIZES = (40, 48, 56, 64, 80, 96, 112, 128)


# ---------------------------------------------------------------------------
# Colors, gradients
# ---------------------------------------------------------------------------

def C(h, a=1.0):
    h = h.lstrip('#')
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0,
            int(h[4:6], 16) / 255.0, float(a))


def mix(c1, c2, t):
    return tuple(c1[i] * (1 - t) + c2[i] * t for i in range(4))


def alpha(c1, a):
    return (c1[0], c1[1], c1[2], c1[3] * a)


def stops_eval(t, stops):
    t = np.clip(t, 0.0, 1.0)
    out = np.empty(t.shape + (4,))
    pos = [p for p, _ in stops]
    for i in range(4):
        out[..., i] = np.interp(t, pos, [col[i] for _, col in stops])
    return out


def lin(c, x0, y0, x1, y1, stops):
    dx, dy = x1 - x0, y1 - y0
    t = ((c.X - x0) * dx + (c.Y - y0) * dy) / (dx * dx + dy * dy)
    return stops_eval(t, stops)


def vgrad(c, y0, y1, stops):
    return stops_eval((c.Y - y0) / float(y1 - y0), stops)


def hgrad(c, x0, x1, stops):
    return stops_eval((c.X - x0) / float(x1 - x0), stops)


def rad(c, cx, cy, rx, ry, stops):
    return stops_eval(np.hypot((c.X - cx) / rx, (c.Y - cy) / ry), stops)


# ---------------------------------------------------------------------------
# Canvas
# ---------------------------------------------------------------------------

class Cv(object):
    def __init__(self, w, h=None, margin=None, ss=SS):
        h = w if h is None else h
        self.w, self.h, self.ss = w, h, ss
        ys, xs = np.mgrid[0:h * ss, 0:w * ss]
        self.X = (xs + 0.5) / ss
        self.Y = (ys + 0.5) / ss
        self.buf = np.zeros((h * ss, w * ss, 4))
        n = min(w, h)
        self.n = n
        if margin is None:
            margin = max(1, int(round(n * 0.06)))
        self.m = margin
        self.u = n - 2 * margin
        self.lw = 1.0 if n < 80 else n / 48.0

    def p(self, f):
        return self.m + f * self.u

    def q(self, f):
        return float(int(math.floor(self.m + f * self.u + 0.5)))

    def cov(self, sd):
        return np.clip(0.5 - sd * self.ss, 0.0, 1.0)

    def paint(self, m, f, op=1.0):
        f = np.asarray(f, dtype=np.float64)
        if f.ndim == 1:
            rgb = f[:3]
            a = (f[3] * op) * m
        else:
            rgb = f[..., :3]
            a = f[..., 3] * m * op
        a = a[..., None]
        self.buf[..., :3] = rgb * a + self.buf[..., :3] * (1.0 - a)
        self.buf[..., 3:] = a + self.buf[..., 3:] * (1.0 - a)

    def fill(self, sd, f, op=1.0, clip=None):
        m = self.cov(sd)
        if clip is not None:
            m = m * self.cov(clip)
        self.paint(m, f, op)

    def erase(self, m):
        self.buf *= (1.0 - m)[..., None]

    def result(self):
        """Box-filter down; return (h, w, 4) straight RGBA float."""
        ss = self.ss
        b = self.buf.reshape(self.h, ss, self.w, ss, 4).mean(axis=(1, 3))
        a = b[..., 3:4]
        rgb = np.where(a > 1e-6, b[..., :3] / np.maximum(a, 1e-6), 0.0)
        return np.concatenate([np.clip(rgb, 0, 1), np.clip(a, 0, 1)], axis=2)


# ---------------------------------------------------------------------------
# Signed distance shapes (units: output pixels; negative = inside)
# ---------------------------------------------------------------------------

def U(*a):
    r = a[0]
    for x in a[1:]:
        r = np.minimum(r, x)
    return r


def I(*a):
    r = a[0]
    for x in a[1:]:
        r = np.maximum(r, x)
    return r


def D(a, b):
    return np.maximum(a, -b)


def band(sd, w):
    """A stroke of width w centred on the shape outline."""
    return np.abs(sd) - w / 2.0


def sd_circle(c, cx, cy, r):
    return np.hypot(c.X - cx, c.Y - cy) - r


def sd_ellipse(c, cx, cy, a, b):
    x = c.X - cx
    y = c.Y - cy
    k0 = np.hypot(x / a, y / b)
    k1 = np.hypot(x / (a * a), y / (b * b))
    return k0 * (k0 - 1.0) / np.maximum(k1, 1e-9)


def sd_rect(c, x0, y0, x1, y1, r=0.0, ang=0.0):
    if np.isscalar(r):
        r = (r, r, r, r)  # tl, tr, br, bl
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    hx, hy = abs(x1 - x0) / 2.0, abs(y1 - y0) / 2.0
    px = c.X - cx
    py = c.Y - cy
    if ang:
        a = math.radians(-ang)
        ca, sa = math.cos(a), math.sin(a)
        px, py = px * ca - py * sa, px * sa + py * ca
    rr = np.where(px < 0, np.where(py < 0, r[0], r[3]),
                  np.where(py < 0, r[1], r[2]))
    qx = np.abs(px) - hx + rr
    qy = np.abs(py) - hy + rr
    return (np.minimum(np.maximum(qx, qy), 0.0) +
            np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0)) - rr)


def sd_seg(c, ax, ay, bx, by, w):
    pax = c.X - ax
    pay = c.Y - ay
    bax, bay = bx - ax, by - ay
    h = np.clip((pax * bax + pay * bay) / (bax * bax + bay * bay), 0.0, 1.0)
    return np.hypot(pax - bax * h, pay - bay * h) - w / 2.0


def sd_lines(c, pts, w):
    return U(*[sd_seg(c, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], w)
               for i in range(len(pts) - 1)])


def sd_poly(c, pts):
    X, Y = c.X, c.Y
    n = len(pts)
    d = (X - pts[0][0]) ** 2 + (Y - pts[0][1]) ** 2
    s = np.ones_like(X)
    j = n - 1
    for i in range(n):
        vix, viy = pts[i]
        vjx, vjy = pts[j]
        ex, ey = vjx - vix, vjy - viy
        wx = X - vix
        wy = Y - viy
        h = np.clip((wx * ex + wy * ey) / (ex * ex + ey * ey), 0.0, 1.0)
        bx = wx - ex * h
        by = wy - ey * h
        d = np.minimum(d, bx * bx + by * by)
        c1 = Y >= viy
        c2 = Y < vjy
        c3 = ex * wy > ey * wx
        flip = (c1 & c2 & c3) | (~c1 & ~c2 & ~c3)
        s = np.where(flip, -s, s)
        j = i
    return s * np.sqrt(d)


def inset(pts, d):
    """Offset a convex polygon inward by d."""
    n = len(pts)
    area = sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1]
               for i in range(n))
    sg = 1.0 if area > 0 else -1.0
    lines = []
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        ex, ey = x1 - x0, y1 - y0
        L = math.hypot(ex, ey)
        nx, ny = sg * -ey / L, sg * ex / L
        lines.append((x0 + nx * d, y0 + ny * d, ex, ey))
    out = []
    for i in range(n):
        ax, ay, aex, aey = lines[i - 1]
        bx, by, bex, bey = lines[i]
        den = aex * bey - aey * bex
        if abs(den) < 1e-12:
            out.append((bx, by))
            continue
        t = ((bx - ax) * bey - (by - ay) * bex) / den
        out.append((ax + aex * t, ay + aey * t))
    return out


def sd_rpoly(c, pts, r):
    return sd_poly(c, inset(pts, r)) - r


def rot(pts, cx, cy, ang):
    a = math.radians(ang)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa, cy + (x - cx) * sa + (y - cy) * ca)
            for x, y in pts]


def sd_halfplane(c, x0, y0, nx, ny):
    """Inside where (p - p0) . n < 0."""
    L = math.hypot(nx, ny)
    return ((c.X - x0) * nx + (c.Y - y0) * ny) / L


def sd_arc(c, cx, cy, r, w, a0, a1):
    """Ring segment from angle a0 to a1 (degrees, 0 = +x, y down), round caps."""
    ring = band(sd_circle(c, cx, cy, r), w)
    am = math.radians((a0 + a1) / 2.0)
    half = math.radians((a1 - a0) / 2.0)
    ang = np.arctan2(c.Y - cy, c.X - cx) - am
    ang = (ang + math.pi) % (2 * math.pi) - math.pi
    inside = np.abs(ang) <= half
    e0 = (cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0)))
    e1 = (cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1)))
    caps = U(sd_circle(c, e0[0], e0[1], w / 2.0), sd_circle(c, e1[0], e1[1], w / 2.0))
    return np.where(inside, np.minimum(ring, caps), caps)


# ---------------------------------------------------------------------------
# Painting helpers
# ---------------------------------------------------------------------------

def blur(a, sigma):
    if sigma <= 0:
        return a
    r = int(math.ceil(sigma * 3))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / float(sigma)) ** 2)
    k /= k.sum()
    p = np.pad(a, ((r, r), (0, 0)))
    o = np.zeros_like(a)
    for i in range(2 * r + 1):
        o += k[i] * p[i:i + a.shape[0]]
    p = np.pad(o, ((0, 0), (r, r)))
    o2 = np.zeros_like(a)
    for i in range(2 * r + 1):
        o2 += k[i] * p[:, i:i + a.shape[1]]
    return o2


def shift(a, dx, dy):
    o = np.zeros_like(a)
    h, w = a.shape
    sx, sy = int(round(dx)), int(round(dy))
    ys0, ys1 = max(0, sy), min(h, h + sy)
    xs0, xs1 = max(0, sx), min(w, w + sx)
    o[ys0:ys1, xs0:xs1] = a[ys0 - sy:ys1 - sy, xs0 - sx:xs1 - sx]
    return o


def shadow(c, sd, dx=0.0, dy=1.0, sig=1.0, a=0.35, col='#000000'):
    m = c.cov(sd)
    m = shift(m, dx * c.ss, dy * c.ss)
    m = blur(m, sig * c.ss)
    c.paint(m, C(col, a))


def glow(c, sd, sig, col, a):
    m = blur(c.cov(sd), sig * c.ss)
    c.paint(np.clip(m * 1.6, 0, 1), C(col, a) if isinstance(col, str) else alpha(col, a))


def shape(c, sd, fill, line=None, lw=None, hi=None, hiw=None, clip=None):
    """Fill a shape, with an optional inner outline and inner highlight."""
    lw = c.lw if lw is None else lw
    hiw = lw if hiw is None else hiw
    cm = 1.0 if clip is None else c.cov(clip)
    if line is not None:
        c.paint(c.cov(sd) * cm, line)
        c.paint(c.cov(sd + lw) * cm, fill)
        if hi is not None:
            c.paint(c.cov(sd + lw) * (1.0 - c.cov(sd + lw + hiw)) * cm, hi)
    else:
        c.paint(c.cov(sd) * cm, fill)
        if hi is not None:
            c.paint(c.cov(sd) * (1.0 - c.cov(sd + hiw)) * cm, hi)


def gloss(c, sd_shape, sd_region, y0, y1, a0=0.6, a1=0.05, col='#FFFFFF'):
    m = c.cov(sd_shape) * c.cov(sd_region)
    c.paint(m, vgrad(c, y0, y1, [(0, C(col, a0)), (1, C(col, a1))]))


def topfade(c, y0, y1, a0, a1, col='#FFFFFF'):
    return vgrad(c, y0, y1, [(0, C(col, a0)), (1, C(col, a1))])


# ---------------------------------------------------------------------------
# Reusable drawings
# ---------------------------------------------------------------------------

TAN_LINE = C('#B08024')
TAN_LINE2 = C('#C9962B')


def folder(c, x0, y0, x1, y1, emblem=None, flat_front=False):
    w, h = x1 - x0, y1 - y0
    lw = c.lw
    r = max(1.0, round(w * 0.05))
    small = c.n <= 24
    bt = y0 + max(1, round(h * 0.11))          # back panel top, below the tab
    tabr = x0 + round(w * 0.38)
    tab = sd_rpoly(c, [(x0, y0), (tabr - (bt - y0), y0), (tabr + (bt - y0) * 0.6, bt + 2 * r),
                       (x0, bt + 2 * r)], min(r, 0.45 * (bt - y0) + 0.3))
    back = U(sd_rect(c, x0, bt, x1, y1, r), tab)
    if c.n >= 32:
        shadow(c, back, 0, lw * 0.8, lw * 0.9, 0.22)
    shape(c, back, vgrad(c, y0, y1, [(0, C('#F2CB62')), (1, C('#D6A23A'))]),
          line=TAN_LINE, hi=topfade(c, y0, y0 + h * 0.4, 0.55, 0.0, '#FFF4C8'))
    # papers
    ft = y0 + round(h * (0.36 if not small else 0.40))
    pt = bt + max(1, round(h * 0.07))
    px0 = x0 + max(lw + 1, round(w * 0.08))
    px1 = x1 - max(lw + 1, round(w * 0.10))
    paper = sd_rect(c, px0, pt, px1, ft + 2, 0)
    shape(c, paper, vgrad(c, pt, ft, [(0, C('#FFFFFF')), (1, C('#E7EAEE'))]),
          line=C('#A8ADB5') if c.n >= 32 else None)
    if c.n >= 48:
        p2 = sd_rect(c, px0 + round(w * 0.05), pt - round(h * 0.03), px1 + round(w * 0.02),
                     ft + 2, 0, ang=-0.0)
        shape(c, D(p2, paper + 0.01), C('#F7F8FA'), line=C('#B5BAC2'))
        shape(c, paper, vgrad(c, pt, ft, [(0, C('#FFFFFF')), (1, C('#E7EAEE'))]),
              line=C('#A8ADB5'))
    # front panel
    sk = max(1, round(w * 0.06))
    if flat_front:
        sk = 0
    pts = [(x0 + sk, ft), (x1, ft), (x1 - sk * 0.5, y1), (x0, y1)]
    front = sd_rpoly(c, pts, min(r, 2.0 * lw if c.n >= 48 else 0.8))
    shape(c, front,
          vgrad(c, ft, y1, [(0, C('#FDEAA8')), (0.3, C('#F8DA78')), (0.75, C('#F1C95E')),
                            (1, C('#E8B84A'))]),
          line=TAN_LINE if small else TAN_LINE2,
          hi=vgrad(c, ft, y1, [(0, C('#FFFFFF', 0.85)), (1, C('#FFF6D8', 0.25))]))
    if c.n >= 32:
        gl = sd_rect(c, x0, ft, x1, ft + (y1 - ft) * 0.45)
        gloss(c, front + lw * 2, gl, ft, ft + (y1 - ft) * 0.45, 0.30, 0.0)
    if emblem is not None:
        fh = y1 - ft
        if small:
            e = round(w * 0.66)
            ex1 = x1 + (0 if c.n == 16 else 0)
            ey1 = y1 + (1 if c.n == 16 else 1)
            emblem(c, ex1 - e, ey1 - e, ex1, ey1)
        else:
            e = round(min(w * 0.50, fh * 0.90))
            cx = (x0 + x1) / 2.0 + w * 0.02
            cy = ft + fh * 0.52
            ex0 = round(cx - e / 2.0)
            ey0 = round(cy - e / 2.0)
            emblem(c, ex0, ey0, ex0 + e, ey0 + e)
    return front


def page(c, x0, y0, x1, y1, f=None, outline=None):
    w = x1 - x0
    lw = c.lw
    if f is None:
        f = max(3, round(w * 0.30))
    body = sd_poly(c, [(x0, y0), (x1 - f, y0), (x1, y0 + f), (x1, y1), (x0, y1)])
    if c.n >= 32 and (y1 - y0) > 16:
        shadow(c, body, lw * 0.5, lw * 0.8, lw * 0.9, 0.25)
    line = outline or (C('#7E8792') if c.n <= 24 else C('#8D96A1'))
    shape(c, body, lin(c, x0, y0, x1, y1, [(0, C('#FFFFFF')), (0.6, C('#F6F7F9')),
                                          (1, C('#E3E7EC'))]),
          line=line, hi=C('#FFFFFF', 0.9) if c.n >= 48 else None)
    fold = sd_poly(c, [(x1 - f, y0), (x1 - f, y0 + f), (x1, y0 + f)])
    shape(c, fold + 0.0, lin(c, x1 - f, y0 + f, x1 - f * 0.5, y0 + f * 0.5,
                             [(0, C('#FFFFFF')), (1, C('#C9D0D8'))]), line=line)
    return body


def page_box(c):
    """Standard page rectangle for file icons."""
    x0 = c.q(0.13)
    x1 = c.q(0.87)
    if c.n == 16:
        x0, x1 = 2.0, 14.0
    return x0, c.q(0.0), x1, c.q(1.0)


def text_lines(c, x0, y0, x1, y1, colors=None, indents=None, lens=None):
    n = c.n
    if n <= 16:
        step, th = 2, 1
    elif n <= 24:
        step, th = 2, 1
    elif n <= 32:
        step, th = 3, 1
    elif n <= 48:
        step, th = 3, 1
    elif n <= 64:
        step, th = 4, 1.5 if False else 1
    else:
        step, th = 5, 2
    y = y0
    i = 0
    unit = max(1, round((x1 - x0) * 0.12))
    while y + th <= y1 + 0.01:
        ln = lens[i % len(lens)] if lens else 1.0
        ind = (indents[i % len(indents)] * unit) if indents else 0
        xe = x0 + ind + (x1 - x0 - ind) * ln
        xe = round(xe)
        if xe > x0 + ind:
            col = colors[i % len(colors)] if colors else C('#9AA3AE')
            c.fill(sd_rect(c, x0 + ind, y, xe, y + th), col)
        y += step
        i += 1


def landscape(c, x0, y0, x1, y1, border=None, line=None):
    w, h = x1 - x0, y1 - y0
    lw = c.lw
    bw = border if border is not None else max(1, round(min(w, h) * 0.09))
    frame = sd_rect(c, x0, y0, x1, y1, 0)
    shape(c, frame, vgrad(c, y0, y1, [(0, C('#FFFFFF')), (1, C('#E6E9ED'))]),
          line=line or C('#7D8794'))
    ix0, iy0, ix1, iy1 = x0 + lw + bw, y0 + lw + bw, x1 - lw - bw, y1 - lw - bw
    iw, ih = ix1 - ix0, iy1 - iy0
    inner = sd_rect(c, ix0, iy0, ix1, iy1)
    c.fill(inner, vgrad(c, iy0, iy1, [(0, C('#3E8DE3')), (0.7, C('#A9D8FF')), (1, C('#D8F0FF'))]))
    if iw >= 7:
        sr = max(0.9, min(iw, ih) * 0.14)
        c.fill(sd_circle(c, ix0 + iw * 0.74, iy0 + ih * 0.30, sr),
               rad(c, ix0 + iw * 0.74, iy0 + ih * 0.30, sr, sr,
                   [(0, C('#FFF8C0')), (0.6, C('#FFD84A')), (1, C('#F4B21E'))]), clip=inner)
    c.fill(sd_ellipse(c, ix0 + iw * 0.22, iy1 + ih * 0.22, iw * 0.70, ih * 0.62),
           vgrad(c, iy0 + ih * 0.4, iy1, [(0, C('#9AD86C')), (1, C('#4FA83A'))]), clip=inner)
    c.fill(sd_ellipse(c, ix0 + iw * 0.90, iy1 + ih * 0.30, iw * 0.62, ih * 0.58),
           vgrad(c, iy0 + ih * 0.5, iy1, [(0, C('#5DB845')), (1, C('#2B7F24'))]), clip=inner)
    return frame


def gear(c, cx, cy, R, teeth, fill, line, hole=0.34, lw=None):
    p = 2 * math.pi / teeth
    rr = R * (0.76 if R > 6 else 0.70)
    pts = []
    for i in range(teeth):
        a = i * p - math.pi / 2
        for ang, rad_ in ((a - 0.5 * p, rr), (a - 0.27 * p, rr), (a - 0.17 * p, R),
                          (a + 0.17 * p, R), (a + 0.27 * p, rr)):
            pts.append((cx + rad_ * math.cos(ang), cy + rad_ * math.sin(ang)))
    g = D(sd_poly(c, pts), sd_circle(c, cx, cy, R * hole))
    shape(c, g, fill, line=line, lw=lw,
          hi=topfade(c, cy - R, cy + R, 0.65, 0.0) if R > 8 else None)
    return g


def monitor(c, x0, y0, x1, y1, screen=None):
    w, h = x1 - x0, y1 - y0
    lw = c.lw
    cx = (x0 + x1) / 2.0
    sh = y0 + round(h * 0.76)
    br = max(1.0, round(w * 0.05))
    # stand
    nk = max(1.0, round(w * 0.09))
    by0 = y1 - max(2, round(h * 0.12))
    neck = sd_poly(c, [(cx - nk, sh - 1), (cx + nk, sh - 1), (cx + nk * 1.4, by0 + 0.5),
                       (cx - nk * 1.4, by0 + 0.5)])
    metal = vgrad(c, sh, y1, [(0, C('#E9EDF1')), (0.5, C('#B7BFC8')), (1, C('#8C96A2'))])
    shape(c, neck, hgrad(c, cx - nk * 1.4, cx + nk * 1.4,
                         [(0, C('#9AA3AD')), (0.4, C('#E4E8EC')), (1, C('#8A939E'))]),
          line=C('#5E6772'))
    bw = max(nk * 2.6, round(w * 0.30))
    base = sd_rect(c, cx - bw, by0, cx + bw, y1, min(2.5, (y1 - by0) / 2.0))
    shape(c, base, metal, line=C('#5E6772'),
          hi=C('#FFFFFF', 0.7) if c.n >= 48 else None)
    # bezel
    bez = sd_rect(c, x0, y0, x1, sh, br)
    if c.n >= 32:
        shadow(c, bez, 0, lw, lw, 0.25)
    shape(c, bez, vgrad(c, y0, sh, [(0, C('#5C646E')), (0.5, C('#30363E')), (1, C('#1A1E23'))]),
          line=C('#0E1114'), hi=topfade(c, y0, sh, 0.55, 0.12, '#C8D0DA'))
    b = max(0, round(w * 0.07)) if c.n > 16 else 1
    sx0, sy0, sx1, sy1 = x0 + lw + b, y0 + lw + b, x1 - lw - b, sh - lw - b
    scr = sd_rect(c, sx0, sy0, sx1, sy1, 0)
    sw, sh2 = sx1 - sx0, sy1 - sy0
    c.fill(scr, rad(c, sx0 + sw * 0.5, sy0 + sh2 * 0.62, sw * 0.75, sh2 * 0.95,
                    [(0, C('#B6E6FF')), (0.35, C('#5FB2F4')), (0.75, C('#2F7BD8')),
                     (1, C('#164C9E'))]))
    if screen is not None:
        screen(c, sx0, sy0, sx1, sy1)
    if sw >= 8:
        # swoosh
        sw_sd = band(sd_ellipse(c, sx0 + sw * 0.15, sy1 + sh2 * 0.55, sw * 1.0, sh2 * 0.85),
                     max(0.8, sh2 * 0.10))
        c.fill(sw_sd, C('#DDF4FF', 0.55), clip=scr)
    # diagonal glass reflection
    hp = sd_halfplane(c, sx0 + sw * 0.62, sy0, sh2, sw * 0.62)
    c.fill(I(scr, hp), lin(c, sx0, sy0, sx0 + sw * 0.4, sy1, [(0, C('#FFFFFF', 0.45)),
                                                             (1, C('#FFFFFF', 0.05))]))
    return bez


# ---------------------------------------------------------------------------
# Anokos emblem (vector version of the scales and sword in docs/assets/logo)
# Coordinates are in a 730-unit frame measured from the logo.
# ---------------------------------------------------------------------------

def _ep(x, y):
    return ((x - 385.0) / 730.0, (y - 350.0) / 730.0)


def emblem_parts(c, cx, cy, E, minw=0.9, birds=True):
    """Return (sword_sd, scales_sd, birds_sd) for an emblem of size E at (cx, cy)."""
    def P(x, y):
        u, v = _ep(x, y)
        return (cx + u * E, cy + v * E)

    def W(units, mn=minw):
        return max(mn, units / 730.0 * E)

    tip = np.array([680.0, 30.0])
    hc = np.array([292.0, 578.0])
    d = hc - tip
    d /= np.linalg.norm(d)
    nrm = np.array([d[1], -d[0]])
    hw = max(25.0, 0.6 * 730.0 / E)
    blade = [tip, tip + d * 70 + nrm * hw, hc + nrm * hw, hc - nrm * hw, tip + d * 70 - nrm * hw]
    sword = sd_poly(c, [P(*p) for p in blade])
    g = hc + d * 6
    guard = [g + nrm * 104 - d * 44, g + nrm * 108 + d * 46, g + nrm * 50 + d * 34,
             g - nrm * 50 + d * 34, g - nrm * 108 + d * 46, g - nrm * 104 - d * 44,
             g - nrm * 50 - d * 32, g + nrm * 50 - d * 32]
    sword = U(sword, sd_poly(c, [P(*p) for p in guard]))
    grip_end = hc + d * 92
    a, b = P(*hc), P(*grip_end)
    sword = U(sword, sd_seg(c, a[0], a[1], b[0], b[1], W(40, minw * 1.2)))
    # scales
    beam = sd_poly(c, [P(462, 144), P(696, 256), P(694, 264), P(216, 268), P(212, 260)])
    if E < 40:
        beam = sd_poly(c, [P(462, 140), P(700, 256), P(700, 268), P(212, 272), P(208, 260)])
    sw = W(7)
    parts = [beam]
    for hx, xs, pan in ((238, (172, 238, 305), (160, 328, 304, 192)),
                        (668, (598, 668, 744), (582, 750, 722, 612))):
        hy = 264
        for i, x in enumerate(xs):
            if i == 1 and E < 60:
                continue
            p0, p1 = P(hx, hy), P(x, 436)
            parts.append(sd_seg(c, p0[0], p0[1], p1[0], p1[1], sw))
        pa, pb, pc_, pd = pan
        pan_h = 36 if E >= 40 else max(36, 1.6 * 730.0 / E)
        parts.append(sd_poly(c, [P(pa, 432), P(pb, 432), P(pc_, 432 + pan_h),
                                 P(pd, 432 + pan_h)]))
    scales = U(*parts)
    bsd = None
    if birds:
        bw = W(12, minw)
        bl = []
        for pts in (((22, 135), (72, 174), (122, 130)),
                    ((128, 94), (180, 130), (232, 86)),
                    ((104, 208), (148, 190), (192, 210))):
            bl.append(sd_lines(c, [P(*p) for p in pts], bw))
        bsd = U(*bl)
    return sword, scales, bsd


def emblem(c, cx, cy, E, fill, shadow_a=0.0, minw=0.9, birds=True):
    sw, sc, bd = emblem_parts(c, cx, cy, E, minw, birds)
    all_ = U(sw, sc) if bd is None else U(sw, sc, bd)
    if shadow_a > 0:
        shadow(c, all_, 0, max(0.5, E / 60.0), max(0.6, E / 50.0), shadow_a, '#062050')
    c.fill(all_, fill)
    return all_


_LOGO_CACHE = {}


def logo_image(n):
    """The original logo, resized to n x n with LANCZOS (premultiplied)."""
    if n in _LOGO_CACHE:
        return _LOGO_CACHE[n]
    im = Image.open(LOGO).convert('RGBA')
    bbox = im.getchannel('A').getbbox()
    im = im.crop(bbox)
    pm = im.convert('RGBa').resize((n, n), Image.LANCZOS)
    a = np.asarray(pm.convert('RGBA'), dtype=np.float64) / 255.0
    _LOGO_CACHE[n] = a
    return a


# ---------------------------------------------------------------------------
# Icons. Each takes a Cv and draws into it.
# ---------------------------------------------------------------------------

def folder_box(c):
    if c.n == 16:
        return 1.0, 2.0, 15.0, 14.0
    return c.q(0.0), c.q(0.08), c.q(1.0), c.q(0.94)


def ic_folder(c):
    folder(c, *folder_box(c))


def emb_page(c, x0, y0, x1, y1):
    e = x1 - x0
    px0, px1 = x0 + round(e * 0.14), x1 - round(e * 0.14)
    f = max(2, round((px1 - px0) * 0.32))
    page(c, px0, y0, px1, y1, f)
    lw = c.lw
    if c.n >= 32:
        text_lines(c, px0 + lw + max(1, round(e * 0.10)), y0 + f + lw + 1,
                   px1 - lw - max(1, round(e * 0.10)), y1 - lw - max(1, round(e * 0.08)),
                   lens=(1.0, 0.8, 1.0, 0.6))
    else:
        for yy in range(int(y0 + f + 1), int(y1 - 1), 2):
            c.fill(sd_rect(c, px0 + 2, yy, px1 - 2, yy + 1), C('#8E98A4'))


def emb_photo(c, x0, y0, x1, y1):
    e = x1 - x0
    h = round(e * 0.80)
    yy = y1 - h - (0 if c.n <= 24 else round(e * 0.06))
    fr = sd_rect(c, x0, yy, x1, yy + h)
    if c.n >= 32:
        shadow(c, fr, 0.5, c.lw, c.lw, 0.3)
    landscape(c, x0, yy, x1, yy + h, border=(0 if c.n <= 24 else None),
              line=C('#5C6672'))


def emb_note(c, x0, y0, x1, y1):
    e = x1 - x0
    lw = c.lw

    def note_sd(grow=0.0):
        hr = e * 0.17
        h1 = (x0 + e * 0.30, y0 + e * 0.78)
        h2 = (x0 + e * 0.76, y0 + e * 0.68)
        st = max(1.0, e * 0.10)
        heads = U(sd_ellipse(c, h1[0], h1[1], hr * 1.15, hr * 0.85),
                  sd_ellipse(c, h2[0], h2[1], hr * 1.15, hr * 0.85))
        s1x = h1[0] + hr * 1.15 - st
        s2x = h2[0] + hr * 1.15 - st
        stems = U(sd_rect(c, s1x, y0 + e * 0.18, s1x + st, h1[1]),
                  sd_rect(c, s2x, y0 + e * 0.08, s2x + st, h2[1]))
        bt = max(1.5, e * 0.18)
        beam = sd_poly(c, [(s1x, y0 + e * 0.18), (s2x + st, y0 + e * 0.06),
                           (s2x + st, y0 + e * 0.06 + bt), (s1x, y0 + e * 0.18 + bt)])
        return U(heads, stems, beam) - grow

    if c.n <= 24:
        k = e / 9.0
        h1, h2 = (x0 + 2.0 * k, y0 + 7.4 * k), (x0 + 6.6 * k, y0 + 6.4 * k)
        hrx, hry = 1.9 * k, 1.4 * k
        s1x = round(h1[0] + hrx - 1.0 * k)
        s2x = round(h2[0] + hrx - 1.0 * k)
        sw = max(1.0, round(k))
        n = U(sd_ellipse(c, h1[0], h1[1], hrx, hry), sd_ellipse(c, h2[0], h2[1], hrx, hry),
              sd_rect(c, s1x, y0 + 1.5 * k, s1x + sw, h1[1]),
              sd_rect(c, s2x, y0 + 0.5 * k, s2x + sw, h2[1]),
              sd_poly(c, [(s1x, y0 + 1.5 * k), (s2x + sw, y0 + 0.5 * k),
                          (s2x + sw, y0 + 2.6 * k), (s1x, y0 + 3.6 * k)]))
        c.fill(n, vgrad(c, y0, y1, [(0, C('#3F8BE0')), (1, C('#123A80'))]))
        return
    n = note_sd()
    if c.n >= 48:
        c.fill(n - lw, C('#FFFFFF', 0.9))
    shape(c, n, lin(c, x0, y0, x1, y1, [(0, C('#6CB4F5')), (0.5, C('#2F7BD8')),
                                        (1, C('#1A4E9C'))]),
          line=C('#123E80'))


def emb_film(c, x0, y0, x1, y1):
    e = x1 - x0
    lw = c.lw
    sy0, sy1 = y0 + round(e * 0.14), y1 - round(e * 0.10)
    strip = sd_rect(c, x0, sy0, x1, sy1, max(0.5, e * 0.04))
    if c.n >= 32:
        shadow(c, strip, 0.5, lw, lw, 0.3)
    shape(c, strip, vgrad(c, sy0, sy1, [(0, C('#4A525C')), (1, C('#1C2026'))]), line=C('#0C0E11'))
    hh = max(1.0, round(e * 0.10))
    fy0, fy1 = sy0 + lw + hh + 1, sy1 - lw - hh - 1
    if c.n <= 24:
        fy0, fy1 = sy0 + 2, sy1 - 2
    fr = sd_rect(c, x0 + lw + 1, fy0, x1 - lw - 1, fy1)
    c.fill(fr, vgrad(c, fy0, fy1, [(0, C('#A9DBFF')), (0.5, C('#4F9FEA')), (1, C('#1E56B5'))]))
    if c.n >= 32:
        mid = (x0 + x1) / 2.0
        c.fill(sd_rect(c, mid - lw / 2.0, fy0, mid + lw / 2.0, fy1), C('#1C2026'))
    # sprocket holes
    step = max(2.0, round(e * 0.16))
    hw = max(1.0, round(step * 0.5))
    x = x0 + lw + max(1, round(step * 0.4))
    while x + hw <= x1 - lw:
        c.fill(sd_rect(c, x, sy0 + lw + (0 if c.n <= 24 else 1) * 0.5,
                       x + hw, sy0 + lw + hh - (0 if c.n <= 24 else 0.0)), C('#F2F4F6'))
        c.fill(sd_rect(c, x, sy1 - lw - hh, x + hw, sy1 - lw), C('#F2F4F6'))
        x += step


def emb_arrow(c, x0, y0, x1, y1):
    e = x1 - x0
    cx = (x0 + x1) / 2.0
    sw = max(1.5, round(e * 0.36 / 2.0) * 1.0)
    hy = y0 + round(e * 0.44)
    pts = [(cx - sw, y0), (cx + sw, y0), (cx + sw, hy), (x1, hy), (cx, y1), (x0, hy),
           (cx - sw, hy)]
    a = sd_poly(c, pts)
    if c.n >= 32:
        shadow(c, a, 0.5, c.lw, c.lw, 0.3)
    shape(c, a, hgrad(c, x0, x1, [(0, C('#A8EE7C')), (0.45, C('#5FCB3A')), (1, C('#2E8C1E'))]),
          line=C('#1D6A12'),
          hi=C('#FFFFFF', 0.45) if c.n >= 48 else None)


def ic_documents(c):
    folder(c, *folder_box(c), emblem=emb_page)


def ic_pictures(c):
    folder(c, *folder_box(c), emblem=emb_photo)


def ic_music(c):
    folder(c, *folder_box(c), emblem=emb_note)


def ic_videos(c):
    folder(c, *folder_box(c), emblem=emb_film)


def ic_downloads(c):
    folder(c, *folder_box(c), emblem=emb_arrow)


def person(c, x0, y0, x1, y1):
    w, h = x1 - x0, y1 - y0
    lw = c.lw
    cx = (x0 + x1) / 2.0
    hr = w * 0.24
    hy = y0 + hr + lw * 0.5
    by0 = y0 + h * 0.50
    body = sd_rect(c, x0, by0, x1, y1, (w * 0.42, w * 0.42, 0, 0))
    if c.n >= 32:
        shadow(c, U(body, sd_circle(c, cx, hy, hr)), 0.4, lw, lw, 0.3)
    shape(c, body, vgrad(c, by0, y1, [(0, C('#9BE374')), (0.5, C('#55B83A')), (1, C('#2E8A22'))]),
          line=C('#1F6216'), hi=C('#FFFFFF', 0.5) if c.n >= 48 else None)
    head = sd_circle(c, cx, hy, hr)
    shape(c, head, rad(c, cx - hr * 0.3, hy - hr * 0.3, hr * 1.6, hr * 1.6,
                       [(0, C('#FFE9D2')), (0.6, C('#F3C9A0')), (1, C('#D99E70'))]),
          line=C('#8A5A36'))
    if c.n >= 24:
        hair = I(head + lw * 0.5, sd_ellipse(c, cx, hy - hr * 0.95, hr * 1.3, hr * 0.78))
        c.fill(hair, vgrad(c, hy - hr, hy, [(0, C('#7A5030')), (1, C('#4A2E18'))]))


def ic_userfolder(c):
    x0, y0, x1, y1 = folder_box(c)
    folder(c, x0, y0, x1, y1)
    if c.n == 16:
        person(c, 7.0, 6.0, 15.0, 15.0)
    elif c.n == 24:
        person(c, 11.0, 8.0, 23.0, 23.0)
    else:
        w = c.u
        pw = round(w * 0.50)
        px1 = c.q(0.96)
        person(c, px1 - pw, round(c.p(0.28)), px1, c.q(1.0))


def ic_computer(c):
    if c.n == 16:
        monitor(c, 1.0, 1.0, 15.0, 15.0)
    else:
        monitor(c, c.q(0.0), c.q(0.04), c.q(1.0), c.q(0.98))


def recyclebin_small(c, full):
    lw = c.lw
    if c.n == 16:
        x0, x1, rt, rb, yb, ins = 2.0, 14.0, 3.0, 5.0, 15.0, 1.0
    else:
        x0, x1, rt, rb, yb, ins = 3.0, 21.0, 4.0, 7.0, 23.0, 1.5
    w = x1 - x0
    pl = C('#6F7883')
    if full:
        k = c.n / 16.0
        s1 = sd_rect(c, x0 + 1.2 * k, 0.4 * k, x0 + 6.0 * k, rb + 1, 0, ang=-16)
        shape(c, s1, vgrad(c, 0, rb, [(0, C('#FFFFFF')), (1, C('#E4E8EC'))]), line=pl)
        s2 = sd_rect(c, x0 + 6.2 * k, 0.0, x0 + 10.8 * k, rb + 1, 0, ang=14)
        shape(c, s2, vgrad(c, 0, rb, [(0, C('#FFFFFF')), (1, C('#DDE2E7'))]), line=pl)
    body = sd_poly(c, [(x0 + 0.5, rb - 0.5), (x1 - 0.5, rb - 0.5), (x1 - 0.5 - ins, yb),
                       (x0 + 0.5 + ins, yb)])
    shape(c, body, hgrad(c, x0, x1, [(0, C('#7E9CBB', 0.92)), (0.25, C('#DDEAF5', 0.75)),
                                     (0.45, C('#F4F9FD', 0.70)), (0.75, C('#B8CDE1', 0.75)),
                                     (1, C('#6E8DAE', 0.92))]),
          line=C('#3F5974'))
    if c.n == 24:
        for t in (0.36, 0.64):
            c.fill(sd_rect(c, round(x0 + t * w), rb, round(x0 + t * w) + 1, yb - 1),
                   C('#5F7B98', 0.35))
    rim = sd_rect(c, x0, rt, x1, rb, 0.6)
    shape(c, rim, vgrad(c, rt, rb, [(0, C('#FFFFFF')), (1, C('#B9CBDC'))]), line=C('#3F5974'))


def ic_recyclebin(c, full=False):
    lw = c.lw
    if c.n <= 24:
        recyclebin_small(c, full)
        return
    x0, x1 = c.p(0.10), c.p(0.90)
    if c.n == 16:
        x0, x1 = 2.0, 14.0
    cx = (x0 + x1) / 2.0
    w = x1 - x0
    my = c.p(0.17) if c.n > 16 else 3.5
    mry = max(1.2, w * 0.09)
    yb = c.q(0.97) if c.n > 16 else 15.0
    bx0, bx1 = x0 + w * 0.09, x1 - w * 0.09
    br = max(1.0, w * 0.08)
    body = U(sd_poly(c, [(x0, my), (x1, my), (bx1, yb - br), (bx0, yb - br)]),
             sd_rect(c, bx0, yb - 2 * br, bx1, yb, (0, 0, br, br)))
    mouth = sd_ellipse(c, cx, my, w / 2.0, mry)
    if c.n >= 32:
        shadow(c, U(body, mouth), 0, lw, lw * 1.2, 0.25)
    # inside back
    c.fill(mouth, vgrad(c, my - mry, my + mry, [(0, C('#5C7590', 0.9)), (1, C('#A9BED2', 0.85))]))
    if full:
        papers(c, cx, my, w, mry, yb)
    front = D(body, mouth)
    shape(c, front, hgrad(c, x0, x1, [(0, C('#8AA6C2', 0.88)), (0.22, C('#DDEAF5', 0.66)),
                                      (0.40, C('#F4F9FD', 0.60)), (0.7, C('#C2D5E6', 0.62)),
                                      (1, C('#7A97B5', 0.90))]),
          line=C('#3F5974'))
    # ribs
    if c.n >= 24:
        k = 5 if c.n >= 48 else 3
        for i in range(k):
            t = (i + 1) / (k + 1.0)
            tx = x0 + t * w
            bxx = bx0 + t * (bx1 - bx0)
            rib = sd_seg(c, tx, my, bxx, yb - br * 0.6, lw)
            c.fill(rib, C('#FFFFFF', 0.40), clip=front + lw)
            rib2 = sd_seg(c, tx + lw, my, bxx + lw, yb - br * 0.6, lw * 0.8)
            c.fill(rib2, C('#3F5974', 0.22), clip=front + lw)
    # rim
    rimw = max(1.0, w * 0.07)
    rim = band(mouth, rimw)
    shape(c, rim, vgrad(c, my - mry, my + mry, [(0, C('#F4F8FC')), (1, C('#B9CBDC'))]),
          line=C('#3F5974'), lw=lw * 0.8 if c.n <= 24 else lw)
    # gloss streak on the left
    if c.n >= 24:
        gs = sd_poly(c, [(x0 + w * 0.16, my + mry + 1), (x0 + w * 0.27, my + mry + 1),
                         (bx0 + w * 0.20, yb - br), (bx0 + w * 0.11, yb - br)])
        c.fill(gs, vgrad(c, my, yb, [(0, C('#FFFFFF', 0.55)), (1, C('#FFFFFF', 0.08))]),
               clip=front + lw)


def papers(c, cx, my, w, mry, yb):
    lw = c.lw
    pl = C('#7F8791')
    s1 = sd_rect(c, cx - w * 0.36, my - w * 0.30, cx - w * 0.02, my + w * 0.30, 0, ang=-14)
    shape(c, s1, vgrad(c, my - w * 0.3, my, [(0, C('#FFFFFF')), (1, C('#E2E6EA'))]), line=pl)
    if c.n >= 32:
        for k in range(3):
            yy = my - w * 0.18 + k * w * 0.09
            l = sd_rect(c, cx - w * 0.30, yy, cx - w * 0.10, yy + lw, 0, ang=-14)
            c.fill(l, C('#A7AFB9'), clip=s1 + lw)
    s2 = sd_rect(c, cx + w * 0.02, my - w * 0.24, cx + w * 0.34, my + w * 0.30, 0, ang=12)
    shape(c, s2, vgrad(c, my - w * 0.24, my, [(0, C('#FBFCFD')), (1, C('#DDE2E7'))]), line=pl)
    # crumpled ball
    br = w * 0.17
    bcx, bcy = cx - w * 0.04, my - w * 0.06
    pts = []
    for i in range(11):
        a = i * 2 * math.pi / 11
        rr = br * (1.0 if i % 2 == 0 else 0.84)
        pts.append((bcx + rr * math.cos(a), bcy + rr * math.sin(a)))
    ball = sd_poly(c, pts)
    shape(c, ball, rad(c, bcx - br * 0.4, bcy - br * 0.4, br * 1.6, br * 1.6,
                       [(0, C('#FFFFFF')), (1, C('#C8CED6'))]), line=pl)
    if c.n >= 48:
        for i in range(0, 11, 3):
            a = i * 2 * math.pi / 11
            c.fill(sd_seg(c, bcx, bcy, bcx + br * 0.7 * math.cos(a), bcy + br * 0.7 * math.sin(a),
                          lw * 0.8), C('#9AA3AD', 0.6), clip=ball)


def ic_recyclebinfull(c):
    ic_recyclebin(c, True)


def book(c, x0, y0, x1, y1, c0, c1, line):
    h = y1 - y0
    lw = c.lw
    r = max(0.8, h * 0.12)
    b = sd_rect(c, x0, y0, x1, y1, r)
    shape(c, b, vgrad(c, y0, y1, [(0, c0), (1, c1)]), line=line,
          hi=C('#FFFFFF', 0.45) if c.n >= 32 else None)
    # page block at the right end
    pw = max(1.0, round((x1 - x0) * 0.07))
    pb = sd_rect(c, x1 - pw - lw, y0 + lw + max(0, round(h * 0.12)), x1 - lw,
                 y1 - lw - max(0, round(h * 0.12)))
    c.fill(pb, C('#F4F1E6'))
    # bands on the spine
    if c.n >= 24:
        bw = max(1.0, round((x1 - x0) * 0.05))
        for bx in (x0 + round((x1 - x0) * 0.12), x1 - pw - round((x1 - x0) * 0.16)):
            c.fill(sd_rect(c, bx, y0 + lw, bx + bw, y1 - lw), C('#F8DC7A', 0.95))
    if c.n >= 48:
        lx0 = x0 + (x1 - x0) * 0.36
        lx1 = x0 + (x1 - x0) * 0.66
        c.fill(sd_rect(c, lx0, y0 + h * 0.32, lx1, y1 - h * 0.32, 1), C('#FFFFFF', 0.8))
    gl = sd_rect(c, x0, y0, x1, y0 + h * 0.45)
    c.fill(I(b + lw, gl), topfade(c, y0, y0 + h * 0.45, 0.35, 0.05))


def ic_libraries(c):
    if c.n == 16:
        ys = [(10.0, 14.0), (6.0, 10.0), (2.0, 6.0)]
        xs = [(1.0, 15.0), (2.0, 14.0), (1.0, 13.0)]
    else:
        ys = [(c.q(0.70), c.q(0.96)), (c.q(0.44), c.q(0.70)), (c.q(0.18), c.q(0.44))]
        xs = [(c.q(0.0), c.q(1.0)), (c.q(0.07), c.q(0.95)), (c.q(0.02), c.q(0.86))]
    cols = [(C('#7DB9F5'), C('#1E56B5'), C('#123A7E')),
            (C('#9BDB74'), C('#2E8A22'), C('#1D5E14')),
            (C('#F49A74'), C('#C7432F'), C('#842616'))]
    if c.n >= 32:
        allb = U(*[sd_rect(c, xs[i][0], ys[i][0], xs[i][1], ys[i][1]) for i in range(3)])
        shadow(c, allb, 0, c.lw, c.lw, 0.25)
    for i in range(3):
        book(c, xs[i][0], ys[i][0], xs[i][1], ys[i][1], *cols[i])


def star_pts(cx, cy, R, ri=0.47):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        r = R if i % 2 == 0 else R * ri
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def ic_favorites(c):
    cx = c.n / 2.0
    R = c.u * 0.52
    cy = c.n / 2.0 + R * 0.10
    if c.n == 16:
        R = 7.6
        cy = 8.6
    s = sd_poly(c, star_pts(cx, cy, R))
    s = s - (0.25 if c.n <= 24 else c.n * 0.012)
    if c.n >= 32:
        shadow(c, s, 0, c.lw, c.lw, 0.3)
    shape(c, s, rad(c, cx - R * 0.15, cy - R * 0.35, R * 1.3, R * 1.3,
                    [(0, C('#FFF7C2')), (0.35, C('#FFD95A')), (0.75, C('#F2B42A')),
                     (1, C('#D48E16'))]),
          line=C('#A86C0C'), hi=C('#FFFBE0', 0.7) if c.n >= 32 else None)
    if c.n >= 24:
        gl = sd_halfplane(c, cx, cy - R * 0.05, 0.25, 1.0)
        c.fill(I(s + c.lw * 1.5, gl), topfade(c, cy - R, cy, 0.55, 0.12))


def sphere(c, cx, cy, r, grid=True):
    lw = c.lw
    s = sd_circle(c, cx, cy, r)
    shape(c, s, rad(c, cx - r * 0.35, cy - r * 0.40, r * 1.55, r * 1.55,
                    [(0, C('#D2F0FF')), (0.3, C('#6AB8F7')), (0.7, C('#2F7BD8')),
                     (1, C('#16449A'))]),
          line=C('#123C80'))
    if grid:
        gw = max(0.7, lw * 0.9 if c.n < 48 else lw)
        inner = s + lw
        gl = [band(sd_ellipse(c, cx, cy, r * 0.45, r), gw), band(sd_rect(c, cx, cy - r, cx, cy + r), gw),
              band(sd_rect(c, cx - r, cy, cx + r, cy), gw)]
        if r >= 10:
            gl.append(band(sd_ellipse(c, cx, cy, r * 0.82, r), gw))
            gl.append(band(sd_rect(c, cx - r, cy - r * 0.5, cx + r, cy - r * 0.5), gw))
            gl.append(band(sd_rect(c, cx - r, cy + r * 0.5, cx + r, cy + r * 0.5), gw))
        c.fill(U(*gl), C('#E8F6FF', 0.42), clip=inner)
        # continents-ish green patches
        if r >= 6:
            land = U(sd_ellipse(c, cx - r * 0.30, cy - r * 0.15, r * 0.30, r * 0.42),
                     sd_ellipse(c, cx + r * 0.38, cy + r * 0.28, r * 0.28, r * 0.30))
            c.fill(land, C('#6CCB4A', 0.75), clip=inner)
    gl = sd_ellipse(c, cx, cy - r * 0.45, r * 0.72, r * 0.46)
    c.fill(I(gl, s + lw), topfade(c, cy - r, cy, 0.75, 0.05))
    return s


def ic_network(c):
    lw = c.lw
    if c.n <= 24:
        if c.n == 16:
            sphere(c, 6.5, 6.5, 5.5)
            monitor(c, 7.0, 7.0, 15.0, 15.0)
        else:
            sphere(c, 9.5, 9.5, 8.5)
            monitor(c, 11.0, 10.0, 23.0, 23.0)
        return
    r = c.u * 0.33
    cx, cy = c.n / 2.0, c.p(0.34)
    sphere(c, cx, cy, r)
    mw = round(c.u * 0.42)
    # cables
    cab = U(sd_lines(c, [(c.p(0.21), c.p(0.75)), (c.p(0.21), c.p(0.68)), (cx, c.p(0.68)),
                         (cx, cy + r)], max(1.0, lw * 1.5)),
            sd_lines(c, [(c.p(0.79), c.p(0.75)), (c.p(0.79), c.p(0.68)), (cx, c.p(0.68))],
                     max(1.0, lw * 1.5)))
    shape(c, cab - lw * 0.5, C('#6E7884'), line=C('#2B3138'), lw=lw * 0.75)
    monitor(c, c.q(0.0), c.q(0.56), c.q(0.0) + mw, c.q(1.0))
    monitor(c, c.q(1.0) - mw, c.q(0.56), c.q(1.0), c.q(1.0))


def ic_drive(c):
    lw = c.lw
    x0, x1 = c.q(0.0), c.q(1.0)
    if c.n == 16:
        x0, x1 = 1.0, 15.0
        ty, fy, by = 4.0, 7.0, 13.0
    else:
        ty, fy, by = c.q(0.24), c.q(0.42), c.q(0.84)
    w = x1 - x0
    ins = round(w * 0.08)
    r = max(1.0, round(w * 0.05))
    top = sd_rpoly(c, [(x0 + ins, ty), (x1 - ins, ty), (x1, fy + r), (x0, fy + r)],
                   min(r, 1.0))
    frontb = sd_rect(c, x0, fy, x1, by, (0, 0, r, r))
    body = U(top, frontb)
    if c.n >= 32:
        shadow(c, body, 0, lw * 1.2, lw * 1.2, 0.3)
    shape(c, top, vgrad(c, ty, fy, [(0, C('#FCFDFE')), (1, C('#D3DAE1'))]), line=C('#5B646E'))
    shape(c, frontb, vgrad(c, fy, by, [(0, C('#E8ECF0')), (0.45, C('#C4CCD4')),
                                      (0.5, C('#B3BCC6')), (1, C('#C9D1D9'))]),
          line=C('#4E5762'), hi=C('#FFFFFF', 0.85) if c.n >= 32 else None)
    # edge line between top and front
    c.fill(sd_rect(c, x0 + lw, fy, x1 - lw, fy + lw), C('#FFFFFF', 0.9))
    fh = by - fy
    sy0 = fy + round(fh * 0.40)
    sy1 = sy0 + max(1.0, round(fh * 0.20))
    slot = sd_rect(c, x0 + round(w * 0.10), sy0, x0 + round(w * 0.62), sy1, 0)
    c.fill(slot, vgrad(c, sy0, sy1, [(0, C('#3A4048')), (1, C('#6C7580'))]))
    c.fill(sd_rect(c, x0 + round(w * 0.10), sy1, x0 + round(w * 0.62), sy1 + lw),
           C('#FFFFFF', 0.7))
    lr = max(1.0, w * 0.055)
    lx, ly = x1 - round(w * 0.16), (sy0 + sy1) / 2.0
    if c.n == 16:
        lx, ly, lr = 12.0, 10.0, 1.1
    if c.n >= 32:
        glow(c, sd_circle(c, lx, ly, lr), lr * 0.9, '#5CFF4A', 0.6)
    c.fill(sd_circle(c, lx, ly, lr), rad(c, lx - lr * 0.3, ly - lr * 0.3, lr * 1.4, lr * 1.4,
                                         [(0, C('#E6FFD8')), (0.4, C('#5CEB3C')),
                                          (1, C('#1F8A14'))]))


def ic_filegeneric(c):
    page(c, *page_box(c))


def _page_inner(c):
    x0, y0, x1, y1 = page_box(c)
    f = max(3, round((x1 - x0) * 0.30))
    lw = c.lw
    pad = max(1, round((x1 - x0) * 0.12))
    return x0, y0, x1, y1, f, lw, pad


def ic_filetext(c):
    x0, y0, x1, y1, f, lw, pad = _page_inner(c)
    page(c, x0, y0, x1, y1, f)
    ty0 = y0 + lw + max(1, round(f * 0.55)) if c.n > 16 else 4.0
    text_lines(c, x0 + lw + pad, ty0 + (f if c.n > 24 else 0) * 0.5, x1 - lw - pad,
               y1 - lw - pad, lens=(0.62 if c.n > 24 else 0.6, 1.0, 0.85, 1.0, 0.7, 1.0, 0.92, 0.5))


def ic_filecode(c):
    x0, y0, x1, y1, f, lw, pad = _page_inner(c)
    page(c, x0, y0, x1, y1, f)
    cols = [C('#2F6FD0'), C('#2E9A3A'), C('#9A4BC4'), C('#2E9A3A'), C('#E07A1F'),
            C('#2F6FD0'), C('#C7432F'), C('#2F6FD0')]
    ty0 = y0 + lw + max(1, round(f * 0.55)) if c.n > 16 else 4.0
    text_lines(c, x0 + lw + pad, ty0 + (f if c.n > 24 else 0) * 0.5, x1 - lw - pad,
               y1 - lw - pad, colors=cols, indents=(0, 1, 1, 2, 2, 1, 0, 1),
               lens=(0.55, 0.8, 0.6, 0.9, 0.7, 0.5, 0.4, 0.75))


def ic_fileimage(c):
    x0, y0, x1, y1, f, lw, pad = _page_inner(c)
    page(c, x0, y0, x1, y1, f)
    if c.n == 16:
        landscape(c, 3.0, 6.0, 13.0, 13.0, border=0, line=C('#5C6672'))
        return
    w = x1 - x0
    ix0, ix1 = x0 + lw + pad * 0.5, x1 - lw - pad * 0.5
    ih = round((ix1 - ix0) * 0.78)
    iy1 = y1 - lw - pad
    landscape(c, round(ix0), iy1 - ih, round(ix1), iy1, border=0 if c.n <= 32 else 1,
              line=C('#6A7480'))


def ic_filebin(c):
    x0, y0, x1, y1, f, lw, pad = _page_inner(c)
    page(c, x0, y0, x1, y1, f)
    w = x1 - x0
    cx = (x0 + x1) / 2.0
    cy = y0 + (y1 - y0) * 0.60
    R = w * 0.36
    if c.n == 16:
        cx, cy, R = 8.0, 9.5, 4.3
    gear(c, cx, cy, R, 8 if c.n >= 32 else 6,
         lin(c, cx - R, cy - R, cx + R, cy + R, [(0, C('#E4E9EE')), (0.5, C('#9AA6B3')),
                                                 (1, C('#5D6976'))]),
         C('#3D4652'), hole=0.36)


def ic_terminal(c):
    lw = c.lw
    if c.n == 16:
        x0, y0, x1, y1 = 1.0, 2.0, 15.0, 14.0
        th = 3.0
    else:
        x0, y0, x1, y1 = c.q(0.0), c.q(0.06), c.q(1.0), c.q(0.94)
        th = max(4.0, round(c.u * 0.17))
    r = max(1.0, round((x1 - x0) * 0.06))
    win = sd_rect(c, x0, y0, x1, y1, r)
    if c.n >= 32:
        shadow(c, win, 0, lw, lw, 0.3)
    shape(c, win, C('#1A2A40'))
    title = I(win + lw, sd_rect(c, x0, y0, x1, y0 + th))
    c.fill(title, vgrad(c, y0, y0 + th, [(0, C('#9DCBF8')), (0.5, C('#5BA3F0')),
                                         (0.5, C('#2F7BD8')), (1, C('#3E8BE4'))]))
    body = I(win + lw, sd_rect(c, x0, y0 + th, x1, y1))
    c.fill(body, vgrad(c, y0 + th, y1, [(0, C('#20262D')), (1, C('#050709'))]))
    if c.n >= 32:
        # title buttons
        bs = max(1.5, th * 0.32)
        for k in range(3):
            bx = x1 - lw - th * 0.55 - k * bs * 2.2
            c.fill(sd_circle(c, bx, y0 + th * 0.5 + lw * 0.3, bs * 0.7),
                   C('#E8F3FF', 0.85) if k else C('#FF8A70'))
        c.fill(sd_rect(c, x0 + lw, y0 + th - lw, x1 - lw, y0 + th), C('#0E1E33'))
    green = C('#5BF05B')
    if c.n == 16:
        c.fill(sd_lines(c, [(3.5, 7.5), (5.5, 9.5), (3.5, 11.5)], 1.15), green)
        c.fill(sd_rect(c, 7, 11, 11, 12), green)
        return
    bh = y1 - y0 - th
    s = (x1 - x0) * 0.14
    px = x0 + lw + (x1 - x0) * 0.12
    py = y0 + th + bh * 0.42
    gw = max(1.2, (x1 - x0) * 0.065)
    if c.n >= 32:
        glow(c, sd_lines(c, [(px, py - s), (px + s, py), (px, py + s)], gw), gw, '#3BFF3B', 0.35)
    c.fill(sd_lines(c, [(px, py - s), (px + s, py), (px, py + s)], gw), green)
    ux0 = round(px + s * 1.6)
    uy = round(py + s * 0.55)
    c.fill(sd_rect(c, ux0, uy, ux0 + round(s * 1.5), uy + max(1, round(gw))), green)
    if c.n >= 48:
        # dim text above
        for k, ln in enumerate((0.5, 0.32)):
            yy = round(y0 + th + bh * 0.12 + k * gw * 2.2)
            c.fill(sd_rect(c, px, yy, px + (x1 - x0) * ln, yy + max(1, round(gw * 0.6))),
                   C('#9AA5B1', 0.75))


def pen(c, x0, y0, L, W, ang):
    """Pen whose tip is at (x0, y0), pointing down-left, rotated by ang."""
    lw = c.lw
    tipl = W * 1.5
    loc = [(0, 0), (tipl, -W / 2), (L, -W / 2), (L, W / 2), (tipl, W / 2)]
    pts = rot([(x0 + x, y0 + y) for x, y in loc], x0, y0, ang)
    body = sd_poly(c, pts)
    if c.n >= 32:
        shadow(c, body, lw * 0.5, lw, lw, 0.3)
    a = math.radians(ang)
    nx, ny = -math.sin(a), math.cos(a)
    mx, my = x0 + math.cos(a) * L / 2, y0 + math.sin(a) * L / 2
    shape(c, body, lin(c, mx - nx * W / 2, my - ny * W / 2, mx + nx * W / 2, my + ny * W / 2,
                       [(0, C('#A5D2FA')), (0.45, C('#3F8EE6')), (1, C('#1A4E9C'))]),
          line=C('#0F3570'))
    tip = sd_poly(c, rot([(x0 + x, y0 + y) for x, y in
                          [(0, 0), (tipl, -W / 2), (tipl, W / 2)]], x0, y0, ang))
    shape(c, tip, C('#EAD7B0'), line=C('#5A4A30'))
    nib = sd_poly(c, rot([(x0 + x, y0 + y) for x, y in
                          [(-0.2, 0), (tipl * 0.45, -W * 0.18), (tipl * 0.45, W * 0.18)]],
                         x0, y0, ang))
    c.fill(nib, C('#1C2A3A'))
    if c.n >= 32:
        cap = sd_poly(c, rot([(x0 + x, y0 + y) for x, y in
                              [(L * 0.80, -W / 2), (L, -W / 2), (L, W / 2), (L * 0.80, W / 2)]],
                             x0, y0, ang))
        shape(c, cap, lin(c, mx - nx * W / 2, my - ny * W / 2, mx + nx * W / 2, my + ny * W / 2,
                          [(0, C('#F4F6F8')), (0.5, C('#B8C0C9')), (1, C('#7C8692'))]),
              line=C('#3D4652'))


def ic_notepad(c):
    lw = c.lw
    if c.n == 16:
        x0, y0, x1, y1 = 2.0, 1.0, 12.0, 15.0
        bh = 3.0
    else:
        x0, y0, x1, y1 = c.q(0.06), c.q(0.0), c.q(0.80), c.q(1.0)
        bh = max(3.0, round(c.u * 0.14))
    pad = sd_rect(c, x0, y0, x1, y1, max(0.5, c.n * 0.02))
    if c.n >= 32:
        shadow(c, pad, lw * 0.5, lw, lw, 0.3)
    shape(c, pad, vgrad(c, y0, y1, [(0, C('#FFFFFF')), (1, C('#E8ECF0'))]),
          line=C('#7E8792'))
    # ruled lines
    step = 2 if c.n <= 24 else (3 if c.n <= 48 else (4 if c.n <= 64 else 6))
    yy = y0 + bh + step
    while yy < y1 - lw - 1:
        c.fill(sd_rect(c, x0 + lw + (1 if c.n > 16 else 1), yy, x1 - lw - 1, yy + (1 if c.n < 96 else 2)),
               C('#9CC3EA'))
        yy += step
    if c.n >= 32:
        mx = x0 + round((x1 - x0) * 0.16)
        c.fill(sd_rect(c, mx, y0 + bh, mx + lw, y1 - lw), C('#E8A0A0'))
    # binding
    bd = sd_rect(c, x0, y0, x1, y0 + bh, (max(0.5, c.n * 0.02),) * 2 + (0, 0))
    shape(c, bd, vgrad(c, y0, y0 + bh, [(0, C('#7CB7F2')), (1, C('#2B6CC4'))]),
          line=C('#164A8F'))
    if c.n >= 32:
        k = 5 if c.n >= 48 else 4
        for i in range(k):
            rx = x0 + (x1 - x0) * (i + 0.7) / (k + 0.4)
            ring = sd_rect(c, rx - lw, y0 - lw * 0.0 + bh * 0.25, rx + lw, y0 + bh + lw * 2, lw)
            shape(c, ring, C('#DDE3EA'), line=C('#4D5560'), lw=lw * 0.7)
    # pen
    if c.n == 16:
        pen(c, 7.2, 12.6, 9.5, 2.6, -48)
    else:
        pen(c, c.p(0.42), c.p(0.86), c.u * 0.68, max(2.6, c.u * 0.14), -50)


def ic_explorer(c):
    if c.n == 16:
        folder(c, 4.0, 1.0, 15.0, 10.0)
        folder(c, 1.0, 5.0, 13.0, 15.0)
        return
    folder(c, c.q(0.20), c.q(0.02), c.q(1.0), c.q(0.66))
    folder(c, c.q(0.0), c.q(0.30), c.q(0.86), c.q(0.98))


def ic_imageviewer(c):
    lw = c.lw
    if c.n == 16:
        landscape(c, 1.0, 3.0, 15.0, 13.0, border=1, line=C('#5C6672'))
        return
    if c.n >= 32:
        bx0, by0, bx1, by1 = c.p(0.10), c.p(0.04), c.p(0.98), c.p(0.72)
        back = sd_rect(c, bx0, by0, bx1, by1, 0, ang=8)
        shadow(c, back, 0, lw, lw, 0.25)
        shape(c, back, C('#F3F5F7'), line=C('#7D8794'))
        c.fill(sd_rect(c, bx0 + (bx1 - bx0) * 0.1, by0 + (by1 - by0) * 0.12,
                       bx1 - (bx1 - bx0) * 0.1, by1 - (by1 - by0) * 0.12, 0, ang=8),
               C('#C9D3DE'))
        x0, y0, x1, y1 = c.q(0.0), c.q(0.30), c.q(0.86), c.q(0.96)
    else:
        x0, y0, x1, y1 = c.q(0.0), c.q(0.14), c.q(1.0), c.q(0.86)
    fr = sd_rect(c, x0, y0, x1, y1)
    if c.n >= 32:
        shadow(c, fr, 0, lw, lw, 0.35)
    landscape(c, x0, y0, x1, y1, line=C('#5C6672'))


def ic_settings(c):
    cx = cy = c.n / 2.0
    R = c.u * 0.5
    if c.n == 16:
        R = 7.2
    fill = lin(c, cx - R, cy - R, cx + R, cy + R,
               [(0, C('#D6EBFF')), (0.35, C('#7DB8F2')), (0.7, C('#2F7BD8')), (1, C('#1A4E9C'))])
    if c.n >= 32:
        tmp = sd_circle(c, cx, cy, R * 0.9)
        shadow(c, tmp, 0, c.lw, c.lw * 1.2, 0.3)
    g = gear(c, cx, cy, R, 8 if c.n >= 24 else 7, fill, C('#123C80'), hole=0.30)
    if c.n >= 24:
        ring = D(sd_circle(c, cx, cy, R * 0.52), sd_circle(c, cx, cy, R * 0.30))
        shape(c, ring, lin(c, cx - R * 0.5, cy - R * 0.5, cx + R * 0.5, cy + R * 0.5,
                           [(0, C('#1E56B5')), (1, C('#BFE0FF'))]), line=C('#123C80'))
    if c.n >= 32:
        gl = sd_halfplane(c, cx, cy - R * 0.1, 0.35, 1.0)
        c.fill(I(g + c.lw, gl), topfade(c, cy - R, cy, 0.5, 0.08))


def power_symbol(c, cx, cy, r, w):
    arc = sd_arc(c, cx, cy, r, w, -55, 235)
    bar = sd_seg(c, cx, cy - r * 1.22, cx, cy - r * 0.25, w)
    return U(arc, bar)


def ic_power(c):
    lw = c.lw
    cx = cy = c.n / 2.0
    R = c.u / 2.0
    if c.n == 16:
        R = 7.0
    disc = sd_circle(c, cx, cy, R)
    if c.n >= 32:
        shadow(c, disc, 0, lw, lw * 1.2, 0.35)
    shape(c, disc, rad(c, cx, cy + R * 0.55, R * 1.5, R * 1.5,
                       [(0, C('#FF8A6A')), (0.45, C('#D9452E')), (0.85, C('#A8281A')),
                        (1, C('#8A1E12'))]),
          line=C('#6A140C'), hi=C('#FFB09A', 0.6) if c.n >= 32 else None)
    if c.n >= 24:
        c.fill(I(disc + lw, sd_ellipse(c, cx, cy + R * 0.7, R * 0.8, R * 0.45)),
               C('#FFB070', 0.35))
    sr = R * 0.46
    sw = max(1.4, R * 0.17)
    if c.n == 16:
        sr, sw = 3.4, 1.5
    sym = power_symbol(c, cx, cy + R * 0.06, sr, sw)
    c.fill(sym - lw * 0.5, C('#5A0E06', 0.5))
    c.fill(sym, vgrad(c, cy - sr, cy + sr, [(0, C('#FFFFFF')), (1, C('#FFE2DA'))]))
    gl = sd_ellipse(c, cx, cy - R * 0.48, R * 0.74, R * 0.46)
    c.fill(I(gl, disc + lw), topfade(c, cy - R, cy, 0.75, 0.08))


def ic_search(c):
    lw = c.lw
    if c.n == 16:
        cx, cy, R, tw = 6.5, 6.5, 5.0, 1.6
        h0, h1, hw = (10.0, 10.0), (14.3, 14.3), 3.0
    else:
        R = c.u * 0.32
        cx = cy = c.p(0.38)
        tw = max(2.0, c.u * 0.09)
        h0 = (cx + R * 0.80, cy + R * 0.80)
        h1 = (c.p(0.95), c.p(0.95))
        hw = max(3.0, c.u * 0.16)
    handle = sd_seg(c, h0[0], h0[1], h1[0], h1[1], hw)
    ring_o = sd_circle(c, cx, cy, R + tw / 2.0)
    if c.n >= 32:
        shadow(c, U(handle, ring_o), lw * 0.5, lw, lw * 1.2, 0.3)
    a = math.radians(45)
    nx, ny = -math.sin(a), math.cos(a)
    mx, my = (h0[0] + h1[0]) / 2.0, (h0[1] + h1[1]) / 2.0
    shape(c, handle, lin(c, mx - nx * hw / 2, my - ny * hw / 2, mx + nx * hw / 2, my + ny * hw / 2,
                         [(0, C('#7C8694')), (0.4, C('#3A424D')), (1, C('#14181D'))]),
          line=C('#0A0C0F'))
    # lens
    lens = sd_circle(c, cx, cy, R - tw / 2.0 + 0.3)
    c.fill(lens, rad(c, cx - R * 0.3, cy - R * 0.3, R * 1.3, R * 1.3,
                     [(0, C('#F2FAFF', 0.75)), (0.6, C('#9FCBF0', 0.55)), (1, C('#5B95D0', 0.7))]))
    ring = band(sd_circle(c, cx, cy, R), tw)
    shape(c, ring, lin(c, cx - R, cy - R, cx + R, cy + R,
                       [(0, C('#F4F7FA')), (0.45, C('#A9B4C0')), (1, C('#56616E'))]),
          line=C('#38414B'), lw=lw)
    if c.n >= 24:
        hl = sd_arc(c, cx, cy, R * 0.62, max(0.9, R * 0.14), 190, 260)
        c.fill(hl, C('#FFFFFF', 0.85))


def ic_anokoslogo(c):
    if c.n >= 48:
        m = c.m
        k = c.n - 2 * m
        a = logo_image(k)
        img = np.zeros((c.n, c.n, 4))
        img[m:m + k, m:m + k] = a
        return img
    cx = cy = c.n / 2.0
    R = c.u / 2.0 + (0.0 if c.n > 16 else 0.0)
    disc = sd_circle(c, cx, cy, R)
    shape(c, disc, rad(c, cx, cy - R * 0.2, R * 1.2, R * 1.2,
                       [(0, C('#6CB6F4')), (0.6, C('#2F7BD8')), (1, C('#16449A'))]),
          line=C('#0F3470'))
    E = R * 1.75
    sw, sc, bd = emblem_parts(c, cx - R * 0.02, cy + R * 0.04, E, minw=0.85,
                              birds=c.n >= 32)
    c.fill(sw, vgrad(c, cy - R, cy + R, [(0, C('#FFFFFF')), (1, C('#C9D6E4'))]))
    c.fill(sc, vgrad(c, cy - R * 0.5, cy + R * 0.3, [(0, C('#FFE47A')), (1, C('#E9A71E'))]))
    if bd is not None:
        c.fill(bd, C('#FFFFFF'))
    gl = sd_ellipse(c, cx, cy - R * 0.5, R * 0.75, R * 0.42)
    c.fill(I(gl, disc + c.lw), topfade(c, cy - R, cy - R * 0.1, 0.55, 0.05))
    return None


# --- tray glyphs -----------------------------------------------------------

TRAY_FILL = [(0, C('#FFFFFF')), (1, C('#DDE7F2'))]
TRAY_LINE = C('#0E1824', 0.85)


def tray(c, sd):
    ow = 1.0 if c.n <= 32 else 1.5
    c.fill(sd - ow, TRAY_LINE)
    c.fill(sd, vgrad(c, 0, c.n, TRAY_FILL))


def ic_trayspeaker(c):
    n = c.n
    k = n / 16.0
    if n == 16:
        body = sd_rect(c, 2, 6, 4, 10)
        cone = sd_poly(c, [(4, 6), (7, 3), (7, 13), (4, 10)])
        waves = U(sd_arc(c, 7.0, 8.0, 3.4, 1.2, -42, 42), sd_arc(c, 7.0, 8.0, 6.2, 1.2, -45, 45))
    else:
        body = sd_rect(c, 2 * k, 6 * k, 4.4 * k, 10 * k)
        cone = sd_poly(c, [(4.4 * k - 0.01, 6 * k), (7.4 * k, 3 * k), (7.4 * k, 13 * k),
                           (4.4 * k - 0.01, 10 * k)])
        ww = 1.25 * k * (0.85 if n >= 32 else 1.0)
        waves = U(sd_arc(c, 7.4 * k, 8 * k, 3.2 * k, ww, -42, 42),
                  sd_arc(c, 7.4 * k, 8 * k, 5.9 * k, ww, -46, 46))
    tray(c, U(body, cone, waves))


def ic_traynetwork(c):
    n = c.n
    k = n / 16.0
    bars = []
    nb = 4 if n <= 16 else 5
    if n == 16:
        for i in range(4):
            x = 2 + i * 3
            bars.append(sd_rect(c, x, 14 - (3 + i * 3), x + 2, 14))
    else:
        bw = (n - 2 * k * 1.5) / (nb * 1.5 - 0.5)
        for i in range(nb):
            x = 1.5 * k + i * bw * 1.5
            h = (n - 3 * k) * (i + 1) / nb
            bars.append(sd_rect(c, round(x), round(n - 1.5 * k - h), round(x + bw),
                                round(n - 1.5 * k), min(1.0, k * 0.4)))
    tray(c, U(*bars))


def ic_traybattery(c):
    n = c.n
    k = n / 16.0
    if n == 16:
        outer = sd_rect(c, 1, 4, 13, 11)
        inner = sd_rect(c, 2, 5, 12, 10)
        nub = sd_rect(c, 13, 6, 14.5, 9)
        level = sd_rect(c, 3, 6, 10, 9)
        plug_body = sd_rect(c, 9, 12, 13, 15)
        prongs = U(sd_rect(c, 10, 10.5, 11, 12), sd_rect(c, 12, 10.5, 13, 12))
        cord = sd_rect(c, 10.5, 15, 11.5, 16)
    else:
        outer = sd_rect(c, 1 * k, 3.6 * k, 13 * k, 10.6 * k, k * 0.8)
        th = max(1.0, round(k * 1.0))
        inner = sd_rect(c, 1 * k + th, 3.6 * k + th, 13 * k - th, 10.6 * k - th, k * 0.4)
        nub = sd_rect(c, 13 * k - 0.01, 5.6 * k, 14.6 * k, 8.6 * k, (0, k * 0.5, k * 0.5, 0))
        level = sd_rect(c, 1 * k + th + k * 0.8, 3.6 * k + th + k * 0.8, 10.2 * k,
                        10.6 * k - th - k * 0.8)
        plug_body = sd_rect(c, 8.6 * k, 12 * k, 13.4 * k, 14.6 * k, k * 0.6)
        prongs = U(sd_rect(c, 9.6 * k, 10.4 * k, 10.6 * k, 12.2 * k),
                   sd_rect(c, 11.4 * k, 10.4 * k, 12.4 * k, 12.2 * k))
        cord = sd_rect(c, 10.4 * k, 14.4 * k, 11.6 * k, 16 * k)
    batt = U(D(outer, inner), nub, level)
    plug = U(plug_body, prongs, cord)
    ow = 1.0 if n <= 32 else 1.5
    c.fill(batt - ow, TRAY_LINE)
    c.fill(batt, vgrad(c, 0, n, TRAY_FILL))
    # knock a gap around the plug, then draw it
    c.erase(c.cov(plug - ow - 0.0))
    c.fill(plug - ow, TRAY_LINE)
    c.fill(plug, vgrad(c, 0, n, [(0, C('#FFFFFF')), (1, C('#E4ECF5'))]))


# --- Start orb --------------------------------------------------------------

def start_orb(c, state):
    n = c.n
    lw = 1.0 if n < 80 else 2.0
    g = max(2.0, round(n * 0.06))
    x0, y0, x1, y1 = g, g, n - g, n - g
    s = x1 - x0
    r = n * 0.22 * s / n
    body = sd_rect(c, x0, y0, x1, y1, r)
    if state == 'H':
        top, mid, bot = C('#7CC4FF'), C('#3C8FE6'), C('#1F5FC2')
        glow_c, glow_a = '#7FF2FF', 0.85
        bglow = C('#9BF4FF', 0.85)
        gl_a = (0.85, 0.22)
        line = C('#0F3B82')
    elif state == 'D':
        top, mid, bot = C('#3A7FCF'), C('#21579F'), C('#123A78')
        glow_c, glow_a = '#2A5CA8', 0.35
        bglow = C('#4FA6E8', 0.45)
        gl_a = (0.45, 0.10)
        line = C('#0A2556')
    else:
        top, mid, bot = C('#5FA8F0'), C('#2F78D6'), C('#1E56B5')
        glow_c, glow_a = '#5BB8FF', 0.55
        bglow = C('#7FD3FF', 0.60)
        gl_a = (0.75, 0.16)
        line = C('#0E2F6B')
    glow(c, body, g * 0.45, glow_c, glow_a)
    shape(c, body, vgrad(c, y0, y1, [(0, top), (0.5, mid), (1, bot)]), line=line, lw=lw)
    inner = body + lw
    # bottom glow
    c.fill(I(inner, sd_ellipse(c, n / 2.0, y1, s * 0.48, s * 0.42)),
           rad(c, n / 2.0, y1, s * 0.48, s * 0.42, [(0, bglow), (1, alpha(bglow, 0.0))]))
    # gloss band on the upper half
    gy1 = y0 + s * 0.50
    gr = sd_rect(c, x0 + lw * 1.5, y0 + lw * 1.5, x1 - lw * 1.5, gy1,
                 (r - lw, r - lw, s * 0.08, s * 0.08))
    c.fill(gr, vgrad(c, y0, gy1, [(0, C('#FFFFFF', gl_a[0])), (1, C('#FFFFFF', gl_a[1]))]))
    # inner highlight ring
    c.paint(c.cov(inner) * (1.0 - c.cov(inner + lw)), topfade(c, y0, y1, 0.55, 0.12))
    # logo
    E = n * 0.60
    fillc = vgrad(c, n * 0.2, n * 0.8, [(0, C('#FFFFFF')), (1, C('#E2EEFB' if state != 'D' else '#C9D9EC'))])
    emblem(c, n / 2.0 - E * 0.01, n / 2.0 + E * 0.02, E, fillc,
           shadow_a=0.55 if state != 'D' else 0.4, minw=0.9 if n < 64 else 1.0)


# --- Caption buttons --------------------------------------------------------

CAP_STYLE = {
    'glass': {
        'N': dict(stops=[(0, C('#F4F8FC', 0.86)), (0.48, C('#D3E0EE', 0.80)),
                         (0.5, C('#AFC3D9', 0.80)), (1, C('#CADCF0', 0.86))],
                  line=C('#2B4058', 0.85), hi=C('#FFFFFF', 0.55), bglow=None,
                  gl=C('#1A2838', 0.90), gf=C('#FFFFFF')),
        'H': dict(stops=[(0, C('#F6FBFF', 0.92)), (0.48, C('#C7E6FF', 0.88)),
                         (0.5, C('#86C4F4', 0.88)), (1, C('#A9DCFF', 0.92))],
                  line=C('#1F4F80', 0.90), hi=C('#FFFFFF', 0.65), bglow=C('#9BEBFF', 0.85),
                  gl=C('#123050', 0.90), gf=C('#FFFFFF')),
        'D': dict(stops=[(0, C('#A9C2DC', 0.92)), (0.48, C('#7E9EC0', 0.90)),
                         (0.5, C('#5A7FA6', 0.90)), (1, C('#7397BE', 0.92))],
                  line=C('#1A2F48', 0.92), hi=C('#FFFFFF', 0.25), bglow=C('#5FB0E8', 0.6),
                  gl=C('#0E1A28', 0.92), gf=C('#F2F6FA')),
        'I': dict(stops=[(0, C('#F6F8FA', 0.55)), (0.48, C('#E2E8EF', 0.50)),
                         (0.5, C('#CBD5E0', 0.50)), (1, C('#DCE4EC', 0.55))],
                  line=C('#5D6E82', 0.55), hi=C('#FFFFFF', 0.45), bglow=None,
                  gl=C('#4A5868', 0.55), gf=C('#F4F6F8', 0.90)),
    },
    'close': {
        'N': dict(stops=[(0, C('#F0A896', 0.92)), (0.48, C('#E06A4F', 0.90)),
                         (0.5, C('#C7432F', 0.90)), (1, C('#D9583E', 0.92))],
                  line=C('#5A1A10', 0.90), hi=C('#FFD0C4', 0.55), bglow=C('#F59A70', 0.7),
                  gl=C('#4A0E06', 0.85), gf=C('#FFFFFF')),
        'H': dict(stops=[(0, C('#FFB4A8', 0.95)), (0.48, C('#F06A62', 0.94)),
                         (0.5, C('#E04343', 0.94)), (1, C('#E85040', 0.95))],
                  line=C('#5E1010', 0.92), hi=C('#FFD8D0', 0.65), bglow=C('#FFB070', 0.95),
                  gl=C('#4A0606', 0.85), gf=C('#FFFFFF')),
        'D': dict(stops=[(0, C('#C86A5A', 0.95)), (0.48, C('#A93A28', 0.94)),
                         (0.5, C('#8E2616', 0.94)), (1, C('#A0331F', 0.95))],
                  line=C('#3E0A04', 0.94), hi=C('#FFB0A0', 0.25), bglow=C('#D8704A', 0.6),
                  gl=C('#300402', 0.88), gf=C('#F8EEEC')),
        'I': dict(stops=[(0, C('#F4E4E0', 0.58)), (0.48, C('#E8CCC6', 0.54)),
                         (0.5, C('#D8B2AA', 0.54)), (1, C('#E2C4BC', 0.58))],
                  line=C('#7A5A56', 0.55), hi=C('#FFFFFF', 0.45), bglow=None,
                  gl=C('#5A3C38', 0.55), gf=C('#FAF4F2', 0.90)),
    },
}


def cap_glyph(c, kind, s):
    W, H = c.w, c.h
    cx = W / 2.0
    if kind == 'Min':
        x0 = round(cx - 4.5 * s)
        return sd_rect(c, x0, 11 * s, x0 + 9 * s, 14 * s)
    if kind == 'Max':
        x0 = round(cx - 4.5 * s)
        y0 = 5 * s
        o = sd_rect(c, x0, y0, x0 + 9 * s, y0 + 9 * s)
        i = sd_rect(c, x0 + 2 * s, y0 + 3 * s, x0 + 7 * s, y0 + 7 * s)
        return D(o, i)
    if kind == 'Res':
        x0 = round(cx - 4.5 * s)
        y0 = 5 * s
        bo = sd_rect(c, x0 + 3 * s, y0, x0 + 10 * s, y0 + 6 * s)
        bi = sd_rect(c, x0 + 4 * s, y0 + 2 * s, x0 + 9 * s, y0 + 5 * s)
        fo = sd_rect(c, x0 - 1 * s, y0 + 3 * s, x0 + 6 * s, y0 + 10 * s)
        fi = sd_rect(c, x0, y0 + 5 * s, x0 + 5 * s, y0 + 9 * s)
        back = D(D(bo, bi), fo - 1.0 * s)
        return U(back, D(fo, fi))
    if kind == 'Close':
        cy = 9.5 * s
        dx, dy = 4.2 * s, 3.6 * s
        w = 2.6 * s
        return U(sd_seg(c, cx - dx, cy - dy, cx + dx, cy + dy, w),
                 sd_seg(c, cx - dx, cy + dy, cx + dx, cy - dy, w))
    raise ValueError(kind)


def caption_button(kind, s, state):
    W = (48 if kind == 'Close' else 28) * s
    H = 20 * s
    c = Cv(W, H, margin=0)
    lw = float(s)
    r = 4.0 * s
    radii = (0, 0, 0, 0)
    if kind == 'Min':
        radii = (0, 0, 0, r)
    elif kind == 'Close':
        radii = (0, 0, r, 0)
    # buttons without their own right border extend past the right edge
    xr = W if kind == 'Close' else W + lw
    body = sd_rect(c, 0, 0, xr, H, radii)
    st = CAP_STYLE['close' if kind == 'Close' else 'glass'][state]
    c.fill(body, st['line'])
    inner = body + lw
    c.fill(inner, vgrad(c, 0, H, st['stops']))
    if st['bglow'] is not None:
        c.fill(inner, rad(c, W / 2.0, H, W * 0.55, H * 0.55,
                          [(0, st['bglow']), (1, alpha(st['bglow'], 0.0))]))
    c.paint(c.cov(inner) * (1.0 - c.cov(inner + lw)), topfade(c, 0, H, st['hi'][3], st['hi'][3] * 0.35))
    gsd = cap_glyph(c, kind, s)
    c.fill(gsd - lw, st['gl'])
    c.fill(gsd, vgrad(c, 4 * s, 15 * s, [(0, st['gf']), (1, mix(st['gf'], C('#D8E2EE', st['gf'][3]), 0.6))]))
    return c


# --- Nav buttons -------------------------------------------------------------

def nav_button(kind, s, state):
    d = 26 * s
    c = Cv(d, d, margin=0)
    lw = float(s)
    cx = cy = d / 2.0
    R = d / 2.0 - 1.0 * s
    disc = sd_circle(c, cx, cy, R)
    if state == 'H':
        glow(c, disc, 0.9 * s, '#8FEFFF', 0.9)
        stops = [(0, C('#BDE4FF')), (0.45, C('#4FA2F0')), (0.5, C('#2A78DA')), (1, C('#3A9AF0'))]
        line, bgl, arrow, aline = C('#0E3A78'), C('#A8F4FF', 0.95), C('#FFFFFF'), C('#0A2A5A', 0.7)
    elif state == 'X':
        stops = [(0, C('#F2F4F6', 0.75)), (0.45, C('#D2D8DE', 0.70)), (0.5, C('#BCC4CC', 0.70)),
                 (1, C('#CCD3DA', 0.75))]
        line, bgl, arrow, aline = C('#7D8894', 0.6), None, C('#FFFFFF', 0.85), C('#8D98A4', 0.45)
    else:
        stops = [(0, C('#A2D0FA')), (0.45, C('#3C8CE4')), (0.5, C('#1E62C4')), (1, C('#2A7ED8'))]
        line, bgl, arrow, aline = C('#0F3470'), C('#7FD6FF', 0.75), C('#FFFFFF'), C('#0A2550', 0.7)
    shape(c, disc, vgrad(c, cy - R, cy + R, stops), line=line, lw=lw)
    if bgl is not None:
        c.fill(I(disc + lw, sd_ellipse(c, cx, cy + R, R * 0.8, R * 0.6)),
               rad(c, cx, cy + R, R * 0.8, R * 0.6, [(0, bgl), (1, alpha(bgl, 0.0))]))
    gl = sd_ellipse(c, cx, cy - R * 0.45, R * 0.78, R * 0.50)
    c.fill(I(gl, disc + lw), topfade(c, cy - R, cy, 0.75 if state != 'X' else 0.6, 0.05))
    # arrow (pointing left; mirrored for forward)
    sgn = 1.0 if kind == 'Back' else -1.0
    ax = lambda x: cx + sgn * x
    hl = R * 0.50
    pts = [(ax(-hl), cy), (ax(-hl * 0.05), cy - R * 0.46), (ax(-hl * 0.05), cy - R * 0.17),
           (ax(R * 0.50), cy - R * 0.17), (ax(R * 0.50), cy + R * 0.17),
           (ax(-hl * 0.05), cy + R * 0.17), (ax(-hl * 0.05), cy + R * 0.46)]
    a = sd_poly(c, pts) - 0.35 * s
    c.fill(a - lw * 0.9, aline)
    c.fill(a, vgrad(c, cy - R * 0.5, cy + R * 0.5, [(0, arrow), (1, mix(arrow, C('#DCE8F5', arrow[3]), 0.7))]))
    return c


# ---------------------------------------------------------------------------
# Asset table and output
# ---------------------------------------------------------------------------

ICONS = [
    ('Computer', ic_computer, ICON_SIZES),
    ('UserFolder', ic_userfolder, ICON_SIZES),
    ('RecycleBin', ic_recyclebin, ICON_SIZES),
    ('RecycleBinFull', ic_recyclebinfull, ICON_SIZES),
    ('Folder', ic_folder, ICON_SIZES),
    ('Documents', ic_documents, ICON_SIZES),
    ('Pictures', ic_pictures, ICON_SIZES),
    ('Music', ic_music, ICON_SIZES),
    ('Videos', ic_videos, ICON_SIZES),
    ('Downloads', ic_downloads, ICON_SIZES),
    ('Libraries', ic_libraries, ICON_SIZES),
    ('Favorites', ic_favorites, ICON_SIZES),
    ('Network', ic_network, ICON_SIZES),
    ('Drive', ic_drive, ICON_SIZES),
    ('FileText', ic_filetext, ICON_SIZES),
    ('FileCode', ic_filecode, ICON_SIZES),
    ('FileImage', ic_fileimage, ICON_SIZES),
    ('FileGeneric', ic_filegeneric, ICON_SIZES),
    ('FileBin', ic_filebin, ICON_SIZES),
    ('Terminal', ic_terminal, ICON_SIZES),
    ('Notepad', ic_notepad, ICON_SIZES),
    ('Explorer', ic_explorer, ICON_SIZES),
    ('ImageViewer', ic_imageviewer, ICON_SIZES),
    ('Settings', ic_settings, ICON_SIZES),
    ('Power', ic_power, ICON_SIZES),
    ('Search', ic_search, ICON_SIZES),
    ('AnokosLogo', ic_anokoslogo, ICON_SIZES),
    ('TraySpeaker', ic_trayspeaker, TRAY_SIZES),
    ('TrayNetwork', ic_traynetwork, TRAY_SIZES),
    ('TrayBattery', ic_traybattery, TRAY_SIZES),
]


def to_pixels(rgba):
    """(h, w, 4) float straight RGBA -> (h, w) uint32 0xAARRGGBB."""
    q = np.clip(np.floor(rgba * 255.0 + 0.5), 0, 255).astype(np.uint32)
    px = (q[..., 3] << 24) | (q[..., 0] << 16) | (q[..., 1] << 8) | q[..., 2]
    px[q[..., 3] == 0] = 0
    return px


def write_gfx(path, px):
    h, w = px.shape
    with open(path, 'wb') as f:
        f.write(b'GFX1')
        f.write(struct.pack('<ii', w, h))
        f.write(px.astype('<u4').tobytes())


def render_icon(fn, n):
    c = Cv(n)
    r = fn(c)
    if isinstance(r, np.ndarray):
        return r
    return c.result()


def build_all():
    """Return an ordered list of (group, name, rgba float array)."""
    assets = []
    for name, fn, sizes in ICONS:
        for n in sizes:
            assets.append((name, '%s%d' % (name, n), render_icon(fn, n)))
    for st, suf in (('N', ''), ('H', 'Hot'), ('D', 'Down')):
        for n in ORB_SIZES:
            c = Cv(n, margin=0)
            start_orb(c, st)
            assets.append(('StartOrb' + suf, 'StartOrb%s%d' % (suf, n), c.result()))
    for s in (1, 2):
        for st in 'NHDI':
            for kind in ('Min', 'Max', 'Res', 'Close'):
                c = caption_button(kind, s, st)
                assets.append(('Cap%d%s' % (s, st), 'Cap%s%d%s' % (kind, s, st), c.result()))
    for s in (1, 2):
        for kind in ('Back', 'Fwd'):
            for st in 'NHX':
                c = nav_button(kind, s, st)
                assets.append(('Nav%d' % s, 'Nav%s%d%s' % (kind, s, st), c.result()))
    return assets


# ---------------------------------------------------------------------------
# Preview sheet
# ---------------------------------------------------------------------------

def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _bg_photo(w, h):
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
    t = np.clip((xs / w) * 0.6 + (ys / h) * 0.4, 0, 1)
    a = np.array(C('#2E5E9A')[:3])
    b = np.array(C('#7C8F9A')[:3])
    d = np.array(C('#D88A4A')[:3])
    t3 = t[..., None]
    col = np.where(t3 < 0.5, a + (b - a) * (t3 / 0.5), b + (d - b) * ((t3 - 0.5) / 0.5))
    # a few soft blobs to make it look photo-like
    for (bx, by, br, cc) in ((0.15, 0.3, 0.5, '#4FA0D8'), (0.8, 0.7, 0.5, '#F0B060')):
        dd = np.hypot(xs / w - bx, ((ys % 900) / 900.0 - by)) / br
        k = np.clip(1 - dd, 0, 1)[..., None] ** 2 * 0.5
        col = col * (1 - k) + np.array(C(cc)[:3]) * k
    return Image.fromarray((col * 255).astype(np.uint8), 'RGB').convert('RGBA')


def _rgba_img(a):
    return Image.fromarray(np.clip(np.floor(a * 255 + 0.5), 0, 255).astype(np.uint8), 'RGBA')


def make_preview(assets, path):
    groups = []
    for g, name, a in assets:
        if not groups or groups[-1][0] != g:
            groups.append((g, []))
        groups[-1][1].append((name, a))
    font = _font(12)
    small = _font(10)
    label_w = 120
    gap = 6
    zoom = 3
    rows = []
    for g, items in groups:
        imgs = [(nm, _rgba_img(a)) for nm, a in items]
        normal_w = sum(im.width for _, im in imgs) + gap * (len(imgs) + 1)
        zs = [im for nm, im in imgs if im.width <= 28 and im.height <= 28]
        if g.startswith('Cap') or g.startswith('Nav'):
            zs = [im for nm, im in imgs][:8] if g.endswith('1') or g[3] == '1' else []
        zoom_w = sum(im.width * zoom for im in zs) + gap * (len(zs) + 1)
        h = max(max(im.height for _, im in imgs), max([im.height * zoom for im in zs] or [0])) + 2 * gap + 12
        rows.append((g, imgs, zs, normal_w, zoom_w, h))
    pw = max(r[3] + r[4] for r in rows) + gap
    W = label_w + 2 * pw + gap * 3
    H = sum(r[5] for r in rows) + gap * (len(rows) + 1)
    sheet = Image.new('RGBA', (W, H), (40, 40, 44, 255))
    photo = _bg_photo(pw, H)
    sheet.paste(photo, (label_w + gap, 0))
    sheet.paste(Image.new('RGBA', (pw, H), (255, 255, 255, 255)), (label_w + pw + 2 * gap, 0))
    dr = ImageDraw.Draw(sheet)
    y = gap
    for g, imgs, zs, nw, zw, h in rows:
        dr.text((6, y + 4), g, fill=(235, 235, 235, 255), font=font)
        for panel in range(2):
            x = label_w + gap + panel * (pw + gap) + gap
            for nm, im in imgs:
                sheet.alpha_composite(im, (x, y + 12))
                x += im.width + gap
            x += gap
            for im in zs:
                zi = im.resize((im.width * zoom, im.height * zoom), Image.NEAREST)
                sheet.alpha_composite(zi, (x, y + 12))
                x += zi.width + gap
        y += h + gap
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sheet.save(path)


def main(argv):
    os.makedirs(OUT_DIR, exist_ok=True)
    assets = build_all()
    total = 0
    for g, name, a in assets:
        fn = name + '.GFX'
        assert len(fn) <= 30, fn
        px = to_pixels(a)
        write_gfx(os.path.join(OUT_DIR, fn), px)
        total += 12 + px.size * 4
    print('wrote %d files, %d bytes, to %s' % (len(assets), total, OUT_DIR))
    if '--preview' in argv:
        make_preview(assets, PREVIEW)
        print('preview: %s' % PREVIEW)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
