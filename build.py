"""Builds the portfolio site from your Obsidian notes + photo folders.
Run:  python build.py        (one-time setup: pip install pillow; ffmpeg is optional, see below)
"""
import json, re, shutil, subprocess
from datetime import datetime
from pathlib import Path
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None  # your own big photos and panoramas are fine

SITE_DIR = Path(__file__).parent  # the folder this script is in

# ---- YOUR TWO FOLDERS ----
NOTES_DIR  = Path(r"C:\Users\photo\Documents\Henry's Sync Vault\Portfolio")  # one .md note per project
PHOTOS_DIR = SITE_DIR  # one folder per project (named like its note), next to this script
# ------------------------------
FFMPEG = r"C:\Users\photo\Documents\App Files\FFmpeg\bin\ffmpeg.exe"  # makes video thumbnails; if missing, ffmpeg on your PATH is tried
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTS = {".mp4", ".webm", ".m4v"}  # .mov often won't play outside Safari - export as .mp4


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def resize(src, dst, size):
    """Save a JPG with its long edge at `size` px (skips if it already exists)."""
    if dst.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    im = ImageOps.exif_transpose(Image.open(src))
    im.thumbnail((size, size))
    im.convert("RGB").save(dst, quality=85)


def grab_frame(video, dst):
    """Saves a still from a video as its poster/thumbnail, using ffmpeg."""
    if dst.exists():
        return
    exe = FFMPEG if Path(FFMPEG).exists() else shutil.which("ffmpeg")
    if not exe:
        print(f"  ! ffmpeg not found, so no thumbnail for {video.name} (check the FFMPEG path at the top of build.py)")
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([exe, "-y", "-loglevel", "error", "-ss", "1", "-i", str(video),
                    "-frames:v", "1", "-vf", "scale='min(2000,iw)':-2", str(dst)])
    if not dst.exists():
        print(f"  ! ffmpeg couldn't make a thumbnail for {video.name}")


def embed_url(url):
    """Turns a YouTube or Vimeo link into its embeddable address."""
    m = re.search(r"(?:youtu\.be/|youtube\.com/watch\?v=)([\w-]+)", url)
    if m:
        return "https://www.youtube.com/embed/" + m.group(1)
    m = re.search(r"vimeo\.com/(\d+)", url)
    return "https://player.vimeo.com/video/" + m.group(1) if m else ""


def parse_location(text):
    """'44.8083° N, 20.4244° E' or '44.8083, 20.4244' -> (lat, lng); (None, None) if it can't be read."""
    nums = re.findall(r"-?\d+(?:\.\d+)?", text)
    if len(nums) != 2:
        return None, None
    lat, lng = float(nums[0]), float(nums[1])
    letters = re.findall(r"[NSEW]", text.upper())
    if "S" in letters:
        lat = -abs(lat)
    if "W" in letters:
        lng = -abs(lng)
    return lat, lng


def taken_at(path):
    """When a photo was taken (EXIF), else the file's modified time. Sorts as text, newest = largest."""
    try:
        with Image.open(path) as im:
            taken = im.getexif().get_ifd(0x8769).get(36867) or im.getexif().get(306)  # DateTimeOriginal / DateTime
        if taken:
            return str(taken)
    except Exception:
        pass
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y:%m:%d %H:%M:%S")


def find_map(photos, wanted):
    """The map image: the file named by `map:` (extension optional), or else a file called map or maps (.jpg/.png/.webp)."""
    wanted = wanted.strip().strip("\"'[]!").lower()
    for p in photos:
        if not p["video"] and wanted in (p["full"].lower(), Path(p["full"]).stem.lower()):
            return p
    return next((p for p in photos if not p["video"] and re.fullmatch(r"maps?", Path(p["full"]).stem.lower())), None)


def read_note(path):
    """Returns (frontmatter dict, description text). Handles `type: a, b` and Obsidian's list format."""
    text = path.read_text(encoding="utf-8")
    meta, body, key = {}, text, None
    m = re.match(r"---\s*\n(.*?)\n---\s*\n?(.*)", text, re.S)
    if m:
        body = m.group(2)
        for line in m.group(1).splitlines():
            if line.strip().startswith("- ") and key:
                meta[key] = (meta[key] + "," if meta[key] else "") + line.strip()[2:]
            elif ":" in line:
                key, val = line.split(":", 1)
                key = key.strip().lower()
                meta[key] = val.strip().strip("[]")
    body = re.sub(r"!\[\[.*?\]\]|!\[.*?\]\(.*?\)", "", body)  # drop embedded images
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return meta, body


projects = []
for note in sorted(NOTES_DIR.glob("*.md")):
    meta, body = read_note(note)
    if meta.get("publish", "true").lower() == "false" or meta.get("draft", "false").lower() == "true":
        continue  # hidden: `publish: false` or `draft: true`
    slug = slugify(note.stem)
    src = PHOTOS_DIR / meta.get("folder", note.stem)
    all_files = sorted(p for p in src.iterdir() if p.suffix.lower() in PHOTO_EXTS | VIDEO_EXTS) if src.is_dir() else []
    video_stems = {f.stem for f in all_files if f.suffix.lower() in VIDEO_EXTS}
    # a photo named like a video (clip.jpg next to clip.mp4) is that video's thumbnail, not a separate photo
    files = [f for f in all_files if f.suffix.lower() in VIDEO_EXTS or f.stem not in video_stems]
    if not src.is_dir():
        print(f"  ! folder not found for '{note.stem}': {src}")
    elif not files:
        print(f"  ! folder is empty (no jpg/png/webp/mp4/webm): {src}")

    photos = []
    for f in files:
        jpg = f.stem + ".jpg"
        out = SITE_DIR / "photos" / slug
        is_video = f.suffix.lower() in VIDEO_EXTS
        source = f
        if is_video:  # thumbnail: a same-named photo if there is one, otherwise a frame grabbed with ffmpeg
            sibling = next((q for q in all_files if q.stem == f.stem and q.suffix.lower() in PHOTO_EXTS), None)
            if not sibling:
                grab_frame(f, out / "web" / jpg)
            source = sibling or out / "web" / jpg
        if source.exists():
            resize(source, out / "web" / jpg, 2000)    # shown on the project page
            resize(source, out / "thumb" / jpg, 600)   # shown on the homepage
            resize(source, NOTES_DIR / "_thumbs" / slug / jpg, 400)  # small copy for Obsidian
        full = out / "full" / f.name                   # original, opened on click
        if not full.exists():
            full.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, full)
            if full.stat().st_size > 90_000_000:
                print(f"  ! {f.name} is over 90MB - GitHub rejects files over 100MB")
        photos.append({"img": jpg if source.exists() else "", "full": f.name, "video": is_video})

    pins = {}  # pins.txt in the photo folder: one "filename: x, y" line per pinned photo (percent of the map)
    if (src / "pins.txt").exists():
        for line in (src / "pins.txt").read_text(encoding="utf-8").splitlines():
            try:
                name, xy = line.rsplit(":", 1)
                pins[name.strip()] = [float(v) for v in xy.split(",")]
            except ValueError:
                pass
    for p in photos:
        if p["full"] in pins:
            p["pin"] = pins[p["full"]]

    types = [t.strip().lower() for t in meta.get("type", "").split(",") if t.strip()]
    thumb = meta.get("thumbnail", "")  # optional: filename of the homepage thumbnail
    if "video" in types and not thumb:  # video projects: a photo named thumbnail.jpg (etc.) is picked up automatically
        thumb = next((p["full"] for p in photos if Path(p["full"]).stem.lower() == "thumbnail"), "")
    cover = next((p for p in photos if p["full"] == thumb and p["img"]), None) or next((p for p in photos if p["img"]), None)
    map_item = find_map(photos, meta.get("map", ""))
    if meta.get("map") and not map_item:
        print(f"  ! map '{meta['map']}' not found in {src}")
    elif map_item:
        print(f"  map image: {map_item['full']}")
    elif "mapping" in types:
        print(f"  ! '{note.stem}' is type mapping but no map image was found (set `map:` or name the file map.jpg or maps.jpg)")
    if map_item:  # picture-map project: the map image is shown as the map, and is the homepage cover by default
        photos.remove(map_item)
        if not thumb:
            cover = map_item
    if "video" in types and cover and not cover["video"] and cover["full"] == thumb:
        photos.remove(cover)  # video projects: the thumbnail photo is only used on the homepage, not the project page
    else:
        photos.sort(key=lambda p: p["full"] != thumb)  # otherwise the thumbnail photo goes first; the rest keep order

    lat, lng = parse_location(meta.get("location", ""))  # e.g. "36.27, -121.81" or "44.8083° N, 20.4244° E"

    projects.append({
        "slug": slug,
        "title": note.stem,  # the note's filename is always the project title
        "date": meta.get("date", ""),
        "types": types,
        "cover": cover["img"] if cover else "",
        "map": map_item["full"] if map_item else "",
        "lat": lat,
        "lng": lng,
        "description": body,
        "embeds": [u for u in (embed_url(x.strip()) for x in meta.get("embed", "").split(",")) if u],
        "photos": photos,
    })
    print(f"  {note.stem}: {len(photos)} files")

projects.sort(key=lambda p: p["date"], reverse=True)  # newest first

# Gallery: loose photos from the "Gallery" folder next to this script, newest first
gallery_src = SITE_DIR / "Gallery"
gallery = []
for f in sorted(p for p in gallery_src.iterdir() if p.suffix.lower() in PHOTO_EXTS) if gallery_src.is_dir() else []:
    try:
        jpg = f.stem + ".jpg"
        out = SITE_DIR / "photos" / "gallery-photos"  # no leading underscore: GitHub Pages hides those folders
        resize(f, out / "web" / jpg, 2400)   # shown fullscreen
        resize(f, out / "thumb" / jpg, 600)  # shown in the grid
        with Image.open(f) as im:
            w, h = ImageOps.exif_transpose(im).size
        gallery.append((taken_at(f), {"img": jpg, "w": w, "h": h}))
    except Exception as e:  # one bad file shouldn't take the whole gallery down
        print(f"  ! skipped gallery photo {f.name}: {e}")
gallery = [g for _, g in sorted(gallery, key=lambda t: t[0], reverse=True)]
print(f"  Gallery: {len(gallery)} photos" if gallery_src.is_dir() else f"  Gallery: no folder named 'Gallery' found in {SITE_DIR}")
(SITE_DIR / "projects.js").write_text(
    "const PROJECTS = " + json.dumps(projects, indent=1) + ";\nconst GALLERY = " + json.dumps(gallery) + ";\n", encoding="utf-8")
print(f"Done - {len(projects)} projects.")
