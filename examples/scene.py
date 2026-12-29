"""Generate three tiny moving fixtures with the Python standard library."""

import json
import math
import struct
import sys
from pathlib import Path


def pack(values):
    return struct.pack(f"<{len(values)}f", *values)


def create(root, kind, fps=25):
    rows, cols, spacing = {"hair": (4, 3, 0.045), "banner": (13, 7, 0.055), "coat": (11, 9, 0.047)}[kind]
    directory = root / kind
    directory.mkdir(parents=True)
    job = {
        "version": 1,
        "kind": kind,
        "rows": rows,
        "cols": cols,
        "spheres": 1,
        "frames": 4 * fps,
        "warmup": fps,
        "fps": fps,
        "responses": [0.8, 1.0, 1.25],
        "goal": {
            "tip_rms_m": {"hair": 0.012, "coat": 0.035, "banner": 0.15}[kind],
            "max_strain": 0.1,
            "max_penetration_m": 0.00005,
            "max_travel_m": 0.6,
        },
    }
    material = []
    for row in range(rows):
        t = row / (rows - 1)
        mass = spacing**2 * {"hair": 0.07, "coat": 0.38, "banner": 0.09}[kind]
        rate = {
            "hair": 24 + 28 * (1 - t),
            "coat": 13 + 36 * (1 - t) ** 2,
            "banner": 4 + 30 * (1 - t) ** 3,
        }[kind]
        material.extend([mass * rate**2 if row else 0, mass] * cols)
    drive = []
    for i in range(job["frames"]):
        t = (i - fps) / fps
        # A smooth sideways move, then a complete stop with still air.
        phase = min(1.0, max(0.0, (t - 0.2) / 0.45))
        shift = 0.11 * (1 - math.cos(math.pi * phase))
        for row in range(rows):
            for col in range(cols):
                u = spacing * (col - (cols - 1) / 2)
                v = spacing * row
                if kind == "banner":
                    drive.extend([v, shift, 1.4 + u])
                else:
                    drive.extend([u, shift + (0.13 * v if kind == "coat" else 0), 1.3 - v])
        gust = math.sin(math.pi * min(1.0, max(0.0, t))) ** 2
        drive.extend([0.6 * gust, -2.2 * gust, 0.0])
        drive.extend([0.0, shift - 0.10, 1.18, 0.087 if kind != "banner" else 0.05])
    (directory / "job.json").write_text(json.dumps(job, indent=2) + "\n")
    (directory / "material.f32").write_bytes(pack(material))
    (directory / "drive.f32").write_bytes(pack(drive))
    return directory


if __name__ == "__main__":
    root = Path(sys.argv[1])
    print(json.dumps({"jobs": [str(create(root, k)) for k in ("hair", "coat", "banner")]}))
