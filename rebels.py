"""Starting XI uniqueness against the other managers in the same gameweek."""
import io
import math
from collections import Counter
from statistics import mean

from data import rows
from visuals import ACCENT, INK, MUTED, PAPER, RULE, fit_text, font, headline


async def rebels_spec(db, gw):
    teams = await rows(db, """
        SELECT s.entry_id, m.entry_name, s.event_points,
               GROUP_CONCAT(p.element_id) AS xi
        FROM standings s JOIN managers m USING(entry_id)
        LEFT JOIN picks p ON p.entry_id=s.entry_id AND p.gw_id=s.gw_id
                         AND p.position BETWEEN 1 AND 11
        WHERE s.gw_id=? GROUP BY s.entry_id ORDER BY s.entry_id
    """, (gw,))
    n = len(teams)
    if n < 2:
        return None
    ownership = Counter()
    for team in teams:
        xi = set((team["xi"] or "").split(","))
        if len(xi) != 11:
            raise ValueError("Incomplete starting XI")
        ownership.update(xi)
        team["xi"] = xi
    for team in teams:
        missing = sum(n - ownership[player] for player in team.pop("xi"))
        team["unique"] = 100 * missing / (11 * (n - 1))
    return {"gw": gw, "rows": teams}


def render_rebels(spec):
    from PIL import Image, ImageDraw

    teams = spec["rows"]
    xs = [t["unique"] for t in teams]
    ys = [t["event_points"] for t in teams]
    avg_x, avg_y = mean(xs), mean(ys)
    rebels = [t for t in teams if t["unique"] > avg_x]
    above = sum(t["event_points"] > avg_y for t in rebels)
    width, height = 2100, max(1650, 600 + 39 * len(teams))
    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)

    def text(x, y, value, size=26, color=INK, anchor="lm", bold=True):
        draw.text((x, y), value, font=font(size, bold), fill=color, anchor=anchor)

    text(75, 62, f'ELIMAI LEAGUE   /   ТУР {spec["gw"]}', 28, ACCENT)
    headline(draw, (70, 100), "ШАБЛОН ПРОТИВ БУНТАРЕЙ", 88, 1930)
    summary = (f"Бунтари с результатом выше среднего по лиге — {above} из {len(rebels)}."
               if rebels else "У всех команд одинаковая уникальность стартового состава.")
    text(75, 244, summary, 31, bold=False)
    left, right, top, bottom = 140, width - 70, 345, height - 196
    low = max(0, math.floor((min(xs) - 2) / 5) * 5)
    high = min(100, math.ceil((max(xs) + 2) / 5) * 5)
    step = max(5, math.ceil((max(ys) - min(ys)) / 50) * 5)
    floor = math.floor(min(ys) / step) * step - step
    ceiling = math.ceil(max(ys) / step) * step + step

    def px(value):
        return left + (right - left) * (value - low) / (high - low)

    def py(value):
        return bottom - (bottom - top) * (value - floor) / (ceiling - floor)

    rust = "#BA482D"
    draw.rectangle((left, top, px(avg_x), bottom), "#E3F0E9")
    draw.rectangle((px(avg_x), top, right, bottom), "#F7E7DB")
    for score in range(floor, ceiling + 1, step):
        y = py(score)
        draw.line((left, y, right, y), RULE, 2)
        text(left - 22, y, str(score), 23, MUTED, "rm")
    for x in range(low, high + 1, 10 if high - low > 60 else 5):
        text(px(x), bottom + 40, f"{x}%", 24, MUTED, "mm")
    for i in range(left, right, 20):
        draw.line((i, py(avg_y), i + 10, py(avg_y)), MUTED, 2)
    for i in range(top, bottom, 20):
        draw.line((px(avg_x), i, px(avg_x), i + 10), MUTED, 2)
    text(left, 307, "ОЧКИ ЗА ТУР", 23)
    text(right, 307, f"Средние по лиге   /   {avg_x:.1f}%   ·   {avg_y:.2f} очк.".replace(".", ",", 2), 24, MUTED, "rm")
    text(left, bottom + 100, "ШАБЛОН", 27, ACCENT)
    text(right, bottom + 100, "БУНТАРИ", 27, rust, "rm")
    text(width / 2, bottom + 100, "УНИКАЛЬНОСТЬ СТАРТОВОГО СОСТАВА", 26, INK, "mm")
    text(width / 2, bottom + 155, "Чем правее команда, тем меньше у неё общих игроков с соперниками в стартовом составе.",
         24, MUTED, "mm", False)

    # Reserve all dots first. Tied teams get separate labels pointing to the same dot.
    points = [(px(t["unique"]), py(t["event_points"])) for t in teams]
    boxes = [(x - 16, y - 16, x + 16, y + 16) for x, y in points]
    labels = []
    for team, (x, y) in zip(teams, points):
        name, face = fit_text(draw, team["entry_name"], 28, 395, True)
        length = draw.textlength(name, font=face)
        best = None
        for offset in range(0, bottom - top, 43):
            if best and offset > best[0]:
                break
            for cy in (y + offset, y - offset):
                if not top + 23 <= cy <= bottom - 23:
                    continue
                for shift in (34, -34, 86, -86, 156, -156, 300, -300, 500, -500):
                    side = 1 if shift > 0 else -1
                    edge = x + shift
                    a = edge if side == 1 else edge - length
                    b = a + length
                    if a < left + 8 or b > right - 8:
                        continue
                    if any(a < r and b > l and cy - 20 < lower and cy + 20 > upper
                           for l, upper, r, lower in boxes):
                        continue
                    # Prefer leaders that do not pass through another label or dot.
                    hits = sum(l < x + (edge-x)*i/10 < r and upper < y+(cy-y)*i/10 < lower
                               for l, upper, r, lower in boxes if not (l <= x <= r and upper <= y <= lower)
                               for i in range(1, 10))
                    cost = math.hypot(offset, shift) + 35 * hits
                    if best is None or cost < best[0]:
                        best = cost, a, b, cy, side
        if best is None:
            raise ValueError("No free chart label position")
        _, a, b, cy, side = best
        boxes.append((a - 7, cy - 22, b + 7, cy + 22))
        color = ACCENT if team["unique"] <= avg_x else rust
        draw.line((x, y, a - 6 if side == 1 else b + 6, cy), color, 3)
        labels.append((a, cy, name, face, color))
    for (x, y), (a, cy, name, face, color) in zip(points, labels):
        draw.ellipse((x-11, y-11, x+11, y+11), color, PAPER, 2)
        draw.text((a, cy), name, font=face, fill=INK, anchor="lm")
    output = io.BytesIO()
    output.name = f'elimai-rebels-gw{spec["gw"]}.png'
    image.save(output, "PNG")
    output.seek(0)
    return output
