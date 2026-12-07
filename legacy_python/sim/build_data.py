"""Writes the synthetic dataset to data/ so it can be inspected: zones, a sample feed, photos.

    python -m sim.build_data
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .feed import build_feed
from .world import ROOT, World, load_config


def make_photo(path: Path, grade: str, k: int):
    """A schematic, clearly synthetic picture of an excavated main. Not a real photograph."""
    rng = np.random.default_rng([{"good": 1, "fair": 2, "poor": 3}[grade], k])
    im = Image.new("RGB", (480, 320), (196, 170, 128))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 480, 70], fill=(120, 124, 130))                      # asphalt
    d.polygon([(60, 70), (420, 70), (380, 300), (100, 300)], fill=(150, 122, 84))   # trench
    if grade == "poor":
        d.ellipse([170, 215, 330, 300], fill=(92, 110, 128))                # standing water
    pipe = {"good": (70, 110, 170), "fair": (96, 104, 112), "poor": (88, 80, 72)}[grade]
    d.rounded_rectangle([90, 170, 390, 225], radius=26, fill=pipe, outline=(40, 40, 40), width=3)
    for _ in range({"good": 0, "fair": 6, "poor": 22}[grade]):               # corrosion patches
        x, y, r = rng.integers(100, 380), rng.integers(175, 220), rng.integers(4, 14)
        d.ellipse([x - r, y - r // 2, x + r, y + r // 2], fill=(150, 74, 30))
    if grade == "poor":
        d.line([(240, 172), (252, 224)], fill=(20, 20, 20), width=3)         # crack
    d.text((8, 300), f"SYNTHETIC IMAGE - pipe condition example ({k})", fill=(30, 30, 30))
    im.save(path)


def main():
    cfg = load_config()
    seed = cfg["sim"]["seeds"][0]
    w = World(cfg, seed)
    data = ROOT / "data"
    (data / "photos").mkdir(parents=True, exist_ok=True)
    (data / "feed").mkdir(exist_ok=True)
    public = [c for c in w.zones.columns if not c.startswith("_") and c != "idx"]
    w.zones[public].to_csv(data / "zones.csv", index=False)
    for g in ("good", "fair", "poor"):
        for k in range(1, 5):
            make_photo(data / "photos" / f"{g}_{k}.png", g, k)
    feed = build_feed(w, 1)
    json.dump({k: v for k, v in feed.items() if k != "labels"}, open(data / "feed" / "day_01_sample.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"wrote {len(w.zones)} zones, 12 photos and a sample feed with {len(feed['items'])} items")


if __name__ == "__main__":
    main()
