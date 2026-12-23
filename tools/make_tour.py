"""Make the picture tour from the real tool. Run from a checkout with python -m tools.make_tour.

The script draws simple scenes, films them with FFmpeg, runs pyvidsort on the clips in a
temporary directory and photographs the real pages in a windowless Chrome. The slides add
a headline, a caption and outlines around the pictures. They never change the pages.
"""

import argparse
import base64
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from html import escape
from pathlib import Path

from pyvidsort.cli import parser, run
from pyvidsort.media import doctor
from pyvidsort.web import Server

WIDTH, HEIGHT = 1200, 675
FRAME = 1280, 720
SECONDS = 10
VOLUME = "SHOOT"
# Every picture gets its own 256 colors. Dithering would add noise to flat areas and text.
REDUCE = "split[a][b];[a]palettegen=stats_mode=single[p];[b][p]paletteuse=dither=none:new=1"
# Each slide starts without outlines, so that the reader sees the whole picture first.
PLAIN_SECONDS = 1.2
WORDS_PER_MINUTE = 200
FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, 'Noto Sans', sans-serif"


def tree(x, y, scale, color):
    return (
        f'<g transform="translate({x} {y}) scale({scale})"><path fill="{color}" '
        'd="M0 0l-70 120h40l-55 110h170l-55-110h40z"/>'
        '<path fill="#5a3a22" d="M-12 230h24v60h-24z"/></g>'
    )


def tower(x, height, color):
    windows = "".join(
        f'<path d="M{x + 16 + 40 * column} {620 - height + 68 * row}h26v36h-26z"/>'
        for row in range(height // 70)
        for column in range(3)
        if (row * 3 + column + x // 10) % 4
    )
    return f'<path fill="{color}" d="M{x} 600v-{height}h140v{height}z"/><g fill="#ffd966">{windows}</g>'


MOUNTAINS = (
    '<path fill="#ffd9b8" d="M0 0h1280v720H0z"/>'
    '<path fill="#5b5f97" d="M-60 620 300 170 660 620z"/>'
    '<path fill="#fff" d="M210 283 300 170 390 283 340 262 300 300 258 262z"/>'
    '<path fill="#3f4374" d="M460 620 860 110 1300 620z"/>'
    '<path fill="#fff" d="M750 250 860 110 980 250 915 226 860 275 806 226z"/>'
    '<path fill="#5d8a4c" d="M0 600h1280v120H0z"/>'
)
SCENES = {
    "beach": '<path fill="#9bdcff" d="M0 0h1280v720H0z"/>'
    '<circle cx="1010" cy="150" r="90" fill="#ffe14d"/>'
    '<path fill="#1f77b4" d="M0 330h1280v300H0z"/>'
    '<path fill="#f4d9a0" d="M0 560Q640 470 1280 560V720H0z"/>'
    '<path fill="#d1495b" d="M930 430a150 120 0 0 1 300 0z"/>'
    '<path fill="#5a3a22" d="M1074 430h12v195h-12z"/>',
    "city": '<path fill="#14213d" d="M0 0h1280v720H0z"/>'
    '<circle cx="1120" cy="90" r="48" fill="#f4f1de"/>'
    + "".join(
        tower(x, height, "#34507a" if i % 2 else "#48689a")
        for i, (x, height) in enumerate(
            [(60, 360), (230, 470), (420, 300), (600, 420), (790, 520), (980, 340), (1130, 440)]
        )
    )
    + '<path fill="#2b2f36" d="M0 600h1280v120H0z"/>'
    '<path stroke="#fff" stroke-width="8" stroke-dasharray="60 40" d="M0 660h1280"/>',
    "take 1": MOUNTAINS,
    "take 2": MOUNTAINS,
    "desert": '<path fill="#ffe8b0" d="M0 0h1280v720H0z"/>'
    '<circle cx="250" cy="150" r="80" fill="#f77f00"/>'
    '<path fill="#e09f3e" d="M0 470Q330 300 700 470T1280 430V720H0z"/>'
    '<path fill="#bc6c25" d="M0 600Q500 480 1280 610V720H0z"/>'
    '<path stroke="#386641" stroke-width="52" stroke-linecap="round" stroke-linejoin="round" '
    'fill="none" d="M990 520V270M895 330v80h95M1085 300v80h-95"/>',
    "forest": '<path fill="#d9efc2" d="M0 0h1280v720H0z"/>'
    '<path fill="#6a994e" d="M0 560h1280v160H0z"/>'
    + tree(150, 220, 1.2, "#2d6a4f")
    + tree(420, 150, 1.5, "#1b4332")
    + tree(700, 240, 1.1, "#2d6a4f")
    + tree(930, 130, 1.6, "#1b4332")
    + tree(1160, 230, 1.2, "#40916c"),
}
BALLOON = (
    '<path fill="#d62828" d="M85 5a80 80 0 0 1 80 80c0 50-45 80-60 105H65C50 165 5 135 5 85A80 '
    '80 0 0 1 85 5z"/><path fill="#ffd166" d="M85 5c30 20 40 50 40 80s-15 80-25 105H70C60 165 45 '
    '115 45 85S55 25 85 5z"/><path fill="#5a3a22" d="M65 200h40v34H65z"/>'
)
CAR = (
    '<path fill="#e63946" d="M10 80q0-30 40-32l30-38h90l40 38q40 2 40 32v14H10z"/>'
    '<path fill="#cde7f5" d="M92 20h30v28H70zM132 20h32l28 28h-60z"/>'
    '<circle cx="70" cy="94" r="24" fill="#111"/><circle cx="200" cy="94" r="24" fill="#111"/>'
)
# What moves through each scene: drawing, its size, its path over time and the tone in hertz.
MOTION = {
    "beach": (
        (
            '<path fill="#fff" d="M100 10v130H20z"/><path fill="#ffb703" d="M112 30v110h78z"/>'
            '<path fill="#7b2d26" d="M10 150h200l-30 45H40z"/>'
        ),
        (220, 200),
        ("40+100*t", "250+14*sin(2*t)"),
        440,
    ),
    "city": (CAR, (260, 120), ("250+85*t", "560"), 220),
    "take 1": (BALLOON, (170, 240), ("40+70*t", "300-20*t"), 330),
    "take 2": (BALLOON, (170, 240), ("1000-60*t", "40+12*t"), 335),
    "desert": (CAR, (260, 120), ("1000-105*t", "540"), 390),
    "forest": (
        '<path fill="#1d3557" d="M5 30Q50 0 100 70 150 0 195 30 150 25 100 105 50 25 5 30z"/>',
        (200, 110),
        ("1200-120*t", "90+40*sin(3*t)"),
        550,
    ),
}
DRIVE = {
    "day1/beach.mp4": "beach",
    "day1/city.mp4": "city",
    "day1/mountains-1.mp4": "take 1",
    "day1/mountains-2.mp4": "take 2",
    "day2/desert.mp4": "desert",
    "day2/forest.mp4": "forest",
    "old-copies/beach.mp4": "beach",
    "old-copies/city.mp4": "city",
}

STYLE = """
* { box-sizing: border-box; margin: 0; }
body { width: 1200px; height: 675px; padding: 28px 40px 0; background: #f4f6f8; color: #14202b;
  font-family: FONT; position: relative; overflow: hidden; }
h1 { font-size: 50px; line-height: 60px; letter-spacing: -1px; white-space: nowrap; }
.stage { position: absolute; top: 100px; left: 40px; width: 1120px; height: 430px; display: flex;
  flex-direction: column; align-items: center; justify-content: center; gap: 16px; }
.row { display: flex; gap: 20px; align-items: center; justify-content: center; }
.caption { position: absolute; top: 540px; left: 40px; right: 40px; height: 74px; display: flex;
  flex-direction: column; justify-content: center; font-size: 28px; line-height: 36px; }
.caption b { color: #8a2c00; }
footer { position: absolute; left: 40px; right: 40px; bottom: 14px; display: flex; gap: 10px;
  align-items: center; font-size: 22px; font-weight: 600; color: #34465a; }
footer i { flex: 1; height: 6px; border-radius: 3px; background: #c3ccd6; }
footer i.on { background: #0b6e55; }
footer span:first-child { margin-right: 12px; }
footer span:last-child { margin-left: 12px; }
.shot { position: relative; flex: none; border-radius: 12px; box-shadow: 0 0 0 2px #14202b; }
.shot img { display: block; width: 100%; height: 100%; border-radius: 12px; }
.mark { position: absolute; border: 5px solid #ff9f1c; border-radius: 12px;
  box-shadow: 0 0 0 2px #14202b, inset 0 0 0 2px #14202b; }
.grid { display: grid; grid-template-columns: repeat(4, 265px); gap: 14px 20px; }
.clip { text-align: center; font: 600 20px/28px FONT; }
.clip .shot { width: 265px; height: 149px; margin-bottom: 6px; }
.tag { position: absolute; right: 8px; top: 8px; padding: 2px 12px; border-radius: 8px;
  background: #ff9f1c; color: #14202b; font: 700 22px/32px FONT;
  box-shadow: 0 0 0 2px #14202b; }
.step { flex: none; width: 90px; font-size: 24px; font-weight: 700; text-align: center; }
.step b { display: block; width: 52px; height: 52px; margin: 0 auto 6px; border-radius: 50%;
  background: #0b6e55; color: #fff; font-size: 30px; line-height: 52px; }
.same { font-size: 26px; font-weight: 700; text-align: center; width: 150px; }
.stack { display: flex; flex-direction: column; align-items: center; gap: 14px; }
.terminal { width: 1120px; padding: 24px 28px; border-radius: 12px; background: #101418;
  color: #e8edf2; font: 22px/38px ui-monospace, Menlo, 'DejaVu Sans Mono', monospace;
  box-shadow: 0 0 0 2px #14202b; }
.terminal div { white-space: pre; overflow: hidden; text-overflow: ellipsis; }
.terminal .typed::before { content: "$ "; color: #5ad6ad; }
.terminal .typed { font-weight: 700; color: #fff; }
.terminal .printed { color: #b9c4cf; }
""".replace("FONT", FONT)


def ffmpeg(*args):
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise SystemExit("FFmpeg could not finish a step.\n" + result.stderr.strip())


def draw(page, svg, size, path):
    width, height = size
    page.set_viewport_size({"width": width, "height": height})
    page.set_content(
        "<style>*{margin:0}svg{display:block}</style>"
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">{svg}</svg>'
    )
    page.screenshot(path=path, omit_background=True)


def film(page, folder, root):
    """Film every scene once and lay the clips out like a small drive."""
    for name, scene in SCENES.items():
        title = name.upper()
        width = 56 + 50 * len(title)
        scene += (
            f'<rect x="40" y="590" width="{width}" height="100" rx="16" fill="#101820"/>'
            f'<text x="{40 + width / 2}" y="665" font-size="72" font-weight="800" fill="#fff" '
            f'text-anchor="middle" font-family="{FONT}">{title}</text>'
        )
        moving, size, (x, y), tone = MOTION[name]
        back, front = folder / f"{name}.png", folder / f"{name}-moving.png"
        draw(page, scene, FRAME, back)
        draw(page, moving, size, front)
        ffmpeg(
            *("-loop", 1, "-framerate", 25, "-i", back, "-loop", 1, "-framerate", 25, "-i", front),
            *("-f", "lavfi", "-i", f"sine=frequency={tone}"),
            *("-filter_complex", f"[0][1]overlay=x='{x}':y='{y}'[v]", "-map", "[v]", "-map", "2:a"),
            *("-t", SECONDS, "-c:v", "libx264", "-g", 25, "-pix_fmt", "yuv420p", "-c:a", "aac"),
            # A constant rate gives these plain drawings the file size of a real 720p clip.
            *("-b:v", "8M", "-minrate", "8M", "-maxrate", "8M", "-bufsize", "8M"),
            *("-x264-params", "nal-hrd=cbr", folder / f"{name}.mp4"),
        )
        ffmpeg("-ss", 4, "-i", folder / f"{name}.mp4", "-frames:v", 1, folder / f"{name}.png")
    for path, name in DRIVE.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(folder / f"{name}.mp4", root / path)


@contextmanager
def serving(session, **options):
    with Server(session, **options) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"{server.origin}/#{server.token}"
        finally:
            server.shutdown()
            thread.join()


def photograph(page, *parts, marks=(), pad=0, below=None, across=None):
    """Photograph the area that holds all parts, or its height across a wider element."""
    parts[-1].evaluate("e => e.scrollIntoView({block: 'center'})")
    boxes = [part.bounding_box() for part in parts]
    top = min(b["y"] for b in boxes) - pad
    height = max(b["y"] + b["height"] for b in boxes) + (pad if below is None else below) - top
    if across:
        boxes, pad = [part.bounding_box() for part in across], 0
    left = min(b["x"] for b in boxes) - pad
    width = max(b["x"] + b["width"] for b in boxes) + pad - left
    outlines = []
    for mark in marks:
        # A text line can be as wide as the page. Outline only its words.
        x, y, w, h = mark.evaluate(
            """e => { const words = document.createRange(); words.selectNodeContents(e);
            const b = (e.matches('button, input') ? e : words).getBoundingClientRect();
            return [b.x, b.y, b.width, b.height]; }"""
        )
        outlines.append((x - left, y - top, w, h))
    raw = page.screenshot(clip={"x": left, "y": top, "width": width, "height": height})
    return {"raw": raw, "width": width, "height": height, "marks": outlines}


def screens(page, base, root):
    """Work through the tool like a new user and keep a picture of every step."""
    from playwright.sync_api import expect

    expect.set_options(timeout=20000)
    pictures = {}
    before = {path: (root / path).read_bytes() for path in DRIVE}

    def unchanged():
        if before != {path: (root / path).read_bytes() for path in DRIVE}:
            raise SystemExit("A clip changed where the tour says that none does.")

    def invoke(*args):
        return run(parser().parse_args([*args, "--work-dir", str(base / "work")]))

    def button(name, within=page):
        return within.get_by_role("button", name=name, exact=True)

    def compare(match):
        """Open two clips and show the same moment of both."""
        button("Compare recordings", match).click()
        seen = """() => { const all = [...document.querySelectorAll('.pairPane video')];
            return all.length === 2 && all.every(v => v.readyState >= 2 && !v.seeking); }"""
        page.wait_for_function(seen)
        for place in page.get_by_role("slider").all():
            place.fill("4")
        page.wait_for_function(seen)

    page.set_viewport_size({"width": 760, "height": 1500})
    session = invoke("web", "--workspace", "--volume", VOLUME, "--scan-folder", str(root))
    with serving(session) as url:
        page.goto(url)
        work = page.locator(".work")
        expect(page.locator("#scan")).to_be_enabled()
        pictures["scan"] = photograph(page, work, marks=[page.locator("#scan")])
        page.click("#scan")
        expect(page.locator("#message")).to_contain_text(f"Scanned {len(DRIVE)} clips")
        pictures["scanned"] = photograph(page, work, marks=[page.locator("#message")])
        unchanged()

        page.click("#storage")
        page.get_by_role("combobox", name="Evidence").select_option("visual")
        button("Build queue").click()
        rows = page.locator(".storageRow")
        expect(rows).to_have_count(3)
        beach, takes = rows.filter(has_text="beach"), rows.filter(has_text="mountains")
        reason = beach.get_by_text("Full byte comparison matched.")
        title = beach.get_by_role("heading")
        # The first reason is enough. The others would make the text too small to read.
        pictures["exact"] = photograph(
            page, title, reason, marks=[title, reason], pad=12, below=3, across=[beach]
        )

        page.set_viewport_size({"width": 960, "height": 720})
        panes = page.locator(".pairPane")
        names, videos = panes.locator("h3"), panes.locator("video")
        compare(takes)
        pictures["takes"] = photograph(page, *names.all(), *videos.all(), pad=12)
        sound = page.get_by_role("combobox", name="Pair audio")
        pictures["player"] = photograph(page, button("Play"), sound, marks=[button("Play")], pad=8)
        button("Close", page.locator(".pairReview")).click()

        # Reject both copies. The slides show the last pair.
        for match in (rows.filter(has_text="city"), beach):
            compare(match)
            page.once("dialog", lambda dialog: dialog.accept())
            button("Reject", panes.last).click()
            expect(page.locator(".pairFeedback")).to_contain_text("No files moved")
            button("Keep A").click()
            expect(button("Keep A")).to_be_disabled()
            for side, pane, choice in (
                ("A", panes.first, "keep · held"),
                ("B", panes.last, "reject"),
            ):
                name, video = pane.locator("h3"), pane.locator("video")
                pictures["clip " + side] = photograph(page, name, video, pad=10)
                chosen = pane.get_by_text(choice, exact=True).first
                first, last = button("Keep " + side), button("Reject", pane)
                pictures["mark " + side] = photograph(
                    page, first, last, chosen, marks=[chosen], pad=12
                )
            button("Close", page.locator(".pairReview")).click()
        unchanged()

    clips = {item["path"]: item["id"] for item in invoke("find", "--volume", VOLUME)["items"]}
    invoke("tag", "add", clips["day1/beach.mp4"], "--tag", "sea", "--tag", "boat")
    invoke("reference", clips["day1/beach.mp4"], "--at", "4")
    page.set_viewport_size({"width": 960, "height": 1200})
    # A missing folder is what the tool sees when somebody unplugs the drive.
    away = root.with_name("unplugged")
    root.rename(away)
    with serving(invoke("web", "--library", "--volume", VOLUME), library_only=True) as url:
        page.goto(url)
        page.fill("#filterTags", "sea")
        page.locator("#searchForm .primary").click()
        clip = page.locator(".clip")
        expect(clip).to_have_count(1)
        expect(clip).to_contain_text("Offline")
        words = page.locator("#filterTags")
        pictures["search"] = photograph(
            page,
            page.locator("#searchForm h1"),
            words,
            marks=[words],
            pad=14,
            below=9,
            across=[clip],
        )
        pictures["offline"] = photograph(page, clip, marks=[clip.locator("small").first])
        page.click("#readStill")
        expect(page.locator("#still")).to_be_visible()
        pictures["saved"] = photograph(page, page.locator("#still"))
    away.rename(root)

    page.set_viewport_size({"width": 720, "height": 1500})
    session = invoke("web", "--workspace", "--volume", VOLUME, "--allow-cleanup")
    with serving(session, allow_cleanup=True) as url:
        page.goto(url)
        page.click("#cleanup")
        button("Review batch and whole-clip rejects").click()
        choices = page.locator(".batchEntry").filter(has_text="old-copies").locator("input")
        expect(choices).to_have_count(2)
        for choice in choices.all():
            choice.check()
        page.get_by_role("button", name="Verify selected").click()
        card = page.locator(".batchApproval .planCard").filter(has_text="beach")
        survivor = card.get_by_text("Verified exact survivor")
        pictures["quarantine"] = photograph(
            page, card.locator("h3"), survivor, marks=[survivor], pad=14, across=[card]
        )
        prompt = page.locator(".batchPrompt")
        prompt.locator("input").fill(prompt.locator("code").inner_text())
        button("Quarantine selected").click()
        expect(page.locator("#planNotice")).to_contain_text("2 quarantined")
        card = page.locator("article.planCard").filter(has_text="beach")
        undo = button("Undo cleanup", card)
        pictures["undo"] = photograph(
            page, card.locator(".eyebrow"), undo, marks=[undo], pad=14, across=[card]
        )
        city = page.locator("article.planCard").filter(has_text="city")
        button("Undo cleanup", city).click()
        page.fill("#confirmation", "RESTORE")
        page.press("#confirmation", "Enter")
        expect(page.locator("#planNotice")).to_contain_text("Original restored")
        if (root / "old-copies/city.mp4").read_bytes() != before["old-copies/city.mp4"]:
            raise SystemExit("Undo did not return the same clip.")

    invoke("scan", str(root), "-r", "--volume", VOLUME, "--profile", "light")
    with serving(invoke("web", "--volume", VOLUME, "--allow-purge"), allow_purge=True) as url:
        page.goto(url)
        page.locator(".purgeRow input:enabled").check()
        page.click(".verifySelection")
        card, answer = page.locator(".purgePanel article"), page.locator("#purgeConfirmation")
        last = page.get_by_text("There is no Undo.")
        pictures["purge"] = photograph(
            page, card, last, marks=[card.locator(".keepPath"), answer], pad=16
        )
        button("Cancel").click()
        expect(page.locator(".purgeRow input:enabled")).to_have_count(1)
    return pictures


def first_start(base, root):
    """Return what the first start of the browser workspace prints."""
    command = [sys.executable, "-m", "pyvidsort", "web", "--workspace", "--volume", "Trial"]
    command += ["--scan-folder", str(root), "--work-dir", str(base / "first")]
    checkout = Path(__file__).resolve().parents[1]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True, cwd=checkout) as child:
        try:
            lines = [child.stdout.readline().rstrip() for _ in range(3)]
        finally:
            child.terminate()
    if not all(lines):
        raise SystemExit("The browser workspace did not start.")
    # The link ends with a long key. Its start is enough to recognize the line.
    link, key = lines[1].split("#")
    return [lines[0], f"{link}#{key[:6]}…", lines[2]]


def embed(raw):
    return "data:image/png;base64," + base64.b64encode(raw).decode()


def shot(picture, width, height, marks=True):
    """Fit a picture into a box and outline what the reader should look at."""
    scale = min(width / picture["width"], height / picture["height"])
    outlines = "".join(
        f'<div class="mark" style="left:{x * scale - 10}px;top:{y * scale - 7}px;'
        f'width:{w * scale + 20}px;height:{h * scale + 14}px"></div>'
        for x, y, w, h in picture["marks"]
        if marks
    )
    return (
        f'<div class="shot" style="width:{picture["width"] * scale}px;'
        f'height:{picture["height"] * scale}px"><img src="{embed(picture["raw"])}">{outlines}</div>'
    )


def row(*parts):
    return f'<div class="row">{"".join(parts)}</div>'


def slides(pictures, stills, printed):
    """Return the headline, caption, picture and seconds of every slide."""

    def clips(marks):
        tags = {"old-copies/beach.mp4": "Copy", "old-copies/city.mp4": "Copy"}
        tags.update({"day1/mountains-1.mp4": "Similar", "day1/mountains-2.mp4": "Similar"})
        cells = []
        for path, name in DRIVE.items():
            tag = f'<div class="tag">{tags[path]}</div>' if marks and path in tags else ""
            image = f'<div class="shot"><img src="{embed(stills[name])}">{tag}</div>'
            cells.append(f'<div class="clip">{image}{path}</div>')
        return f'<div class="grid">{"".join(cells)}</div>'

    def stack(width, height, *names):
        """Show pictures one below the other in the same scale."""
        parts = [pictures[name] for name in names]
        scale = min(
            width / max(part["width"] for part in parts),
            (height - 16 * (len(parts) - 1)) / sum(part["height"] for part in parts),
        )
        return lambda marks: [
            shot(part, part["width"] * scale, part["height"] * scale, marks) for part in parts
        ]

    def steps(words, *names):
        shots = stack(960, 418, *names)
        return lambda marks: "".join(
            row(f'<div class="step"><b>{number}</b>{word}</div>', part)
            for number, (word, part) in enumerate(zip(words, shots(marks)), 1)
        )

    def exact(marks):
        beach = {"raw": stills["beach"], "width": 16, "height": 9, "marks": ()}
        pair = row(shot(beach, 360, 190), '<div class="same">same as</div>', shot(beach, 360, 190))
        return pair + shot(pictures["exact"], 1120, 226, marks)

    def offline(marks):
        found = "".join(stack(540, 400, "search", "offline")(marks))
        return row(f'<div class="stack">{found}</div>', shot(pictures["saved"], 540, 400, marks))

    def choices(marks):
        return row(
            *(
                f'<div class="stack">{shot(pictures["clip " + side], 540, 262, marks)}'
                f"{shot(pictures['mark ' + side], 540, 150, marks)}</div>"
                for side in "AB"
            )
        )

    typed = (
        "git clone https://github.com/kurok/pyvidsort.git",
        "cd pyvidsort",
        "python3 -m venv .venv",
        "source .venv/bin/activate",
        "python -m pip install .",
        "mkdir -p ~/pyvidsort-try",
        "pyvidsort web --workspace --volume Trial --scan-folder ~/pyvidsort-try",
    )
    terminal = "".join(
        f'<div class="{kind}">{escape(line)}</div>'
        for kind, lines in (("typed", typed), ("printed", printed))
        for line in lines
    )
    hints = (
        "Put the copies in ~/pyvidsort-try before the last command.<br>"
        "Needs macOS or Linux, Python 3.9 or newer, and FFmpeg."
    )
    careful = "<b>Experimental. Keep a separate backup.</b>"
    return (
        (
            "Too many clips? Some may be copies.",
            "Eight demo clips. Two are copies, two look alike.",
            clips,
            5,
        ),
        (
            "Scan the drive. Nothing on it changes.",
            "The scan only reads. The list stays on your computer.",
            steps(("Click", "Done"), "scan", "scanned"),
            5.5,
        ),
        (
            "It finds exact copies for you.",
            "It compares whole files, not only names or dates.",
            exact,
            5,
        ),
        (
            "Compare similar takes side by side.",
            "The search can miss similar clips. Watch both, with sound.",
            lambda marks: (
                shot(pictures["takes"], 1120, 345, marks)
                + shot(pictures["player"], 1120, 66, marks)
            ),
            5,
        ),
        (
            "Mark what to keep. No file moves.",
            "Keep one, reject one. A mark is only a note.",
            choices,
            5.5,
        ),
        (
            "Find a shot with the drive unplugged.",
            "Keywords and saved pictures stay on your computer.",
            offline,
            5,
        ),
        (
            "Cleanup moves files aside. You can undo it.",
            "Quarantine is on the same drive and frees no space yet.<br>" + careful,
            steps(("Move", "Undo"), "quarantine", "undo"),
            8.5,
        ),
        (
            "Deleting for good is a separate step.",
            "You check what stays, then type a code. There is no undo.<br>" + careful,
            lambda marks: shot(pictures["purge"], 1120, 420, marks),
            8.5,
        ),
        (
            "Try it on a few copies first.",
            hints,
            lambda marks: f'<div class="terminal">{terminal}</div>',
            9,
        ),
    )


def make_slides(page, deck, folder, output):
    """Draw each slide without and with its outlines, then save stills and the animation."""
    page.set_viewport_size({"width": WIDTH, "height": HEIGHT})
    playlist = ["ffconcat version 1.0"]
    for number, (title, caption, picture, seconds) in enumerate(deck, 1):
        words = len(re.sub("<[^>]+>", " ", f"{title} {caption}").split())
        if words / seconds * 60 > WORDS_PER_MINUTE:
            raise SystemExit(f"Slide {number} has {words} words, too many for {seconds} seconds.")
        dots = "".join(
            f'<i class="{"on" if i <= number else ""}"></i>' for i in range(1, len(deck) + 1)
        )
        for state, marks in enumerate((False, True)):
            page.set_content(
                f"<style>{STYLE}</style><h1>{title}</h1><div class=stage>{picture(marks)}</div>"
                f"<div class=caption><p>{caption}</p></div><footer><span>pyvidsort</span>{dots}"
                f"<span>{number} / {len(deck)}</span></footer>"
            )
            overflow = page.evaluate(
                """() => { const stage = document.querySelector('.stage').getBoundingClientRect();
                const inside = [...document.querySelectorAll('.stage *')].every(e => {
                  const r = e.getBoundingClientRect();
                  return r.left >= 30 && r.right <= 1170 && r.top >= stage.top - 6 &&
                    r.bottom <= stage.bottom + 6; });
                return !inside || document.querySelector('h1').scrollWidth > 1120 ||
                  document.querySelector('.caption p').offsetHeight > 74; }"""
            )
            if overflow:
                raise SystemExit(f"Slide {number} does not fit its frame.")
            frame = folder / f"slide-{number}-{state}.png"
            page.screenshot(path=frame)
            time = seconds - PLAIN_SECONDS if marks else PLAIN_SECONDS
            playlist += [f"file {shlex.quote(str(frame))}", f"duration {time:.1f}"]
        ffmpeg(
            *("-i", folder / f"slide-{number}-1.png", "-vf", REDUCE),
            *("-frames:v", 1, "-compression_level", 100, output / f"tour-{number}.png"),
        )
    (folder / "playlist.txt").write_text("\n".join(playlist) + "\n")
    # One picture per change keeps the file small. The last one needs its delay in hundredths.
    ffmpeg(
        *("-f", "concat", "-safe", 0, "-i", folder / "playlist.txt", "-vf", REDUCE),
        *("-fps_mode", "passthrough", "-loop", 0, "-final_delay", round(time * 100)),
        output / "tour.gif",
    )


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument(
        "--output", type=Path, required=True, help="folder for tour.gif and stills"
    )
    output = options.parse_args().output
    for name in ("ffmpeg", "ffprobe"):
        if not shutil.which(name):
            raise SystemExit(f"{name} is missing. On macOS run: brew install ffmpeg")
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise SystemExit("Playwright is missing. Run: python -m pip install playwright") from None
    with tempfile.TemporaryDirectory() as temporary, sync_playwright() as playwright:
        base = Path(temporary).resolve()
        found = doctor(base / "doctor")
        if not (found["ffmpeg_fd_input"] and found["ffprobe_fd_input"]):
            raise SystemExit(
                "This FFmpeg build cannot read an open file. It needs the fd protocol."
            )
        try:
            browser = playwright.chromium.launch(
                headless=True, executable_path=os.getenv("CHROME_PATH"), args=["--lang=en-US"]
            )
        except Error as error:
            raise SystemExit(
                "Chrome did not start. Set CHROME_PATH to its executable or run: "
                "python -m playwright install chromium\n" + error.message.splitlines()[0]
            ) from None
        page = browser.new_page(locale="en-US", device_scale_factor=2)
        page.set_default_timeout(20000)
        clips, root = base / "clips", base / "drive"
        clips.mkdir()
        film(page, clips, root)
        pictures = screens(page, base, root)
        printed = first_start(base, root)
        stills = {name: (clips / f"{name}.png").read_bytes() for name in SCENES}
        output.mkdir(parents=True, exist_ok=True)
        page = browser.new_page(locale="en-US")
        make_slides(page, slides(pictures, stills, printed), base, output)
        browser.close()
    for path in sorted(output.glob("tour*")):
        print(f"{path} {path.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
