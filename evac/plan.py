import math
from collections import deque

import pygame as pg

from evac.config import ROOT


class Plan:
    def __init__(self, config, screen_size):
        self.config = config
        self.path = ROOT / config["image"]
        self.navigation_path = ROOT / config.get("navigation_image", config["image"])
        for image_path in (self.path, self.navigation_path):
            if not image_path.is_file():
                raise FileNotFoundError(f"Не найдена картинка плана: {image_path}")

        self.preview_source = pg.image.load(str(self.path)).convert()
        self.source = pg.image.load(str(self.navigation_path)).convert()
        self.source_w, self.source_h = self.source.get_size()
        self.preview_image, self.preview_rect = self._fit(self.preview_source, screen_size)
        self.image, self.rect = self._fit(self.source, screen_size)

        self.bounds = tuple(config.get("bounds", [0.0, 0.0, 1.0, 1.0]))
        self.collision_radius = float(config.get("collision_radius_px", 2))

        mask_name = config["walkable_mask"]
        mask_path = ROOT / mask_name
        if not mask_path.is_file():
            raise FileNotFoundError(f"Не найдена маска проходимости: {mask_path}")
        mask = pg.image.load(str(mask_path)).convert()
        if mask.get_size() != self.source.get_size():
            mask = pg.transform.scale(mask, self.source.get_size())
        self.walkable_mask = mask
        self.start = self._start_from_mask(mask_path.name)

    @staticmethod
    def _fit(source, screen_size):
        sw, sh = screen_size
        src_w, src_h = source.get_size()
        scale = min(sw / src_w, sh / src_h)
        display_size = (max(1, round(src_w * scale)), max(1, round(src_h * scale)))
        image = pg.transform.smoothscale(source, display_size)
        return image, image.get_rect(center=(sw // 2, sh // 2))

    @staticmethod
    def _mask_role(color):
        red, green, blue = color.r, color.g, color.b
        if green >= 80 and green > red * 1.4 and green > blue * 1.4:
            return "exit"
        if blue >= 80 and blue > red * 1.4 and blue > green * 1.4:
            return "start"
        if (red + green + blue) / 3 >= 128:
            return "floor"
        return "wall"

    def _start_from_mask(self, mask_name):
        width, height = self.walkable_mask.get_size()
        starts = []
        exits = []
        walls = bytearray(width * height)
        for y in range(height):
            row = y * width
            for x in range(width):
                role = self._mask_role(self.walkable_mask.get_at((x, y)))
                if role == "start":
                    starts.append((x, y))
                elif role == "exit":
                    exits.append((x, y))
                elif role == "wall":
                    walls[row + x] = 1
        self._wall = walls
        self._wall_w = width
        if not exits:
            raise ValueError(f"На маске {mask_name} нет зелёной зоны выхода")
        if not starts:
            raise ValueError(f"На маске {mask_name} нет синей точки старта")
        blobs = self._components(starts)
        if len(blobs) != 1:
            raise ValueError(f"На маске {mask_name} синих точек старта: {len(blobs)}")
        self._exit_id = self._number_exits(exits, starts, walls, width, height)
        cx = sum(x for x, _ in starts) / len(starts)
        cy = sum(y for _, y in starts) / len(starts)
        return (cx / (width - 1), cy / (height - 1))

    def _number_exits(self, exits, starts, walls, width, height):
        groups = self._components(exits)
        distance = [-1] * (width * height)
        queue = deque()
        for x, y in starts:
            index = y * width + x
            distance[index] = 0
            queue.append((x, y))
        while queue:
            x, y = queue.popleft()
            step = distance[y * width + x] + 1
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if not (0 <= nx < width and 0 <= ny < height):
                    continue
                index = ny * width + nx
                if distance[index] >= 0 or walls[index]:
                    continue
                distance[index] = step
                queue.append((nx, ny))

        ranked = []
        for group in groups:
            reachable = [distance[y * width + x] for x, y in group if distance[y * width + x] >= 0]
            path = min(reachable) if reachable else math.inf
            top = min(y for _, y in group)
            left = min(x for x, _ in group)
            ranked.append((path, top, left, group))
        ranked.sort(key=lambda item: (item[0], item[1], item[2]))

        exit_id = [0] * (width * height)
        for number, (*_, group) in enumerate(ranked, start=1):
            for x, y in group:
                exit_id[y * width + x] = number
        return exit_id

    def sight_polygon(self, player, radius):
        """Screen points of the floor visible from the player. Walls block the view."""
        cx, cy = player
        points = []
        rays = 180
        step = 1.0
        steps = max(1, int(radius / step))
        width = self._wall_w
        for index in range(rays):
            angle = math.tau * index / rays
            dx = math.cos(angle)
            dy = math.sin(angle)
            hit_x = cx + dx * radius
            hit_y = cy + dy * radius
            for stride in range(1, steps + 1):
                px = cx + dx * stride * step
                py = cy + dy * stride * step
                if not self.rect.collidepoint(int(px), int(py)):
                    hit_x, hit_y = px, py
                    break
                _, _, ix, iy = self.screen_to_source((px, py))
                if self._wall[iy * width + ix]:
                    hit_x, hit_y = px, py
                    break
            points.append((hit_x, hit_y))
        return points

    @staticmethod
    def _components(points):
        remaining = set(points)
        groups = []
        while remaining:
            origin = remaining.pop()
            stack = [origin]
            group = [origin]
            while stack:
                x, y = stack.pop()
                for nxt in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if nxt in remaining:
                        remaining.remove(nxt)
                        stack.append(nxt)
                        group.append(nxt)
            groups.append(group)
        return groups

    def source_to_screen(self, point):
        u, v = point
        px = self.rect.left + u * max(1, self.rect.width - 1)
        py = self.rect.top + v * max(1, self.rect.height - 1)
        return float(px), float(py)

    def screen_to_source(self, pos):
        sx = (pos[0] - self.rect.left) / max(1, self.rect.width - 1)
        sy = (pos[1] - self.rect.top) / max(1, self.rect.height - 1)
        ix = min(self.source_w - 1, max(0, int(sx * (self.source_w - 1))))
        iy = min(self.source_h - 1, max(0, int(sy * (self.source_h - 1))))
        return sx, sy, ix, iy

    def exit_at(self, pos):
        radius = self.collision_radius
        offsets = [(0, 0), (radius, 0), (-radius, 0), (0, radius), (0, -radius)]
        width = self._wall_w
        for ox, oy in offsets:
            point = (pos[0] + ox, pos[1] + oy)
            if not self.rect.collidepoint(int(point[0]), int(point[1])):
                continue
            _, _, ix, iy = self.screen_to_source(point)
            number = self._exit_id[iy * width + ix]
            if number:
                return number
        return None

    def is_walkable(self, pos):
        center_u, center_v, _, _ = self.screen_to_source(pos)
        left, top, right, bottom = self.bounds
        if not (left <= center_u <= right and top <= center_v <= bottom):
            return False

        r = self.collision_radius
        offsets = [(0, 0), (r, 0), (-r, 0), (0, r), (0, -r),
                   (r * .7, r * .7), (r * .7, -r * .7),
                   (-r * .7, r * .7), (-r * .7, -r * .7)]

        for ox, oy in offsets:
            px, py = pos[0] + ox, pos[1] + oy
            if not self.rect.collidepoint(int(px), int(py)):
                return False
            u, v, ix, iy = self.screen_to_source((px, py))
            if not (left <= u <= right and top <= v <= bottom):
                return False
            if self._mask_role(self.walkable_mask.get_at((ix, iy))) == "wall":
                return False
        return True

    def clear_of_walls(self, pos):
        if self.is_walkable(pos):
            return pos
        for radius in range(2, 42, 2):
            for dx, dy in ((radius, 0), (-radius, 0), (0, radius), (0, -radius),
                           (radius, radius), (radius, -radius),
                           (-radius, radius), (-radius, -radius)):
                candidate = (pos[0] + dx, pos[1] + dy)
                if self.is_walkable(candidate):
                    return candidate
        raise ValueError(f"Стартовая точка на {self.path.name} оказалась в стене. Проверьте маску и bounds.")
