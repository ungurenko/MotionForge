"""Import an RFG2 bind skeleton into an editable, validated combat job."""

import argparse
import json
import math
import struct
import subprocess
import tempfile
from pathlib import Path

from combat import example


def skeleton(path):
    with path.open("rb") as stream:
        def read(fmt):
            return struct.unpack(fmt, stream.read(struct.calcsize(fmt)))

        magic, vertices, indices, count, tracks = read("<4s4i")
        if (magic != b"RFG2" or not 1 <= count <= 256 or not 7 <= tracks <= 9 or
                not 0 < vertices < 65536 or not 0 < indices <= 3_000_000 or indices % 3):
            raise ValueError("Invalid RFG2 header")
        bones = []
        for i in range(count):
            length, = read("<B")
            name = stream.read(length).decode("utf-8")
            parent, x, y, z = read("<i3f")
            valid_parent = parent == -1 if i == 0 else 0 <= parent < i
            if not valid_parent or not math.isfinite(math.hypot(x, y, z)):
                raise ValueError(f"Invalid joint {i}")
            # RFG2 bind orientations are identities. Undo the Unity basis change.
            # Canonicalize signed zero so a reflected origin keeps its fingerprint.
            offset = dict(x=-x or 0.0, y=z or 0.0, z=y or 0.0)
            bones.append(dict(name=name, parent=parent, offset=offset,
                              rotation=dict(x=0, y=0, z=0, w=1)))
        # Skip the private mesh and original poses without loading them.
        stream.seek(44 * vertices + 2 * indices, 1)
        for _ in range(tracks):
            frames, = read("<i")
            if not 2 <= frames < 4096:
                raise ValueError("Invalid RFG2 track length")
            stream.seek(28 * count * frames, 1)
        expected = stream.tell()
        if expected != stream.seek(0, 2):
            raise ValueError("Unexpected RFG2 file size")
        return bones


def fighter(bones):
    names = {b["name"]: i for i, b in enumerate(bones)}

    def chain(end):
        i = names[end]
        mid = bones[i]["parent"]
        if mid < 0 or bones[mid]["parent"] < 0:
            raise ValueError(f"Short chain at {end}. Supply --template for this skeleton")
        start = bones[mid]["parent"]
        return [bones[start]["name"], bones[mid]["name"], end]

    spine = "spine" if "spine" in names else "body"
    for role in ("hips", spine, "head"):
        if role not in names:
            raise ValueError(f"Missing {role}. Supply --template for other bindings or keyed motion")
    fixed = "foot1" not in names and "foot-1" not in names
    try:
        binding = dict(hips="hips", spine=spine,
                       chest="chest" if "chest" in names else "", head="head",
                       arm=chain("hand-1"), off_arm=chain("hand1"),
                       lead_leg=[] if fixed else chain("foot1"),
                       rear_leg=[] if fixed else chain("foot-1"),
                       tip=dict(x=0, y=0, z=0))
        if "footH1" in names or "footH-1" in names:
            binding["extra_legs"] = [chain("footH1"), chain("footH-1")]
    except KeyError as exc:
        raise ValueError(f"Missing {exc}. Supply --template for other bindings or keyed motion") from exc
    job = example()
    job.update(binding=binding, bones=bones)
    return job


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("job", type=Path, nargs="?", help="new job directory, omit to list bones")
    parser.add_argument("--template", type=Path, help="reuse a combat.json, replacing only its bones")
    parser.add_argument("--tip", type=float, nargs=3, metavar=("X", "Y", "Z"),
                        help="local strike point in metres, Z up")
    parser.add_argument("--guard", choices=["free", "paired", "shield", "two_hand"])
    args = parser.parse_args()
    try:
        bones = skeleton(args.model)
        if args.job is None:
            if args.template or args.guard or args.tip:
                parser.error("Provide a new job directory to use import options")
            print(json.dumps(bones, ensure_ascii=False, indent=2))
            return
        if args.template:
            job = json.loads(args.template.read_text(encoding="utf-8"))
            if not isinstance(job, dict):
                raise ValueError("Expected a JSON object in the template")
            job["bones"] = bones
        else:
            job = fighter(bones)
        if args.guard:
            if not isinstance(job.get("binding"), dict):
                raise ValueError("Guard requires a humanoid binding")
            job["binding"]["guard"] = args.guard
        if args.tip:
            marker = job.get("binding") or job.get("marker")
            if not isinstance(marker, dict):
                raise ValueError("A tip requires a binding or marker")
            marker["tip"] = dict(zip("xyz", args.tip))
        data = json.dumps(job, indent=2, allow_nan=False, ensure_ascii=False) + "\n"
        engine = Path(__file__).resolve().parents[1] / "bin/motionforge"
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "combat.json").write_text(data, encoding="utf-8")
            plan = subprocess.run([engine, "combat-plan", work], capture_output=True)
            result = json.loads(plan.stdout)
            if plan.returncode:
                raise ValueError(result["hint"])
        args.job.mkdir(parents=True)
        (args.job / "combat.json").write_text(data, encoding="utf-8")
        print(f"Prepared {len(bones)} bones in {args.job}. Check the active hand, grip and tip before baking.")
    except (OSError, ValueError, struct.error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
