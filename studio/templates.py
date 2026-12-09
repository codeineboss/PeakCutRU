"""Templates: how a clip looks. One template holds one choice of each thing: the caption style, font, colours, size
and place, whether the heading shows and where, and the video layout.

Ready-made templates (BUILTIN) can't be changed, only copied. Each account keeps its own list next to them, in
users/<user>/templates.json, plus which template is its default. A clip keeps a copy of its template's look (`look`),
so changing or deleting a template later never changes clips already made."""
import copy
import json
import re
import secrets
import threading
from pathlib import Path

from . import config, ctx

# The fonts a caption can use: the name the renderer knows it by -> the file in studio/fonts
FONTS = {"Poppins ExtraBold": "Poppins-ExtraBold.ttf", "Poppins Black": "Poppins-Black.ttf", "Anton": "Anton-Regular.ttf",
         "Archivo Black": "ArchivoBlack-Regular.ttf", "Bebas Neue": "BebasNeue-Regular.ttf", "Bangers": "Bangers-Regular.ttf",
         "Luckiest Guy": "LuckiestGuy-Regular.ttf", "Lilita One": "LilitaOne-Regular.ttf", "Titan One": "TitanOne-Regular.ttf",
         "Permanent Marker": "PermanentMarker-Regular.ttf", "Righteous": "Righteous-Regular.ttf"}
# how the word being said stands out: grows in its colour, sits in a box of that colour, the said words fill with it, or nothing
ANIMS = {"pop": "Pop", "box": "Box", "fill": "Fill", "none": "Plain"}
LAYOUTS = ("blur", "zoom", "crop", "left", "right", "fit", "split", "gameplay", "podcast")
MAX_OWN = 30

_CAP = {"show": not config.RUSSIAN_PROFILE, "anim": "pop", "font": "Poppins ExtraBold", "color": "FFFFFF", "hi": "FFF000", "key": "FFFFFF", "outline": 7,
        "shadow": False, "size": 132, "per": 3, "upper": True, "pop": 112, "y": None, "bg": False, "bgc": "000000"}
# the heading: its font, text colour, and the rounded box behind it (on or off, and its colour)
_HOOK = {"show": not config.RUSSIAN_PROFILE, "y": None, "font": "Poppins ExtraBold", "color": "0E1014", "bg": True, "bgc": "FFFFFF"}


def _look(cap=None, layout="blur", hook=None, cam=None):
    return {"cap": {**_CAP, **(cap or {})}, "hook": {**_HOOK, **(hook or {})}, "layout": layout, "cam": cam,
            "cam_src": None, "game_src": None}


# the three caption styles from before templates, exactly as they were drawn (render.STYLES had them)
LEGACY = {"bounce": {},
          "hype": {"font": "Anton", "size": 152, "hi": "FF3C3C", "key": "FFD700", "per": 2, "pop": 114},
          "clean": {"size": 100, "hi": "FFD76B", "outline": 5, "upper": False, "per": 4, "pop": 106}}
LEGACY_NAMES = {"bounce": "Bounce", "hype": "Hype", "clean": "Clean"}
LAYOUT_NAMES = {"blur": "Full + blur", "zoom": "Zoomed in", "crop": "Fill the screen", "left": "Fill, keep the left side",
                "right": "Fill, keep the right side", "fit": "Full frame on black", "split": "Split screen (two people)",
                "gameplay": "Gameplay + facecam in the corner", "podcast": "Podcast split (follows the camera)"}

BUILTIN = [
    {"id": "b-black", "name": "Чёрный фон", "look": _look({"show": False}, layout="fit", hook={"show": False})},
    {"id": "b-bounce", "name": "Bounce", "look": _look(LEGACY["bounce"])},
    {"id": "b-hype", "name": "Hype", "look": _look(LEGACY["hype"])},
    {"id": "b-clean", "name": "Clean", "look": _look(LEGACY["clean"])},
    {"id": "b-box", "name": "Box", "look": _look({"anim": "box", "font": "Poppins Black", "size": 118, "hi": "FF2E63",
                                                  "outline": 0, "shadow": True, "per": 3})},
    {"id": "b-fill", "name": "Fill", "look": _look({"anim": "fill", "font": "Titan One", "size": 112, "hi": "4ADE80",
                                                    "outline": 8, "upper": False, "per": 4})},
    {"id": "b-word", "name": "One word", "look": _look({"font": "Luckiest Guy", "size": 172, "hi": "FFE600", "outline": 9, "per": 1, "pop": 108})},
    {"id": "b-minimal", "name": "Minimal", "look": _look({"anim": "none", "size": 80, "outline": 0, "shadow": True,
                                                          "upper": False, "per": 5, "y": 76}, hook={"show": False})},
    {"id": "b-full", "name": "Full screen", "look": _look(LEGACY["hype"], layout="crop")},
    {"id": "b-podcast", "name": "Podcast split", "look": _look(LEGACY["bounce"], layout="podcast")},
    {"id": "b-cam", "name": "Cam on top", "look": _look(LEGACY["bounce"], layout="crop", cam={"x": 0, "y": 0, "w": 100, "h": 40})},
]
# Clean exports differ by framing and camera placement, not caption decoration.
BUILTIN += [
    {"id": "b-game-top", "name": "Игра и камера сверху", "look": _look(layout="crop", cam={"x": 0, "y": 0, "w": 100, "h": 30})},
    {"id": "b-game-bottom", "name": "Игра и камера снизу", "look": _look(layout="crop", cam={"x": 0, "y": 70, "w": 100, "h": 30})},
    {"id": "b-game-corner", "name": "Игра и камера в углу", "look": _look(layout="crop", cam={"x": 62, "y": 3, "w": 35, "h": 22})},
    {"id": "b-split", "name": "Два собеседника", "look": _look(layout="split")},
]
CATALOG = {
    "b-black": ("Весь исходный кадр без обрезки. Свободное место сверху, снизу или по бокам остаётся чёрным.", "Видео целиком; дальнейший монтаж в CapCut.", False),
    "b-bounce": ("Весь горизонтальный кадр по центру; свободное место заполняет его размытая копия.", "Разговоры и реакции, когда важно сохранить края кадра.", False),
    "b-full": ("Видео заполняет вертикальный экран. Боковые части горизонтального кадра обрезаются.", "Крупный план в центре кадра.", False),
    "b-game-top": ("Отдельно выбранная камера сверху, игровой кадр снизу. Оба участка могут обрезаться по краям.", "Реакция стримера и игровой момент одновременно.", True),
    "b-game-bottom": ("Игровой кадр сверху, отдельно выбранная камера снизу. Оба участка могут обрезаться по краям.", "Важные детали игры в верхней части экрана.", True),
    "b-game-corner": ("Игра занимает экран, выбранная камера поверх неё справа сверху. Камера закрывает часть игры.", "Игровые клипы с небольшой камерой.", True),
    "b-split": ("Левая половина исходника сверху, правая снизу. Кадрирование фиксированное, без слежения за лицами.", "Два участника, которые остаются по разные стороны кадра.", False),
}
DEFAULT_ID = "b-black" if config.RUSSIAN_PROFILE else "b-bounce"
_BY_ID = {t["id"]: t for t in BUILTIN}

_lock = threading.RLock()
_mem: dict = {}


def _hex(v, d):
    v = str(v or "").strip().lstrip("#").upper()
    return v if re.fullmatch(r"[0-9A-F]{6}", v) else d


def _num(v, lo, hi, d):
    try:
        return max(lo, min(hi, int(round(float(v)))))
    except (TypeError, ValueError):
        return d


def _pct(v):
    """A place on the screen, as a share of its height (5 to 95), or None for the layout's own place."""
    if v in (None, "", "auto"):
        return None
    try:
        return max(5.0, min(95.0, round(float(v), 1)))
    except (TypeError, ValueError):
        return None


def clean_look(raw) -> dict:
    """A look, tidied: every value known and in range. Anything missing or broken takes the Bounce value."""
    raw = raw if isinstance(raw, dict) else {}
    c = raw.get("cap") if isinstance(raw.get("cap"), dict) else {}
    h = raw.get("hook") if isinstance(raw.get("hook"), dict) else {}
    cap = {"show": bool(c.get("show", True)), "anim": c.get("anim") if c.get("anim") in ANIMS else _CAP["anim"],
           "font": c.get("font") if c.get("font") in FONTS else _CAP["font"],
           "color": _hex(c.get("color"), _CAP["color"]), "hi": _hex(c.get("hi"), _CAP["hi"]),
           "key": _hex(c.get("key"), _hex(c.get("color"), _CAP["key"])),
           "outline": _num(c.get("outline"), 0, 14, _CAP["outline"]), "shadow": bool(c.get("shadow")),
           "size": _num(c.get("size"), 60, 200, _CAP["size"]), "per": _num(c.get("per"), 1, 5, _CAP["per"]),
           "upper": bool(c.get("upper", _CAP["upper"])),
           "pop": _num(c.get("pop"), 100, 120, _CAP["pop"]), "y": _pct(c.get("y")),
           "bg": bool(c.get("bg")), "bgc": _hex(c.get("bgc"), _CAP["bgc"])}
    hook = {"show": bool(h.get("show", True)), "y": _pct(h.get("y")),
            "font": h.get("font") if h.get("font") in FONTS else _HOOK["font"], "color": _hex(h.get("color"), _HOOK["color"]),
            "bg": bool(h.get("bg", True)), "bgc": _hex(h.get("bgc"), _HOOK["bgc"])}
    hook["outline"] = _num(h.get("outline"), 0, 14, 0 if hook["bg"] else 6)     # a black edge round the letters
    hook["size"] = _num(h.get("size"), 60, 160, 96)                                # 96: the classic heading's size
    hook["upper"] = bool(h.get("upper"))
    if config.RUSSIAN_PROFILE:
        # Speech remains available for selecting moments; exports are clean for CapCut.
        cap["show"] = hook["show"] = False
    from . import facecam
    # drawn by hand on the video (shares of its frame): where the cam is in the stream (None: found by AI), and the
    # part of the video to show (None: all of it)
    cs = raw.get("cam_style") if isinstance(raw.get("cam_style"), dict) else {}
    # the cam's look: rounded corners (radius as % of the box's shorter side: 50 is fully round), and a border
    cam_style = {"r": _num(cs.get("r"), 0, 50, 0), "bw": _num(cs.get("bw"), 0, 24, 0), "bc": _hex(cs.get("bc"), "FFFFFF")}
    layout = raw.get("layout") if raw.get("layout") in LAYOUTS else "blur"
    cam = None if layout == "podcast" else _cam(raw.get("cam"))     # the podcast split places the people itself
    return {"cap": cap, "hook": hook, "cam": cam, "cam_style": cam_style, "cam_src": facecam.clean(raw.get("cam_src")),
            "game_src": facecam.clean(raw.get("game_src")),
            "layout": layout}


def _cam(v):
    """Where the streamer's camera goes in the clip: {"x", "y", "w", "h"} as shares of the 9:16 frame (0-100), or None."""
    if not isinstance(v, dict):
        return None
    try:
        w, h = max(15.0, min(100.0, float(v["w"]))), max(8.0, min(100.0, float(v["h"])))
        x, y = max(0.0, min(100.0 - w, float(v["x"]))), max(0.0, min(100.0 - h, float(v["y"])))
    except (KeyError, TypeError, ValueError):
        return None
    return {"x": round(x, 1), "y": round(y, 1), "w": round(w, 1), "h": round(h, 1)}


def legacy(style="bounce", layout="blur") -> dict:
    """The look of a clip made before templates, from its caption style and layout."""
    return _look(LEGACY.get(style, LEGACY["bounce"]), layout if layout in LAYOUTS else "blur")


def _name(v):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f<>{}]+", " ", str(v or ""))).strip()[:40]


def _file():
    return config.user_dir(ctx.uid()) / "templates.json"


def _read() -> dict:
    u = ctx.uid()
    got = _mem.get(u)
    if got is None:
        try:
            raw = json.loads(_file().read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            raw = {}
        own = []
        for t in raw.get("list") or []:
            if isinstance(t, dict) and re.fullmatch(r"t-[0-9a-f]{8}", str(t.get("id", ""))):
                own.append({"id": t["id"], "name": _name(t.get("name")) or "My style", "look": clean_look(t.get("look"))})
        got = {"list": own[:MAX_OWN], "default": str(raw.get("default") or "")}
        _mem[u] = got
    return copy.deepcopy(got)


def _write(data: dict):
    with _lock:
        f = _file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(f)
        _mem[ctx.uid()] = copy.deepcopy(data)
    ctx.bump()


def all_templates() -> dict:
    """Everything the Templates page and the pickers need: ready-made ones first, then the account's own."""
    from . import render                 # (render uses this module, so it is fetched here)
    d = _read()
    def hq(t):
        meta = CATALOG.get(t["id"])
        return dict(t, look=clean_look(t["look"]), hq=render.needed_height(t["look"]) > 1080,
                    curated=bool(meta), description=meta[0] if meta else "Сохранённое оформление: параметры можно изменить в редакторе.",
                    purpose=meta[1] if meta else "Ваши настройки оформления.", manual_camera=meta[2] if meta else bool(t["look"].get("cam")))
    return {"builtin": [hq(dict(t, builtin=True)) for t in copy.deepcopy(BUILTIN)], "own": [hq(t) for t in d["list"]],
            "default": default_id(d), "fonts": dict(FONTS), "anims": ANIMS, "layouts": LAYOUT_NAMES,
            # how big each font's letters are for its caption size, so the browser preview matches the clip
            "em": {n: round(render._Font.get(n).em(1), 4) for n in FONTS},
            "hk": {n: round(render.hook_scale(n), 4) for n in FONTS},
            "sample_cam": _sample_cam_quiet(), "sample_v": sample_v(), "sample": sample_info()}


def _sample_cam_quiet():
    f = config.user_dir(ctx.uid()) / "style-sample-cam.json"      # only what's already known: never slows the page
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("cam") if f.is_file() else None
    except Exception:  # noqa: BLE001
        return None


def default_id(d=None) -> str:
    d = d or _read()
    ids = {t["id"] for t in d["list"]} | set(_BY_ID)
    return d["default"] if d["default"] in ids else DEFAULT_ID


def get(tid):
    """A template by id (ready-made or the account's own), or None."""
    if tid in _BY_ID:
        return copy.deepcopy(_BY_ID[tid])
    if not tid or ctx.uid_or_none() is None:
        return None
    return next((t for t in _read()["list"] if t["id"] == tid), None)


def pick(tid=None, creator=None):
    """(template id, look) for new clips: the one asked for, else the streamer's, else the account's default."""
    for t in (tid, (creator or {}).get("template")):
        got = get(t) if t else None
        if got:
            return got["id"], clean_look(got["look"])
    if ctx.uid_or_none() is None:
        return DEFAULT_ID, clean_look(_BY_ID[DEFAULT_ID]["look"])
    d = default_id()
    return d, clean_look(get(d)["look"])


def add(data: dict) -> dict:
    d = _read()
    if len(d["list"]) >= MAX_OWN:
        raise ValueError(f"You can keep up to {MAX_OWN} styles. Delete one to make room.")
    name = _name(data.get("name")) or "My style"
    t = {"id": "t-" + secrets.token_hex(4), "name": name, "look": clean_look(data.get("look"))}
    d["list"].append(t)
    if data.get("default"):
        d["default"] = t["id"]
    _write(d)
    return t


def edit(tid: str, data: dict) -> dict:
    d = _read()
    t = next((x for x in d["list"] if x["id"] == tid), None)
    if not t:
        raise KeyError("No such template")
    if "name" in data:
        t["name"] = _name(data["name"]) or t["name"]
    if "look" in data:
        t["look"] = clean_look(data["look"])
    _write(d)
    return t


def drop(tid: str):
    d = _read()
    if not any(x["id"] == tid for x in d["list"]):
        raise KeyError("No such template")
    d["list"] = [x for x in d["list"] if x["id"] != tid]
    if d["default"] == tid:
        d["default"] = ""
    _write(d)


def set_default(tid: str):
    if not get(tid):
        raise KeyError("No such template")
    d = _read()
    d["default"] = tid
    _write(d)


def for_legacy(style, layout) -> str:
    """The template that draws clips the way a streamer's old caption style and layout did: a ready-made one when
    there is one, otherwise one made for it in the account's list (once; the same look is reused)."""
    style = style if style in LEGACY else "bounce"
    layout = layout if layout in LAYOUTS else "blur"
    if layout == "blur":
        return "b-" + style
    if style == "hype" and layout == "crop":
        return "b-full"
    look = clean_look(legacy(style, layout))
    d = _read()
    same = next((t for t in d["list"] if t["look"] == look), None)
    if same:
        return same["id"]
    if len(d["list"]) >= MAX_OWN:
        return "b-" + style
    return add({"name": f"{LEGACY_NAMES[style]} · {LAYOUT_NAMES[layout]}", "look": look})["id"]


SAMPLE_SECONDS = 10


def _job_sources(j) -> list:
    """The files of one video or recording the previews can be cut from: the whole video, else its clips' footage,
    else the pieces of its recording (longest first)."""
    out = [j.get("source_path")] + [c.get("src") for c in reversed(j.get("clips") or []) if c.get("status") == "done"]
    buf = Path(j.get("dir") or "") / "buffer"
    # a recording still going: only its finished clips (the pieces being written now come out broken)
    if j.get("dir") and buf.is_dir() and j.get("status") != "live":
        out += [str(p) for p in sorted(buf.glob("*.ts"), key=lambda p: -p.stat().st_size)[:4]]
    return [x for x in out if x and Path(x).is_file()]


def sample_videos() -> list:
    """The account's videos and recordings that previews can play, newest first."""
    from . import creators, jobs
    picked = _picked()
    out = []
    for j in jobs.list_jobs():
        if not _job_sources(j):
            continue
        c = creators.get(j["creator"]) if j.get("creator") else None
        out.append({"id": j["id"], "title": j.get("title") or (j.get("source") or {}).get("name") or "Video", "kind": j.get("kind"),
                    "streamer": c["name"] if c else "", "created": j.get("created"), "picked": j["id"] == picked,
                    "live": j.get("status") == "live",        # recording right now (a past stream is just a recording)
                    "thumb": j.get("thumbUrl") or (f"/media/{j['id']}/thumb.jpg" if j.get("thumb") else f"/api/templates/videos/{j['id']}/thumb.jpg")})
        if len(out) >= 40:
            break
    return out


def video_thumb(job_id: str):
    """A picture of a video or recording for the list (made once from its footage), or None."""
    import subprocess
    from . import jobs, media
    j = next((x for x in jobs.list_jobs() if x["id"] == job_id), None)
    if not j:
        return None
    out = Path(j["dir"]) / "style-thumb.jpg"
    if out.is_file():
        return out
    for src in _job_sources(j)[:3]:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1", "-i", src, "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "5", str(out)],
                       capture_output=True, timeout=60, creationflags=media.NO_WINDOW)
        if out.is_file() and out.stat().st_size > 1000:
            return out
    return None


def _picked() -> str:
    f = config.user_dir(ctx.uid()) / "style-sample-pick.txt"
    return f.read_text(encoding="utf-8").strip() if f.is_file() else ""


def pick_sample(job_id: str):
    """Previews play this video or recording from now on (made again now)."""
    from . import jobs
    j = next((x for x in jobs.list_jobs() if x["id"] == job_id), None)
    if not j or not _job_sources(j):
        raise KeyError("That video can't be used for previews.")
    with _sample_lock:
        d = config.user_dir(ctx.uid())
        (d / "style-sample-pick.txt").write_text(job_id, encoding="utf-8")
        for n in ("style-sample.txt", "style-sample-cam.json"):
            (d / n).unlink(missing_ok=True)
        sample()
        ctx.bump()
        return _sample_cam_quiet() if config.RUSSIAN_PROFILE else sample_cam()


def sample_v() -> int:
    """Changes when the preview video does (so pages fetch the new one)."""
    f = config.user_dir(ctx.uid()) / "style-sample.mp4"
    return f.stat().st_mtime_ns // 1_000_000 if f.is_file() else 0


SAMPLE_VERSION = 2
DEMO_KEY = "illustration-v2"
DEMO_CAM = {"x": 16 / 640, "y": 192 / 360, "w": 156 / 640, "h": 144 / 360}
_sample_lock = threading.RLock()


def _sample_probe(path):
    import subprocess
    from . import media
    data = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                     "stream=width,height:format=duration", "-of", "json", str(path)],
                                    capture_output=True, timeout=10, creationflags=media.NO_WINDOW, check=True).stdout)
    stream = data["streams"][0]
    return {"width": int(stream["width"]), "height": int(stream["height"]), "duration": round(float(data["format"]["duration"]), 3)}


def sample_info():
    """Safe description only; never reveal an original path or start a model."""
    d = config.user_dir(ctx.uid())
    try:
        meta = json.loads((d / "style-sample-info.json").read_text(encoding="utf-8"))
        if (d / "style-sample.mp4").is_file() and meta.get("version") == SAMPLE_VERSION:
            return {**{k: meta[k] for k in ("kind", "width", "height", "duration", "version", "label")}, "has_camera": bool(_sample_cam_quiet())}
    except (OSError, ValueError, KeyError):
        pass
    return {"kind": "demo", "width": 640, "height": 360, "duration": SAMPLE_SECONDS, "version": SAMPLE_VERSION,
            "label": "Учебный пример: игра и камера. Без звука.", "has_camera": False}


def _demo_frames(folder):
    """Our own illustrated footage: visible edges, game action and a known camera rectangle."""
    import math
    from PIL import Image, ImageDraw, ImageFont
    font = lambda size: ImageFont.truetype(str(config.ROOT / "studio" / "fonts" / "NotoSans-Bold.ttf"), size)
    for frame in range(24):
        image = Image.new("RGB", (640, 360), "#173b77")
        draw = ImageDraw.Draw(image)
        draw.rectangle((4, 4, 635, 355), outline="#ffffff", width=4)
        # Distinct edge markers show what centre, left and right crops discard.
        draw.rectangle((10, 12, 84, 162), fill="#00c2a8")
        draw.rectangle((555, 12, 629, 162), fill="#a449df")
        draw.text((18, 25), "ЛЕВО", fill="white", font=font(15))
        draw.text((559, 25), "ПРАВО", fill="white", font=font(14))
        draw.polygon([(90, 240), (185, 84), (278, 240)], fill="#208eac")
        draw.polygon([(360, 240), (468, 60), (571, 240)], fill="#295c9e")
        draw.rectangle((180, 250, 548, 340), fill="#2d6b4a")
        for x in range(180, 550, 25):
            draw.line((x, 250, x - 65, 340), fill="#54a375", width=1)
        draw.text((238, 20), "ИГРОВОЙ КАДР", fill="white", font=font(19))
        draw.rounded_rectangle((242, 48, 400, 76), radius=5, fill="#0d213d")
        draw.text((264, 50), "СЧЁТ  12 : 08", fill="#ffdc5a", font=font(16))
        # A subject and moving ball remain obvious even in a small style thumbnail.
        x = 324 + int(38 * math.sin(frame * math.tau / 24))
        draw.ellipse((x - 15, 135, x + 15, 165), fill="#ffdc5a")
        draw.rounded_rectangle((x - 20, 165, x + 20, 226), radius=7, fill="#f34f63")
        draw.line((x - 10, 226, x - 23, 255), fill="#ffffff", width=9)
        draw.line((x + 10, 226, x + 25, 255), fill="#ffffff", width=9)
        draw.ellipse((430 - frame * 3, 220, 448 - frame * 3, 238), fill="#ffed9b", outline="white", width=2)
        # Explicitly drawn camera: these fractional bounds are also supplied to previews.
        draw.rectangle((16, 192, 172, 336), fill="#ffd087", outline="white", width=3)
        draw.rectangle((20, 196, 168, 218), fill="#a83356")
        draw.text((35, 197), "КАМЕРА", fill="white", font=font(14))
        draw.rounded_rectangle((44, 290, 144, 332), radius=16, fill="#663fc4")
        draw.ellipse((61, 229, 127, 295), fill="#ffb58b", outline="#643626", width=3)
        draw.arc((61, 224, 127, 277), 180, 355, fill="#55302b", width=14)
        draw.ellipse((77, 253, 81, 259), fill="#182c50")
        draw.ellipse((108, 253, 112, 259), fill="#182c50")
        draw.arc((81, 266, 109, 282), 5, 175, fill="#8b394a", width=3)
        image.save(folder / f"frame{frame:02d}.png")


def sample() -> tuple:
    with _sample_lock:
        return _make_sample()


def _make_sample() -> tuple:
    """A silent ten-second copy, preserving the chosen video's full frame and aspect ratio."""
    import subprocess
    import tempfile
    from . import jobs, media
    d = config.user_dir(ctx.uid())
    d.mkdir(parents=True, exist_ok=True)
    mp4, jpg, made, blur = d / "style-sample.mp4", d / "style-sample.jpg", d / "style-sample.txt", d / "style-sample-blur.jpg"
    info = d / "style-sample-info.json"
    picked, cands = _picked(), []
    for job in jobs.list_jobs():
        if job["id"] == picked:
            cands = _job_sources(job) + cands
        else:
            cands += _job_sources(job)[:2]
        if len(cands) >= 12 and not picked:
            break
    cands = list(dict.fromkeys(cands))[:12]
    was = made.read_text(encoding="utf-8") if made.is_file() else ""
    try:
        cache_meta = json.loads(info.read_text(encoding="utf-8"))
        current_version = cache_meta.get("version", 0)
    except (OSError, ValueError):
        current_version, cache_meta = 0, {}
    if mp4.is_file() and mp4.stat().st_size > 20000 and jpg.is_file() and blur.is_file() and info.is_file():
        if current_version == SAMPLE_VERSION and ((was == DEMO_KEY and cache_meta.get("attempts", []) == cands) or (was not in ("colours", DEMO_KEY) and Path(was).is_file())):
            return mp4, jpg
    tmp = d / "style-sample.tmp.mp4"

    def make(inp):
        tmp.unlink(missing_ok=True)
        process = subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", *inp, "-an", "-vf",
                                  "scale=640:640:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,fps=24",
                                  "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
                                  "-movflags", "+faststart", str(tmp)], capture_output=True, timeout=120, creationflags=media.NO_WINDOW)
        return process.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 20000

    ok, key = False, DEMO_KEY
    for source in cands:
        try:
            duration = _sample_probe(source)["duration"]
            if duration < 3:
                continue
            start = max(0., min(duration * .3, duration - SAMPLE_SECONDS - 1)) if duration > SAMPLE_SECONDS + 2 else 0.
            if make(["-ss", f"{start:.1f}", "-t", str(SAMPLE_SECONDS), "-i", source]):
                ok, key = True, source
                break
        except (ValueError, KeyError, subprocess.SubprocessError, OSError):
            continue
    if not ok:
        with tempfile.TemporaryDirectory(prefix="style-demo-", dir=config.TMP_DIR) as frames:
            frames = Path(frames)
            _demo_frames(frames)
            if not make(["-stream_loop", "-1", "-framerate", "24", "-i", str(frames / "frame%02d.png"), "-t", str(SAMPLE_SECONDS)]):
                raise RuntimeError("Не удалось создать учебный пример стилей.")
    tmp.replace(mp4)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mp4), "-frames:v", "1", "-q:v", "4", str(jpg)],
                   capture_output=True, timeout=30, creationflags=media.NO_WINDOW, check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(jpg), "-vf",
                    "scale=96:54,boxblur=6:2,eq=brightness=-0.14:saturation=1.15,scale=320:180", "-q:v", "5", str(blur)],
                   capture_output=True, timeout=30, creationflags=media.NO_WINDOW, check=True)
    made.write_text(key, encoding="utf-8")
    info.write_text(json.dumps({**_sample_probe(mp4), "version": SAMPLE_VERSION, "attempts": cands, "kind": "demo" if key == DEMO_KEY else "video",
                               "label": "Учебный пример: игра и камера. Без звука." if key == DEMO_KEY else "Ваше видео: полный кадр. Проверка без звука."}, ensure_ascii=False), encoding="utf-8")
    if key == DEMO_KEY:
        (d / "style-sample-cam.json").write_text(json.dumps({"cam": DEMO_CAM}), encoding="utf-8")
    elif key != was:
        (d / "style-sample-cam.json").unlink(missing_ok=True)
    ctx.bump()
    return mp4, jpg

def sample_cam():
    """Where the streamer's cam is in the preview video (so previews show the real cam in a style's cam box), or None."""
    from . import facecam
    d = config.user_dir(ctx.uid())
    f, mp4 = d / "style-sample-cam.json", d / "style-sample.mp4"
    if f.is_file():
        try:
            return json.loads(f.read_text(encoding="utf-8")).get("cam")
        except Exception:  # noqa: BLE001
            pass
    if not mp4.is_file():
        return None
    src = (d / "style-sample.txt").read_text(encoding="utf-8") if (d / "style-sample.txt").is_file() else ""
    if src == DEMO_KEY:
        f.write_text(json.dumps({"cam": DEMO_CAM}), encoding="utf-8")
        return copy.deepcopy(DEMO_CAM)
    try:      # looked for in the full video it was cut from: the preview itself is too small to read well
        cam = facecam.find([src if src != "colours" and Path(src).is_file() else mp4], 12)
    except Exception:  # noqa: BLE001
        cam = None
    f.write_text(json.dumps({"cam": cam}), encoding="utf-8")
    return cam


def label(tid) -> str:
    t = get(tid)
    return t["name"] if t else ""
