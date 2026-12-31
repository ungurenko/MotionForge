"""Reconstruct world-space contacts from the actual Unity clip, using only stdlib."""

import hashlib
import io
import json
import math
import runpy
import struct
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "bin" / "motionforge"
ZERO = (0, 0, 0)


def call(*args, expected=0):
    p = subprocess.run([ENGINE, *args], capture_output=True)
    assert p.returncode == expected, (args, p.returncode, p.stdout, p.stderr)
    return json.loads(p.stdout)


def read_clip(blob, job):
    stream = io.BytesIO(blob)

    def label():
        (length,) = struct.unpack("<i", stream.read(4))
        assert 0 < length <= 255
        return stream.read(length).decode()

    def key():
        x, y, z, i, j, k, w = struct.unpack("<7f", stream.read(28))
        assert math.hypot(x, y, z) <= 100 and abs(math.hypot(i, j, k, w) - 1) < 1e-5
        # Unity -> authoring space. This basis also rotates the vector part of XYZW.
        return (-x, z, y), (-i, k, j, w)

    magic, fps, width, count = struct.unpack("<4s3i", stream.read(16))
    assert magic == b"MFR2" and fps == job["fps"] and width == len(job["bones"])
    assert [label() for _ in range(width)] == [b["name"] for b in job["bones"]]
    headers = [(label(), *struct.unpack("<2i", stream.read(8))) for _ in range(count)]
    assert headers == [
        (a["name"], math.floor(a["duration"] * fps + 0.5) + 1, 0) for a in job["attacks"]
    ]
    tracks = {}
    for name, frames, _ in headers:
        tracks[name] = [[key() for _ in range(width)] for _ in range(frames)]
    assert not stream.read()
    return tracks


def vector(value, axes="xyz"):
    return tuple(value[c] for c in axes)


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def mul(a, b):
    x, y, z, w = a
    i, j, k, r = b
    return (
        w * i + x * r + y * k - z * j, w * j + y * r + z * i - x * k,
        w * k + z * r + x * j - y * i, w * r - x * i - y * j - z * k,
    )


def rotate(q, v):
    x, y, z, w = q
    return mul(mul(q, (*v, 0)), (-x, -y, -z, w))[:3]


def same_rotation(a, b):
    # q and -q represent the same orientation.
    return min(math.dist(a, b), math.hypot(*add(a, b))) < 1e-5


def world(bones, pose):
    positions, rotations = [], []
    for bone, (delta, q) in zip(bones, pose):
        p = add(vector(bone["offset"]), delta)
        parent = bone["parent"]
        if parent >= 0:
            p = add(positions[parent], rotate(rotations[parent], p))
            q = mul(rotations[parent], q)
        positions.append(p)
        rotations.append(q)
    return positions, rotations


def verify(job, out, report):
    blob = (out / "rig.bytes").read_bytes()
    assert report["status"] == "ok" and report == json.loads((out / "report.json").read_text())
    assert hashlib.sha256(blob).hexdigest() == report["output_sha256"]
    tracks = read_clip(blob, job)
    assert [r["name"] for r in report["attacks"]] == list(tracks)
    bones, binding = job["bones"], job["binding"]
    indices = {b["name"]: i for i, b in enumerate(bones)}
    hips = indices[binding["hips"]]
    feet = [indices[binding[leg][-1]] for leg in ("lead_leg", "rear_leg")]
    hand = indices[binding["arm"][-1]]
    passive = {"root", "blade"}
    if not binding["chest"]:
        passive.add("ribs")
    neutral = [(ZERO, vector(b["rotation"], "xyzw")) for b in bones]
    rest, stance = world(bones, neutral)
    contacts = []
    for attack, stats in zip(job["attacks"], report["attacks"]):
        track = tracks[attack["name"]]
        contact = math.floor((len(track) - 1) * attack["contact"] + 0.5)
        assert stats["passed"] and stats["frames"] == len(track)
        assert contact == stats["contact_frame"]
        assert abs(stats["contact_seconds"] - contact / job["fps"]) < 1e-6
        drift = 0
        tips = []
        for frame, pose in enumerate(track):
            endpoint = frame in (0, len(track) - 1)
            for i, (delta, q) in enumerate(pose):
                if frame:
                    prior = track[frame - 1][i][1]
                    assert sum(x * y for x, y in zip(q, prior)) > 0, (attack["name"], frame, i)
                if endpoint or i != hips:
                    assert math.hypot(*delta) < 1e-6, (attack["name"], frame, i)
                if endpoint or bones[i]["name"] in passive:
                    assert same_rotation(q, neutral[i][1]), (attack["name"], frame, i)
            pos, rot = world(bones, pose)
            for foot in feet:
                drift = max(drift, math.dist(pos[foot], rest[foot]))
                assert same_rotation(rot[foot], stance[foot]), (attack["name"], frame, foot)
            tips.append(add(pos[hand], rotate(rot[hand], vector(binding["tip"]))))
        assert drift < 1e-4 and abs(drift - stats["max_foot_drift_m"]) < 1e-5, (drift, stats)
        speeds = [math.dist(a, b) * job["fps"] for a, b in zip(tips, tips[1:])]
        peak = stats["peak_tip_speed_m_s"]
        assert 1 <= stats["peak_frame"] < len(track)
        assert abs(max(speeds) - peak) < 1e-4 and abs(speeds[stats["peak_frame"] - 1] - peak) < 1e-4
        tip = tips[contact]
        assert math.dist(tip, tips[0]) > 0.1
        assert math.dist(tip, vector(stats["tip"])) < 1e-5, (tip, stats)
        # The sample's three strikes should cut across, descend or thrust forward.
        if attack["kind"] != "command":
            before = tips[contact - round(contact * 0.14)]
            dx, dy, dz = (x - y for x, y in zip(tip, before))
            axis = {"sweep": dx, "overhead": -dz, "thrust": dy}[attack["kind"]]
            assert axis == max(abs(dx), abs(dy), abs(dz)) and axis > 0.05, attack["name"]
        if attack["aim"]:
            error = math.dist(tip, vector(attack["target"]))
            assert error <= 0.002 and abs(error - stats["target_error_m"]) < 1e-5
        contacts.append(tip)
    return contacts


def test_invalid(root, job):
    out = root / "invalid"
    path = root / "combat.json"
    bones, binding, attacks = job["bones"], job["binding"], job["attacks"]
    for obj, key, value in [
        (job, "fps", 0), (job, "version", 2), (job, "attacks", []),
        (bones[1], "parent", 1), (bones[1], "name", "root"),
        (bones[0]["rotation"], "w", 0), (binding, "arm", []),
        (binding, "arm", ["R_shoulder", "R_wrist", "R_elbow"]),
        (binding["arm"], 0, "missing"), (binding["arm"], 1, "skull"),
        (binding["tip"], "z", 11), (attacks[0], "kind", "unknown"),
        (attacks[1], "name", "cut"), (attacks[0], "power", 2),
        (attacks[0], "duration", 0), (attacks[0], "contact", 1),
    ]:
        original = obj[key]
        obj[key] = value
        path.write_text(json.dumps(job))
        obj[key] = original
        assert call("combat", root, out, expected=2)["hint"] and not out.exists(), (key, value)
    for payload in ("{", json.dumps({**job, "typo": 1})):
        path.write_text(payload)
        assert call("combat-plan", root, expected=2)["hint"]


def test_combat(root):
    job = runpy.run_path(str(ROOT / "examples/combat.py"))["example"]()
    source = root / "combat.json"
    source.write_text(json.dumps(job))
    plan = call("combat-plan", root)
    assert plan["status"] == "ready" and plan == call("combat-plan", root)
    key = plan["input_sha256"]
    out = root / "take"
    report = call("combat", root, out, key)
    tips = verify(job, out, report)
    assert report["input_sha256"] == key
    assert call("combat", root, out, expected=2)["code"] == "exists"
    assert report == call("combat", root, root / "repeat")
    assert (out / "rig.bytes").read_bytes() == (root / "repeat/rig.bytes").read_bytes()
    assert json.loads(source.read_text()) == job

    # Handedness follows the stance, independent of joint names.
    mirror = deepcopy(job)
    for bone in mirror["bones"]:
        bone["offset"]["x"] *= -1
    source.write_text(json.dumps(mirror))
    reflected = call("combat", root, root / "mirrored")
    for (x, y, z), stats in zip(tips, reflected["attacks"]):
        assert math.dist((-x, y, z), vector(stats["tip"])) < 1e-5

    # One unreachable strike rejects the entire batch. Reuse its destination on repair.
    aimed = deepcopy(job)
    strike = aimed["attacks"][1]
    strike.update(aim=True, target=dict(x=0, y=8, z=1))
    source.write_text(json.dumps(aimed))
    fixed = root / "aim"
    assert call("combat", root, fixed, key, expected=2)["code"] == "stale"
    failed = call("combat", root, fixed, expected=3)
    assert failed["status"] == "rejected" and not fixed.exists() and not failed["output_sha256"]
    assert [a["passed"] for a in failed["attacks"]] == [True, False, True, True]
    assert failed["attacks"][1]["target_error_m"] > 5
    x, y, z = tips[1]
    strike["target"] = dict(x=x + 0.005, y=y, z=z)
    source.write_text(json.dumps(aimed))
    verify(aimed, fixed, call("combat", root, fixed))

    # Absolute local rotations must survive a translated, rotated rest pose and an accessory.
    transformed = deepcopy(job)
    transformed["binding"]["chest"] = ""  # Leave ribs as a passive spacer.
    transformed["fps"] = 50
    transformed["attacks"][0]["contact"] = 0.64
    bones = {b["name"]: b for b in transformed["bones"]}
    bones["root"]["offset"].update(x=0.12, y=-0.08)
    for name, axis in [("root", "z"), ("R_wrist", "y"), ("L_ankle", "x"), ("blade", "x")]:
        bones[name]["rotation"].update({axis: math.sin(0.08), "w": math.cos(0.08)})
    source.write_text(json.dumps(transformed))
    rotated = root / "rotated"
    verify(transformed, rotated, call("combat", root, rotated))
    test_invalid(root, job)
    print("Combat MFR2: local rotations, feet, tip contacts, aiming, repeats and rejection OK")


def test_grip(root):
    job = runpy.run_path(str(ROOT / "examples/combat.py"))["example"]()
    b = job["binding"]
    b["guard"] = "two_hand"
    ids = {bone["name"]: i for i, bone in enumerate(job["bones"])}
    for side, sign in (("R", 1), ("L", -1)):
        wrist = job["bones"][ids[side + "_wrist"]]
        wrist["offset"].update(x=.295 * sign, y=.32, z=-.10 * sign)
    # The support hand starts 20 cm up the handle, rotated relative to the main hand.
    relative = (0, 0, math.sin(.32), math.cos(.32))
    right, left = ids["R_wrist"], ids["L_wrist"]
    job["bones"][left]["rotation"] = dict(zip("xyzw", relative))
    source = root / "combat.json"
    source.write_text(json.dumps(job))
    out = root / "shared"
    report = call("combat", root, out)
    tracks = read_clip((out / "rig.bytes").read_bytes(), job)
    for stats in report["attacks"]:
        assert stats["max_grip_error_m"] < 1e-4
        for pose in tracks[stats["name"]]:
            pos, rot = world(job["bones"], pose)
            assert math.dist(add(pos[right], rotate(rot[right], (0, 0, .2))), pos[left]) < 1e-4
            assert same_rotation(mul(rot[right], relative), rot[left])
    b["accents"] = [dict(bone="waist", delay=.1, rotation=dict(x=1, y=0, z=0))]
    source.write_text(json.dumps(job))
    assert call("combat-plan", root, expected=2)["code"] == "combat"
    print("Combat MFR2: two-hand grip position and rotation OK")


def test_authored(root):
    job = runpy.run_path(str(ROOT / "examples/bite.py"))["example"]()
    attack = job["attacks"][0]
    job["fps"] = 59  # Impact falls halfway between two frames.
    source = root / "combat.json"
    source.write_text(json.dumps(job))
    out = root / "creature"
    stats = call("combat", root, out)["attacks"][0]
    poses = read_clip((out / "rig.bytes").read_bytes(), job)["bite"]
    assert stats["contact_frame"] == 30 and poses[0] == poses[-1]
    pos, rot = world(job["bones"], poses[30])
    tip = add(pos[-1], rotate(rot[-1], vector(job["marker"]["tip"])))
    assert math.dist(tip, vector(attack["target"])) < 1e-5
    assert math.dist(tip, vector(stats["tip"])) < 1e-5
    assert stats["target_error_m"] < 1e-5
    bad = root / "snap"
    keys = attack["curves"][-1]["keys"]
    keys[1]["phase"] = keys[0]["phase"]
    source.write_text(json.dumps(job))
    assert call("combat-plan", root, expected=2)["code"] == "combat"
    attack["aim"] = False
    keys[:] = [dict(phase=p, offset=dict(x=0, y=0, z=0), degrees=dict(x=x, y=0, z=0))
               for p, x in [(.49, 0), (.5, 150), (.51, 0)]]
    source.write_text(json.dumps(job))
    failed = call("combat", root, bad, expected=3)["attacks"][0]
    assert not failed["passed"] and not bad.exists()
    snap = failed["step_degrees"]
    assert snap["bone"] == 3 and snap["frame"] in (30, 31) and snap["value"] > 149
    print("Combat MFR2: non-humanoid contact, phase remapping and abrupt pose rejection OK")


def test_supports(root):
    job = runpy.run_path(str(ROOT / "examples/combat.py"))["example"]()
    b = job["binding"]
    bones = job["bones"]
    source = root / "combat.json"
    ids = {bone["name"]: i for i, bone in enumerate(bones)}
    b["extra_legs"] = []
    for front in (b["lead_leg"], b["rear_leg"]):
        chain = []
        for name in front:
            joint = deepcopy(bones[ids[name]])
            joint["name"] += "_hind"
            if not chain:
                joint["offset"]["y"] -= .53
            else:
                joint["parent"] = len(bones) - 1
            chain.append(joint["name"])
            bones.append(joint)
        b["extra_legs"].append(chain)
    ids = {bone["name"]: i for i, bone in enumerate(bones)}
    supports = [ids[leg[-1]] for leg in [b["lead_leg"], b["rear_leg"], *b["extra_legs"]]]

    def check(folder, locked):
        source.write_text(json.dumps(job))
        out = root / folder
        call("combat", root, out)
        for poses in read_clip((out / "rig.bytes").read_bytes(), job).values():
            rest, stance = world(bones, poses[0])
            for pose in poses:
                pos, rot = world(bones, pose)
                for i in locked:
                    assert math.dist(pos[i], rest[i]) < 1e-4 and same_rotation(rot[i], stance[i])

    check("four_feet", supports)
    b.update(lead_leg=[], rear_leg=[])
    source.write_text(json.dumps(job))
    assert call("combat-plan", root, expected=2)["code"] == "combat"
    del b["extra_legs"]
    check("fixed_base", [ids[b["hips"]], *supports])
    print("Combat MFR2: four planted feet and anchored lower body OK")


def test_import(root):
    # Synthetic RFG2 container. Neither the engine nor this test needs game assets.
    job = runpy.run_path(str(ROOT / "examples/combat.py"))["example"]()
    b = job["binding"]
    names = {b["hips"]: "hips", b["spine"]: "spine", b["chest"]: "chest", b["head"]: "head",
             b["arm"][2]: "hand-1", b["off_arm"][2]: "hand1",
             b["lead_leg"][2]: "foot1", b["rear_leg"][2]: "foot-1"}
    model = root / "fighter.bytes"
    width = len(job["bones"])
    data = bytearray(struct.pack("<4s4i", b"RFG2", 3, 3, width, 7))
    for bone in job["bones"]:
        name = names.get(bone["name"], bone["name"]).encode()
        x, y, z = vector(bone["offset"])
        data.extend(bytes([len(name)]) + name + struct.pack("<i3f", bone["parent"], -x, z, y))
    data.extend(bytes(3 * 44 + 3 * 2))
    data.extend((struct.pack("<i", 2) + bytes(2 * width * 28)) * 7)
    model.write_bytes(data)
    command = [sys.executable, ROOT / "examples/rfg2.py", model]
    listing = json.loads(subprocess.check_output(command))
    for actual, src in zip(listing, job["bones"]):
        assert actual["parent"] == src["parent"]
        assert math.dist(vector(actual["offset"]), vector(src["offset"])) < 1e-6
    folder = root / "import"
    subprocess.check_output([*command, folder, "--guard", "shield", "--tip", "0", ".045", ".78"])
    imported = json.loads((folder / "combat.json").read_text())
    assert imported["binding"]["guard"] == "shield" and imported["binding"]["tip"] == b["tip"]
    out = root / "imported"
    assert call("combat", folder, out)["status"] == "ok"
    clone = root / "clone"
    subprocess.check_output([*command, clone, "--template", folder / "combat.json"])
    assert call("combat-plan", clone) == call("combat-plan", folder)
    assert subprocess.run([*command, folder], capture_output=True).returncode == 2
    assert model.read_bytes() == data and json.loads((folder / "combat.json").read_text()) == imported
    model.write_bytes(data[:-1])
    bad = root / "truncated"
    assert subprocess.run([*command, bad], capture_output=True).returncode == 2 and not bad.exists()
    print("RFG2 import: skeleton, axes, binding reuse, truncation and no overwrite OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        test_combat(Path(work))
        test_grip(Path(work))
        test_authored(Path(work))
        test_supports(Path(work))
        test_import(Path(work))
