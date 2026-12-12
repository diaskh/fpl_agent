"""Deterministic deadline reports from public, locked FPL data."""
from collections import Counter
from datetime import datetime, timezone

CHIPS = {"wildcard": "Вайлдкард", "freehit": "Фри-хит", "bboost": "Бенч-буст", "3xc": "Тройной капитан"}


def passed_deadlines(bootstrap):
    now = datetime.now(timezone.utc)
    return sorted(e["id"] for e in bootstrap["events"]
                  if datetime.fromisoformat(e["deadline_time"].replace("Z", "+00:00")) <= now)


def free_transfers(history, chips, gw, settings):
    """Balance immediately after deadline, including next GW's allowance.

    Chip weeks preserve the bank without adding a transfer. Never infer a
    balance across missing history or silently assume special season top-ups.
    """
    by_event = {h["event"]: h for h in history}
    used_chips = {c["event"]: c["name"] for c in chips}
    if not by_event or gw not in by_event:
        return None
    start = min(by_event)
    bank = 1
    cap = 1 + settings.get("max_extra_free_transfers", 4)
    if type(cap) is not int or cap < 1:
        cap = 5
    for event in range(start + 1, gw + 1):
        row = by_event.get(event)
        if row is None or type(row.get("event_transfers")) is not int:
            return None
        if used_chips.get(event) not in ("wildcard", "freehit"):
            bank = min(cap, max(0, bank - row["event_transfers"]) + 1)
    return bank


async def build_messages(fpl, league_id, gw, bootstrap):
    names = {p["id"]: p["web_name"] for p in bootstrap["elements"]}
    blocks = []
    counts = Counter()
    for member in await fpl.members(league_id):
        entry = member["entry"]
        picks = await fpl.get(f"entry/{entry}/event/{gw}/picks/")
        h = picks["entry_history"]
        if h["event"] != gw or len(picks["picks"]) != 15:
            raise ValueError("Locked squad not ready")
        selected = [p.get("element") for p in picks["picks"] if p.get("is_captain")]
        if len(selected) != 1 or selected[0] is None:
            raise ValueError("Captain pick not ready")
        captain = selected[0]
        counts[captain] += 1
        history = await fpl.get(f"entry/{entry}/history/")
        transfers = await fpl.get(f"entry/{entry}/transfers/")
        transfers = [t for t in transfers if t["event"] == gw]
        chip = picks.get("active_chip")
        if chip == "freehit":
            # FPL transfer history omits Free Hit moves; show locked squad changes.
            previous_gw = gw - 1
            while previous_gw > 0:
                previous = await fpl.get(f"entry/{entry}/event/{previous_gw}/picks/")
                if previous.get("active_chip") != "freehit":
                    break
                previous_gw -= 1
            if previous_gw < 1 or len(previous["picks"]) != 15:
                raise ValueError("Previous permanent squad unavailable")
            old = {p["element"] for p in previous["picks"]}
            new = {p["element"] for p in picks["picks"]}
            transfers = []
        elif chip != "wildcard" and gw > min(r["event"] for r in history["current"]):
            if len(transfers) != h["event_transfers"]:
                raise ValueError("Transfer history not ready")
        chip = picks.get("active_chip")
        chips = [c for c in history.get("chips", []) if c["event"] != gw]
        if chip:
            chips.append({"event": gw, "name": chip})
        current = [r for r in history["current"] if r["event"] != gw] + [h]
        bank = free_transfers(current, chips, gw, bootstrap.get("game_settings", {}))
        lines = [f'{member["player_name"]} · {member["entry_name"]}']
        lines.append(f'Капитан: {names.get(captain, f"#{captain}")}')
        for t in sorted(transfers, key=lambda t: t.get("time", "")):
            lines.append(f'{names.get(t["element_out"], "#" + str(t["element_out"]))} → {names.get(t["element_in"], "#" + str(t["element_in"]))}')
        if chip == "freehit":
            lines.append("Фри-хит · изменения состава:")
            lines.append("Ушли: " + (", ".join(names.get(p, f"#{p}") for p in sorted(old - new)) or "нет"))
            lines.append("Пришли: " + (", ".join(names.get(p, f"#{p}") for p in sorted(new - old)) or "нет"))
        elif not transfers:
            lines.append("Без трансферов" if gw > 1 else "Стартовый состав")
        if chip:
            lines.append(f'Чип: {CHIPS.get(chip, chip)}')
        lines.append(f'Штраф: −{h["event_transfers_cost"]} очк.')
        lines.append(f'Бесплатных трансферов на GW{gw + 1}: {bank if bank is not None else "нет данных"}')
        blocks.append("\n".join(lines))
    if not blocks:
        raise ValueError("No managers")
    title = f"Трансферы, чипы и капитаны · GW{gw}\nБаланс на момент дедлайна, с начислением следующего тура.\n\n"
    messages, message = [], title
    for block in blocks:
        if message != title and len((message + block + "\n\n").encode("utf-16-le")) > 7800:
            messages.append(message.rstrip())
            message = title
        for line in (block + "\n\n").splitlines(keepends=True):
            # Conservative limit also covers Telegram's UTF-16 length counting.
            if len((message + line).encode("utf-16-le")) // 2 > 3900:
                messages.append(message.rstrip())
                message = title
            message += line
    if message.strip():
        messages.append(message.rstrip())
    # Store the photo as a final delivery item so retries use the same picks.
    captains = [(names.get(pid, f"#{pid}"), n) for pid, n in counts.items()]
    captains.sort(key=lambda row: (-row[1], row[0]))
    messages.append({"captains": captains})
    return messages


def captain_photo(gw, captains):
    """Render the saved league counts."""
    from io import BytesIO
    from PIL import Image, ImageDraw
    from visuals import ACCENT, BLUE, CARD, INK, MUTED, PAPER, RULE, fit_text, font, headline

    total = sum(n for _, n in captains)
    height = 306 + 106 * len(captains)
    image = Image.new("RGB", (1080, height), PAPER)
    draw = ImageDraw.Draw(image)

    def label(x, y, text, size, color=INK, anchor="lm", bold=True):
        draw.text((x, y), text, font=font(size, bold), fill=color, anchor=anchor)

    label(58, 56, "FPL   /   МИНИ-ЛИГА", 27, ACCENT)
    label(1022, 56, f"GW{gw}", 32, ACCENT, "rm")
    headline(draw, (56, 106), "Капитаны тура", 88, 960)
    label(58, 251, f"Всего менеджеров  ·  {total}", 28, MUTED, bold=False)
    label(815, 251, "Выбрали", 25, MUTED, "rm")
    label(1022, 251, "Доля", 25, MUTED, "rm")
    draw.line((58, 284, 1022, 284), RULE, 2)
    for i, (name, count) in enumerate(captains):
        y = 342 + i * 106
        color = ACCENT if count == captains[0][1] else BLUE
        text, face = fit_text(draw, name, 37, 320, bold=True)
        draw.text((58, y), text, font=face, fill=INK, anchor="lm")
        draw.rectangle((395, y-13, 735, y+13), CARD)
        draw.rectangle((395, y-13, 395 + round(340*count/total), y+13), color)
        label(815, y, str(count), 34, INK, "rm", False)
        share = f"{100*count/total:.1f}".removesuffix(".0").replace(".", ",")
        label(1022, y, share + "%", 41, color, "rm")
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


async def send_part(bot, chat_id, gw, part):
    if isinstance(part, str):
        await bot.send_message(chat_id=chat_id, text=part)
    else:
        await bot.send_photo(chat_id=chat_id, photo=captain_photo(gw, part["captains"]))
