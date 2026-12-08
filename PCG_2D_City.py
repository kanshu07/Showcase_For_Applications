"""
Procedural 2D City Generator
Builds a new city every time you run it and draws it with pygame.

How the city is made
1. Roads   : the map is cut up again and again (binary space partitioning).
             The first cuts become big highways, the next ones medium
             avenues, and the last ones small streets. Blocks get bigger
             towards the edge of town, so the centre is dense and the
             outskirts are open.
2. Nature  : a winding river, a few lakes and forest patches are made from
             overlapping circles so their edges look organic, not boxy.
3. Zoning  : each block becomes downtown, residential, park, forest or
             countryside depending on how far it is from the city centre.
4. Buildings: blocks are split into plots. Downtown gets tall office
             blocks with rooftop detail, residential areas get houses with
             pitched roofs and gardens.

Run it
    pip install pygame
    python city_generator.py
    python city_generator.py --width 1400 --height 900 --buildings 1200
    python city_generator.py --seed 42 --big-road 24 --small-road 5
    python city_generator.py --help          (shows every option)

Controls in the window
----------------------
    R          new random city
    UP / DOWN  add / remove 100 buildings (same city layout)
    S          save a PNG screenshot
    ESC        quit
"""

import argparse
import math
import random
import sys

import pygame

# Default settings: change these here, or pass them on the command line.
DEFAULTS = {
    "width": 1100,             # width of the city map in pixels
    "height": 800,             # height of the city map in pixels
    "buildings": 700,          # how many buildings to place (max that fits)
    "seed": None,              # same seed = same city, None = random
    "big_road": 20,            # highway thickness in pixels
    "medium_road": 11,         # avenue thickness in pixels
    "small_road": 6,           # street thickness in pixels
    "big_road_levels": 2,      # how many split levels become highways
    "medium_road_levels": 2,   # how many split levels after that become avenues
    "rivers": 1,               # number of rivers
    "lakes": 2,                # number of lakes
    "forests": 6,              # number of forest patches
    "park_chance": 0.12,       # chance that a city block becomes a park
}

PANEL_WIDTH = 300              # width of the legend panel on the right

# Colour palette. Every colour used on the map lives here so the legend
# always matches what you see.

C = {
    "grass":        (134, 182, 98),
    "lawn":         (156, 198, 112),
    "park":         (118, 190, 96),
    "park_path":    (226, 212, 168),
    "forest":       (62, 112, 64),
    "trees":        [(40, 96, 52), (52, 116, 60), (34, 84, 46), (66, 128, 64)],
    "water":        (70, 148, 206),
    "water_deep":   (54, 124, 188),
    "shore":        (228, 212, 164),
    "plaza":        (196, 192, 182),
    "sidewalk":     (212, 208, 198),
    "road_big":     (50, 54, 62),
    "road_medium":  (82, 86, 96),
    "road_small":   (118, 122, 130),
    "bridge":       (128, 106, 86),
    "bridge_rail":  (222, 210, 186),
    "line_yellow":  (244, 202, 64),
    "line_white":   (236, 236, 236),
    "downtown":     [(118, 134, 160), (96, 108, 134), (150, 160, 178),
                     (84, 94, 116), (172, 178, 190), (128, 146, 150)],
    "houses":       [(192, 92, 72), (172, 112, 82), (206, 132, 92),
                     (152, 82, 72), (214, 176, 122), (180, 150, 120)],
    "panel":        (28, 31, 38),
    "panel_text":   (232, 232, 236),
    "panel_dim":    (150, 154, 166),
    "panel_accent": (244, 202, 64),
}

ROAD_RANK = {"small": 0, "medium": 1, "big": 2}

# Small helpers
def shade(color, amount):
    """Lighten (amount > 0) or darken (amount < 0) a colour."""
    return tuple(max(0, min(255, int(c + amount))) for c in color)


def mask_from_circles(size, circles):
    """Paint circles onto a transparent surface and turn it into a mask."""
    surf = pygame.Surface(size, pygame.SRCALPHA)
    for x, y, r in circles:
        pygame.draw.circle(surf, (255, 255, 255, 255), (int(x), int(y)), max(1, int(r)))
    return pygame.mask.from_surface(surf)


def rect_touches(mask, rect):
    """True if any pixel of the rect is set in the mask."""
    rect = rect.clip(pygame.Rect((0, 0), mask.get_size()))
    if rect.w <= 0 or rect.h <= 0:
        return False
    return mask.overlap(pygame.Mask(rect.size, fill=True), rect.topleft) is not None


def rect_coverage(mask, rect):
    """Fraction (0..1) of the rect covered by the mask."""
    rect = rect.clip(pygame.Rect((0, 0), mask.get_size()))
    if rect.w <= 0 or rect.h <= 0:
        return 0.0
    hit = mask.overlap_area(pygame.Mask(rect.size, fill=True), rect.topleft)
    return hit / float(rect.w * rect.h)


def draw_tree(surf, x, y, r, color):
    """A tree seen from above: soft shadow, crown, and a small highlight."""
    pygame.draw.circle(surf, shade(color, -28), (x + 1, y + 1), r)
    pygame.draw.circle(surf, color, (x, y), r)
    if r >= 3:
        pygame.draw.circle(surf, shade(color, 26), (x - r // 3, y - r // 3), max(1, r // 2))

# The generator
class CityGenerator:
    def __init__(self, cfg):
        self.cfg = cfg
        self.W, self.H = cfg.width, cfg.height
        self.rng = random.Random(cfg.seed)
        self.road_width = {"big": cfg.big_road, "medium": cfg.medium_road, "small": cfg.small_road}

    # distance from the city centre, roughly 0 at the centre and 1 at the edge
    def dist(self, x, y):
        return math.hypot((x - self.cx) / (self.W / 2), (y - self.cy) / (self.H / 2))

    # layout
    def generate(self):
        r = self.rng
        self.cx = self.W / 2 + r.uniform(-0.08, 0.08) * self.W
        self.cy = self.H / 2 + r.uniform(-0.08, 0.08) * self.H

        self.roads = []    # dicts: rect, cls, orient
        self.blocks = []   # dicts: rect, zone
        self._split(pygame.Rect(0, 0, self.W, self.H), 0)

        self._make_water()
        self._make_forests()
        self._zone_blocks()
        self._plan_buildings()
        return self

    def _road_class(self, depth):
        if depth < self.cfg.big_road_levels:
            return "big"
        if depth < self.cfg.big_road_levels + self.cfg.medium_road_levels:
            return "medium"
        return "small"

    def _split(self, rect, depth):
        """Recursively cut a rectangle with a road until blocks are small enough."""
        r = self.rng
        d = self.dist(*rect.center)
        max_block = 55 + 230 * d ** 1.6        # bigger blocks further out
        if depth > 14 or (rect.w <= max_block and rect.h <= max_block and depth >= 2):
            self.blocks.append({"rect": rect})
            return

        cls = self._road_class(depth)
        rw = self.road_width[cls]
        min_child = 26

        # cut across the longer side, with a coin toss for squarish blocks
        cut_horizontal = rect.h > rect.w
        if abs(rect.w - rect.h) < 0.25 * max(rect.w, rect.h):
            cut_horizontal = r.random() < 0.5
        span = rect.h if cut_horizontal else rect.w
        if span < 2 * min_child + rw:
            cut_horizontal = not cut_horizontal
            span = rect.h if cut_horizontal else rect.w
            if span < 2 * min_child + rw:
                self.blocks.append({"rect": rect})
                return

        lo = max(min_child, int(span * 0.33))
        hi = min(span - min_child - rw, int(span * 0.67))
        pos = r.randint(lo, max(lo, hi))

        if cut_horizontal:
            road = pygame.Rect(rect.x, rect.y + pos, rect.w, rw)
            a = pygame.Rect(rect.x, rect.y, rect.w, pos)
            b = pygame.Rect(rect.x, road.bottom, rect.w, rect.bottom - road.bottom)
            orient = "h"
        else:
            road = pygame.Rect(rect.x + pos, rect.y, rw, rect.h)
            a = pygame.Rect(rect.x, rect.y, pos, rect.h)
            b = pygame.Rect(road.right, rect.y, rect.right - road.right, rect.h)
            orient = "v"

        self.roads.append({"rect": road, "cls": cls, "orient": orient})
        self._split(a, depth + 1)
        self._split(b, depth + 1)

    # nature
    def _pick_point(self, min_d, max_d=9.0, tries=60):
        r = self.rng
        for _ in range(tries):
            x, y = r.uniform(0, self.W), r.uniform(0, self.H)
            if min_d <= self.dist(x, y) <= max_d:
                return x, y
        return r.uniform(0, self.W), r.uniform(0, self.H)

    def _blob(self, cx, cy, radius, pieces):
        r = self.rng
        out = []
        for _ in range(pieces):
            ang = r.uniform(0, 2 * math.pi)
            off = r.uniform(0, radius * 0.75)
            out.append((cx + math.cos(ang) * off, cy + math.sin(ang) * off,
                        radius * r.uniform(0.4, 0.8)))
        return out

    def _make_water(self):
        r = self.rng
        self.water = []
        base_size = min(self.W, self.H)

        for _ in range(self.cfg.rivers):
            horizontal = r.random() < 0.5
            length = self.W if horizontal else self.H
            across = self.H if horizontal else self.W
            base = across * r.uniform(0.25, 0.75)
            a1, a2 = across * r.uniform(0.06, 0.14), across * r.uniform(0.02, 0.05)
            f1, f2 = r.uniform(0.6, 1.4), r.uniform(2.0, 4.0)
            p1, p2 = r.uniform(0, 6.28), r.uniform(0, 6.28)
            width = base_size * r.uniform(0.022, 0.034)
            for i in range(-10, length + 11, 3):
                t = i / length
                off = base + a1 * math.sin(6.283 * f1 * t + p1) + a2 * math.sin(6.283 * f2 * t + p2)
                rad = width * (1 + 0.35 * math.sin(6.283 * 3 * t + p2))
                self.water.append((i, off, rad) if horizontal else (off, i, rad))

        for _ in range(self.cfg.lakes):
            x, y = self._pick_point(0.3)
            self.water += self._blob(x, y, base_size * r.uniform(0.05, 0.09), 11)

        # shore pixels count as water for building placement
        self.water_mask = mask_from_circles((self.W, self.H),
                                            [(x, y, rad + 5) for x, y, rad in self.water])

    def _make_forests(self):
        r = self.rng
        self.forest = []
        base_size = min(self.W, self.H)
        for _ in range(self.cfg.forests):
            x, y = self._pick_point(0.62)
            self.forest += self._blob(x, y, base_size * r.uniform(0.08, 0.15), 16)
        self.forest_mask = mask_from_circles((self.W, self.H), self.forest)

    #zoning 
    def _zone_blocks(self):
        r = self.rng
        for b in self.blocks:
            rect = b["rect"]
            d = self.dist(*rect.center)
            if rect_coverage(self.forest_mask, rect) > 0.35:
                zone = "forest"
            elif d < 0.32:
                zone = "park" if r.random() < self.cfg.park_chance * 0.5 else "downtown"
            elif d < 0.82:
                zone = "park" if r.random() < self.cfg.park_chance else "residential"
            else:
                zone = "rural"
            b["zone"] = zone

    # buildings
    def _lots(self, rect, lo, hi):
        """Split a block interior into building plots."""
        r = self.rng
        if rect.w < lo or rect.h < lo:
            return []
        if rect.w <= hi and rect.h <= hi:
            return [rect]
        if rect.w >= rect.h:
            cut = int(rect.w * r.uniform(0.4, 0.6))
            parts = [pygame.Rect(rect.x, rect.y, cut, rect.h),
                     pygame.Rect(rect.x + cut, rect.y, rect.w - cut, rect.h)]
        else:
            cut = int(rect.h * r.uniform(0.4, 0.6))
            parts = [pygame.Rect(rect.x, rect.y, rect.w, cut),
                     pygame.Rect(rect.x, rect.y + cut, rect.w, rect.h - cut)]
        return self._lots(parts[0], lo, hi) + self._lots(parts[1], lo, hi)

    def _plan_buildings(self):
        r = self.rng
        candidates = []
        settings = {
            #             setback, lot min, lot max, keep chance
            "downtown":    (5, 14, 34, 1.0),
            "residential": (5, 9, 16, 1.0),
            "rural":       (7, 10, 18, 0.3),
        }
        for bi, b in enumerate(self.blocks):
            zone = b["zone"]
            if zone not in settings:
                continue
            setback, lo, hi, keep = settings[zone]
            inner = b["rect"].inflate(-2 * setback, -2 * setback)
            for lot in self._lots(inner, lo, hi):
                if r.random() > keep:
                    continue
                if zone == "downtown":
                    m = r.randint(1, 2)
                    shape = lot.inflate(-2 * m, -2 * m)
                else:
                    # houses sit towards the street, leaving a back garden
                    bw = max(5, int(lot.w * r.uniform(0.55, 0.85)))
                    bh = max(5, int(lot.h * r.uniform(0.55, 0.85)))
                    x = lot.x + 1 if lot.centerx < inner.centerx else lot.right - bw - 1
                    y = lot.y + 1 if lot.centery < inner.centery else lot.bottom - bh - 1
                    shape = pygame.Rect(x, y, bw, bh)
                if shape.w < 4 or shape.h < 4:
                    continue
                if rect_touches(self.water_mask, shape.inflate(2, 2)):
                    continue
                if zone == "rural" and rect_touches(self.forest_mask, shape):
                    continue
                priority = self.dist(*shape.center) + r.uniform(0, 0.35)
                candidates.append((priority, shape, zone, bi))

        candidates.sort(key=lambda c: c[0])
        self.capacity = len(candidates)
        self.buildings = []
        for _, shape, zone, bi in candidates[: self.cfg.buildings]:
            height = r.randint(3, 9) if zone == "downtown" else 2
            palette = C["downtown"] if zone == "downtown" else C["houses"]
            self.buildings.append({"rect": shape, "zone": zone, "block": bi,
                                   "height": height, "color": r.choice(palette),
                                   "detail": r.random()})

    # Drawing
    def render(self):
        r = random.Random(self.cfg.seed)   # separate rng so looks don't shift layout
        surf = pygame.Surface((self.W, self.H))
        surf.fill(C["grass"])

        self._draw_forest(surf, r)
        self._draw_blocks(surf, r)
        for road in self.roads:
            if road["cls"] == "small":
                pygame.draw.rect(surf, C["road_small"], road["rect"])
        self._draw_water(surf)
        for cls in ("medium", "big"):
            for road in self.roads:
                if road["cls"] == cls:
                    self._draw_major_road(surf, road)
        self._draw_intersections(surf)
        self._draw_buildings(surf)
        self._draw_garden_trees(surf, r)
        return surf

    def _draw_forest(self, surf, r):
        for x, y, rad in self.forest:
            pygame.draw.circle(surf, C["forest"], (int(x), int(y)), int(rad))
        step = 7
        for gy in range(0, self.H, step):
            for gx in range(0, self.W, step):
                x = gx + r.randint(-2, 2)
                y = gy + r.randint(-2, 2)
                if not (0 <= x < self.W and 0 <= y < self.H):
                    continue
                if self.forest_mask.get_at((x, y)):
                    draw_tree(surf, x, y, r.randint(3, 5), r.choice(C["trees"]))
                elif self.dist(x, y) > 0.85 and r.random() < 0.025:
                    draw_tree(surf, x, y, r.randint(2, 4), r.choice(C["trees"]))

    def _draw_blocks(self, surf, r):
        for b in self.blocks:
            rect, zone = b["rect"], b["zone"]
            if zone in ("forest", "rural"):
                continue
            pygame.draw.rect(surf, C["sidewalk"], rect)
            inner = rect.inflate(-6, -6)
            if inner.w <= 0 or inner.h <= 0:
                continue
            if zone == "downtown":
                pygame.draw.rect(surf, C["plaza"], inner)
            elif zone == "residential":
                pygame.draw.rect(surf, C["lawn"], inner)
            elif zone == "park":
                pygame.draw.rect(surf, C["park"], inner)
                # two footpaths crossing the park
                pygame.draw.line(surf, C["park_path"], inner.topleft, inner.bottomright, 2)
                pygame.draw.line(surf, C["park_path"], inner.topright, inner.bottomleft, 2)
                if min(inner.w, inner.h) > 40:
                    pygame.draw.circle(surf, C["park_path"], inner.center, 6)
                    pygame.draw.circle(surf, C["water"], inner.center, 4)
                for _ in range(max(4, inner.w * inner.h // 500)):
                    x = r.randint(inner.left + 3, max(inner.left + 3, inner.right - 4))
                    y = r.randint(inner.top + 3, max(inner.top + 3, inner.bottom - 4))
                    draw_tree(surf, x, y, r.randint(2, 4), r.choice(C["trees"]))

    def _draw_water(self, surf):
        for x, y, rad in self.water:
            pygame.draw.circle(surf, C["shore"], (int(x), int(y)), int(rad + 5))
        for x, y, rad in self.water:
            pygame.draw.circle(surf, C["water"], (int(x), int(y)), int(rad))
        for x, y, rad in self.water:
            if rad > 8:
                pygame.draw.circle(surf, C["water_deep"], (int(x), int(y)), int(rad * 0.5))

    def _water_runs(self, road):
        """Sections of a road that pass over water (these become bridges)."""
        rect = road["rect"]
        runs, start = [], None
        if road["orient"] == "h":
            y = min(self.H - 1, rect.centery)
            coords = range(rect.left, rect.right, 2)
            point = lambda c: (min(self.W - 1, c), y)
        else:
            x = min(self.W - 1, rect.centerx)
            coords = range(rect.top, rect.bottom, 2)
            point = lambda c: (x, min(self.H - 1, c))
        for c in coords:
            wet = self.water_mask.get_at(point(c))
            if wet and start is None:
                start = c
            elif not wet and start is not None:
                runs.append((start, c))
                start = None
        if start is not None:
            runs.append((start, coords[-1] + 2 if len(coords) else start))
        return runs

    def _draw_major_road(self, surf, road):
        rect, cls = road["rect"], road["cls"]
        color = C["road_big"] if cls == "big" else C["road_medium"]
        pygame.draw.rect(surf, color, rect)

        # bridges over water
        for a, b in self._water_runs(road):
            if road["orient"] == "h":
                deck = pygame.Rect(a - 4, rect.top - 5, b - a + 8, rect.h + 10)
                lane = pygame.Rect(deck.left, rect.top, deck.w, rect.h)
                shadow = deck.move(0, 4)
            else:
                deck = pygame.Rect(rect.left - 5, a - 4, rect.w + 10, b - a + 8)
                lane = pygame.Rect(rect.left, deck.top, rect.w, deck.h)
                shadow = deck.move(4, 0)
            shadow_surf = pygame.Surface(shadow.size, pygame.SRCALPHA)
            shadow_surf.fill((0, 0, 0, 60))
            surf.blit(shadow_surf, shadow.topleft)
            pygame.draw.rect(surf, C["bridge"], deck)
            pygame.draw.rect(surf, color, lane)
            pygame.draw.rect(surf, C["bridge_rail"], deck, 1)
            # little support posts along the railings
            if road["orient"] == "h":
                for px in range(deck.left + 3, deck.right - 2, 8):
                    pygame.draw.rect(surf, shade(C["bridge"], -35), (px, deck.top + 1, 2, 3))
                    pygame.draw.rect(surf, shade(C["bridge"], -35), (px, deck.bottom - 4, 2, 3))
            else:
                for py in range(deck.top + 3, deck.bottom - 2, 8):
                    pygame.draw.rect(surf, shade(C["bridge"], -35), (deck.left + 1, py, 3, 2))
                    pygame.draw.rect(surf, shade(C["bridge"], -35), (deck.right - 4, py, 3, 2))

        # lane markings
        if cls == "big":
            self._center_line(surf, road, C["line_yellow"], double=True)
            self._dashes(surf, road, 0.25, 8, 8)
            self._dashes(surf, road, 0.75, 8, 8)
        else:
            self._dashes(surf, road, 0.5, 6, 6)

    def _center_line(self, surf, road, color, double=False):
        rect = road["rect"]
        if road["orient"] == "h":
            y = rect.centery
            for off in ((-1, 1) if double else (0,)):
                pygame.draw.line(surf, color, (rect.left, y + off), (rect.right, y + off), 1)
        else:
            x = rect.centerx
            for off in ((-1, 1) if double else (0,)):
                pygame.draw.line(surf, color, (x + off, rect.top), (x + off, rect.bottom), 1)

    def _dashes(self, surf, road, frac, dash, gap):
        rect = road["rect"]
        if road["orient"] == "h":
            y = rect.top + int(rect.h * frac)
            for x in range(rect.left, rect.right, dash + gap):
                pygame.draw.line(surf, C["line_white"], (x, y), (min(x + dash, rect.right), y), 1)
        else:
            x = rect.left + int(rect.w * frac)
            for y in range(rect.top, rect.bottom, dash + gap):
                pygame.draw.line(surf, C["line_white"], (x, y), (x, min(y + dash, rect.bottom)), 1)

    def _draw_intersections(self, surf):
        """Clean up crossings so lane markings don't run through them, and add zebra crossings."""
        for i, a in enumerate(self.roads):
            for b in self.roads[i + 1:]:
                if a["orient"] == b["orient"]:
                    continue
                top = max(ROAD_RANK[a["cls"]], ROAD_RANK[b["cls"]])
                if top == 0:
                    continue
                inter = a["rect"].clip(b["rect"])
                if inter.w <= 0 or inter.h <= 0:
                    continue
                cx, cy = min(self.W - 1, inter.centerx), min(self.H - 1, inter.centery)
                if self.water_mask.get_at((cx, cy)):
                    continue
                color = C["road_big"] if top == 2 else C["road_medium"]
                pygame.draw.rect(surf, color, inter)
                if ROAD_RANK[a["cls"]] >= 1 and ROAD_RANK[b["cls"]] >= 1:
                    self._zebra(surf, a, inter)
                    self._zebra(surf, b, inter)

    def _zebra(self, surf, road, inter):
        rect = road["rect"]
        bg = C["road_big"] if road["cls"] == "big" else C["road_medium"]
        if road["orient"] == "h":
            for x0 in (inter.left - 8, inter.right + 2):
                if x0 < rect.left or x0 + 6 > rect.right:
                    continue
                pygame.draw.rect(surf, bg, (x0, rect.top, 6, rect.h))
                for y in range(rect.top + 2, rect.bottom - 2, 4):
                    pygame.draw.rect(surf, C["line_white"], (x0, y, 6, 2))
        else:
            for y0 in (inter.top - 8, inter.bottom + 2):
                if y0 < rect.top or y0 + 6 > rect.bottom:
                    continue
                pygame.draw.rect(surf, bg, (rect.left, y0, rect.w, 6))
                for x in range(rect.left + 2, rect.right - 2, 4):
                    pygame.draw.rect(surf, C["line_white"], (x, y0, 2, 6))

    def _draw_buildings(self, surf):
        shadows = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        for bld in self.buildings:
            h = bld["height"]
            pygame.draw.rect(shadows, (0, 0, 0, 70), bld["rect"].move(h, h))
        surf.blit(shadows, (0, 0))

        for bld in self.buildings:
            rect, color, detail = bld["rect"], bld["color"], bld["detail"]
            if bld["zone"] == "downtown":
                pygame.draw.rect(surf, color, rect)
                pygame.draw.rect(surf, shade(color, -30), rect, 1)
                if detail < 0.5 and rect.w > 10 and rect.h > 10:
                    pygame.draw.rect(surf, shade(color, 18), rect.inflate(-6, -6))
                if detail > 0.4 and rect.w > 12 and rect.h > 12:
                    for k in range(1 + int(detail * 3)):
                        ux = rect.x + 3 + (k * 7) % max(1, rect.w - 8)
                        uy = rect.y + 3 + (k * 5) % max(1, rect.h - 8)
                        pygame.draw.rect(surf, shade(color, 45), (ux, uy, 4, 3))
                if detail > 0.9 and rect.w > 24 and rect.h > 24:
                    pygame.draw.circle(surf, C["line_white"], rect.center, 6, 1)
            else:
                # pitched roof: two shades split along the ridge
                pygame.draw.rect(surf, color, rect)
                dark = shade(color, -32)
                if rect.w >= rect.h:
                    half = pygame.Rect(rect.x, rect.centery, rect.w, rect.bottom - rect.centery)
                    pygame.draw.rect(surf, dark, half)
                    pygame.draw.line(surf, shade(color, -55), (rect.left, rect.centery),
                                     (rect.right - 1, rect.centery), 1)
                else:
                    half = pygame.Rect(rect.centerx, rect.y, rect.right - rect.centerx, rect.h)
                    pygame.draw.rect(surf, dark, half)
                    pygame.draw.line(surf, shade(color, -55), (rect.centerx, rect.top),
                                     (rect.centerx, rect.bottom - 1), 1)
                pygame.draw.rect(surf, shade(color, -60), rect, 1)

    def _draw_garden_trees(self, surf, r):
        by_block = {}
        for bld in self.buildings:
            by_block.setdefault(bld["block"], []).append(bld["rect"].inflate(4, 4))
        for bi, b in enumerate(self.blocks):
            if b["zone"] != "residential":
                continue
            inner = b["rect"].inflate(-10, -10)
            if inner.w <= 4 or inner.h <= 4:
                continue
            taken = by_block.get(bi, [])
            for _ in range(max(2, inner.w * inner.h // 900)):
                x = r.randint(inner.left, inner.right - 1)
                y = r.randint(inner.top, inner.bottom - 1)
                if self.water_mask.get_at((min(x, self.W - 1), min(y, self.H - 1))):
                    continue
                if any(t.collidepoint(x, y) for t in taken):
                    continue
                draw_tree(surf, x, y, r.randint(2, 3), r.choice(C["trees"]))

# Side panel: title, subtitle and the colour legend
LEGEND = [
    ("road", "big", "Big road (highway)"),
    ("road", "medium", "Medium road (avenue)"),
    ("road", "small", "Small road (street)"),
    ("swatch", C["bridge"], "Bridge"),
    ("swatch", C["sidewalk"], "Sidewalk"),
    ("swatch", C["downtown"][0], "Downtown buildings"),
    ("swatch", C["houses"][0], "Houses"),
    ("swatch", C["plaza"], "Downtown plaza"),
    ("swatch", C["lawn"], "Gardens / lawns"),
    ("swatch", C["park"], "Parks"),
    ("swatch", C["grass"], "Open grassland"),
    ("swatch", C["forest"], "Forest"),
    ("swatch", C["water"], "Water (river / lake)"),
    ("swatch", C["shore"], "Shore / beach"),
]


def draw_panel(screen, x0, height, cfg, city):
    pygame.draw.rect(screen, C["panel"], (x0, 0, PANEL_WIDTH, height))
    title = pygame.font.SysFont("arial", 26, bold=True)
    head = pygame.font.SysFont("arial", 16, bold=True)
    body = pygame.font.SysFont("arial", 14)
    small = pygame.font.SysFont("arial", 12)

    x, y = x0 + 20, 18
    screen.blit(title.render("Procedural City", True, C["panel_text"]), (x, y))
    y += 34
    sub = f"Seed {cfg.seed}  |  {len(city.buildings)} buildings"
    screen.blit(body.render(sub, True, C["panel_accent"]), (x, y))
    y += 20
    if len(city.buildings) < cfg.buildings:
        note = f"(asked for {cfg.buildings}, {city.capacity} fit this map)"
        screen.blit(small.render(note, True, C["panel_dim"]), (x, y))
        y += 16
    y += 10

    screen.blit(head.render("LEGEND", True, C["panel_dim"]), (x, y))
    y += 24
    for kind, value, label in LEGEND:
        box = pygame.Rect(x, y, 34, 16)
        if kind == "road":
            thick = {"big": 14, "medium": 9, "small": 5}[value]
            col = C["road_" + value]
            pygame.draw.rect(screen, C["grass"], box)
            bar = pygame.Rect(x, box.centery - thick // 2, box.w, thick)
            pygame.draw.rect(screen, col, bar)
            if value == "big":
                pygame.draw.line(screen, C["line_yellow"], (x, box.centery), (box.right, box.centery))
            elif value == "medium":
                for dx in range(0, box.w, 8):
                    pygame.draw.line(screen, C["line_white"], (x + dx, box.centery),
                                     (x + dx + 4, box.centery))
            label = f"{label}, {city.road_width[value]} px"
        else:
            pygame.draw.rect(screen, value, box)
            pygame.draw.rect(screen, shade(value, -40), box, 1)
        screen.blit(body.render(label, True, C["panel_text"]), (x + 46, y))
        y += 24

    y += 10
    screen.blit(head.render("PARAMETERS", True, C["panel_dim"]), (x, y))
    y += 22
    for line in (f"City size: {cfg.width} x {cfg.height} px",
                 f"Rivers: {cfg.rivers}   Lakes: {cfg.lakes}   Forests: {cfg.forests}",
                 f"Park chance: {int(cfg.park_chance * 100)}%"):
        screen.blit(body.render(line, True, C["panel_text"]), (x, y))
        y += 19

    y += 12
    screen.blit(head.render("CONTROLS", True, C["panel_dim"]), (x, y))
    y += 22
    for line in ("R  new city", "UP / DOWN  +/- 100 buildings", "S  save screenshot", "ESC  quit"):
        screen.blit(body.render(line, True, C["panel_text"]), (x, y))
        y += 19

# Main program
def parse_args():
    p = argparse.ArgumentParser(description="Procedural 2D city generator (pygame)")
    p.add_argument("--width", type=int, default=DEFAULTS["width"], help="map width in px")
    p.add_argument("--height", type=int, default=DEFAULTS["height"], help="map height in px")
    p.add_argument("--buildings", type=int, default=DEFAULTS["buildings"], help="number of buildings")
    p.add_argument("--seed", type=int, default=DEFAULTS["seed"], help="seed for a repeatable city")
    p.add_argument("--big-road", type=int, default=DEFAULTS["big_road"], help="highway width px")
    p.add_argument("--medium-road", type=int, default=DEFAULTS["medium_road"], help="avenue width px")
    p.add_argument("--small-road", type=int, default=DEFAULTS["small_road"], help="street width px")
    p.add_argument("--big-road-levels", type=int, default=DEFAULTS["big_road_levels"])
    p.add_argument("--medium-road-levels", type=int, default=DEFAULTS["medium_road_levels"])
    p.add_argument("--rivers", type=int, default=DEFAULTS["rivers"])
    p.add_argument("--lakes", type=int, default=DEFAULTS["lakes"])
    p.add_argument("--forests", type=int, default=DEFAULTS["forests"])
    p.add_argument("--park-chance", type=float, default=DEFAULTS["park_chance"])
    p.add_argument("--screenshot", metavar="FILE",
                   help="render one city to a PNG and exit (no window)")
    return p.parse_args()


def build(cfg):
    if cfg.seed is None:
        cfg.seed = random.randint(0, 999999)
    city = CityGenerator(cfg).generate()
    return city, city.render()


def main():
    cfg = parse_args()
    pygame.init()
    win_h = max(cfg.height, 720)
    screen = pygame.display.set_mode((cfg.width + PANEL_WIDTH, win_h))
    pygame.display.set_caption("Procedural City Generator")

    city, city_surf = build(cfg)

    def redraw():
        screen.fill(C["panel"])
        screen.blit(city_surf, (0, (win_h - cfg.height) // 2))
        draw_panel(screen, cfg.width, win_h, cfg, city)
        pygame.display.flip()

    if cfg.screenshot:
        redraw()
        pygame.image.save(screen, cfg.screenshot)
        print(f"Saved {cfg.screenshot} (seed {cfg.seed}, {len(city.buildings)} buildings)")
        return

    redraw()
    clock = pygame.time.Clock()
    while True:
        changed = False
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    pygame.quit()
                    sys.exit()
                elif event.key == pygame.K_r:
                    cfg.seed = None
                    changed = True
                elif event.key == pygame.K_UP:
                    cfg.buildings += 100
                    changed = True
                elif event.key == pygame.K_DOWN:
                    cfg.buildings = max(0, cfg.buildings - 100)
                    changed = True
                elif event.key == pygame.K_s:
                    name = f"city_{cfg.seed}.png"
                    pygame.image.save(screen, name)
                    print("Saved", name)
        if changed:
            city, city_surf = build(cfg)
            redraw()
        clock.tick(30)


if __name__ == "__main__":
    main()