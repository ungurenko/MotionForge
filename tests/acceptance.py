"""End-to-end tests for the agent contract, with no external packages."""

import hashlib
import json
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from scene import create

ENGINE = ROOT / "bin" / "motionforge"


def call(*args, expected=0):
    p = subprocess.run([ENGINE, *args], check=False, capture_output=True)
    assert p.returncode == expected, (args, p.returncode, p.stdout, p.stderr)
    return json.loads(p.stdout)


def save(path, data):
    path.write_text(json.dumps(data))


def test_fixture(root, kind):
    d = create(root, kind)
    out = root / (kind + "-1")
    plan = call("plan", d)
    assert plan["status"] == "ready" and plan["frames"] == 75
    assert not out.exists()
    key = plan["input_sha256"]
    report = call("solve", d, out, key)
    assert report == json.loads((out / "report.json").read_text())
    assert report["status"] == "ok" and report["input_sha256"] == key
    assert report == call("solve", d, root / (kind + "-2"))
    points = (out / "points.f32").read_bytes()
    assert len(points) == plan["output_bytes"]
    assert hashlib.sha256(points).hexdigest() == report["output_sha256"]
    assert all(math.isfinite(x) for (x,) in struct.iter_unpack("<f", points))
    assert call("solve", d, out, expected=2)["code"] == "exists"
    job = json.loads((d / "job.json").read_text())
    drive = (d / "drive.f32").read_bytes()
    width = 4 * (3 * plan["points"] + 3 + job["spheres"] * 4)
    for k in range(plan["frames"]):
        for i in range(job["cols"]):
            target = struct.unpack_from("<3f", drive, width * (k + job["warmup"]) + i * 12)
            actual = struct.unpack_from("<3f", points, (k * plan["points"] + i) * 12)
            assert math.dist(target, actual) < 1e-6
    winner = report["trials"][report["selected"]]
    eligible = [t for t in report["trials"] if t["passed"]]
    assert winner == min(eligible, key=lambda t: abs(t["tip_rms_m"] - job["goal"]["tip_rms_m"]))
    if kind == "banner":
        assert len(eligible) < len(report["trials"])
    # Fail closed under impossible limits. Re-use the exact same destination
    # after correcting only the goal. The old plan cannot authorize that run.
    repair = root / (kind + "-repair")
    original = job["goal"]["max_travel_m"]
    job["goal"]["max_travel_m"] = 0
    save(d / "job.json", job)
    assert call("solve", d, repair, key, expected=2)["code"] == "stale"
    failed = call("solve", d, repair, expected=3)
    assert failed["status"] == "rejected" and not repair.exists()
    assert all(t["travel_m"]["value"] > 0 for t in failed["trials"])
    job["goal"]["max_travel_m"] = original
    save(d / "job.json", job)
    assert call("solve", d, repair, key) == report
    print(kind, "repeat, selection, pins, stale, reject and recover OK")


def test_errors(root):
    d = root / "hair"
    path = d / "job.json"
    job = json.loads(path.read_text())
    for key, value in [
        ("rows", 0),
        ("warmup", job["frames"]),
        ("fps", 0),
        ("responses", []),
        ("responses", [10]),
        ("typo", 1),
    ]:
        save(path, {**job, key: value})
        assert call("plan", d, expected=2)["hint"]
    save(path, job)
    blob = d / "drive.f32"
    data = blob.read_bytes()
    for payload in [
        data[:-1],
        struct.pack("<f", math.nan) + data[4:],
        struct.pack("<f", math.inf) + data[4:],
    ]:
        blob.write_bytes(payload)
        assert call("plan", d, expected=2)["code"] == "input"
    blob.write_bytes(data)
    mat = d / "material.f32"
    mat.write_bytes(bytes(8) + mat.read_bytes()[8:])
    assert "mass" in call("plan", d, expected=2)["hint"]
    assert call("plan", root / "absent", expected=2)["code"] == "job_io"
    assert call("other", expected=2)["code"] == "usage"
    print("malformed input, invalid numbers, missing files and unknown keys OK")


def test_rates(root, kind):
    tracks = []
    for fps in (25, 50, 100):
        d = create(root / str(fps), kind, fps)
        job = json.loads((d / "job.json").read_text())
        save(d / "job.json", {**job, "responses": [1.0]})
        out = d.parent / (kind + "-out")
        report = call("solve", d, out)
        data = (out / "points.f32").read_bytes()
        last = [
            struct.unpack_from("<3f", data, ((k + 1) * report["points"] - 1) * 12)
            for k in range(report["frames"])
        ]
        assert math.dist(last[-1], last[-2]) < 0.00001
        tracks.append(last[:: fps // 25])
    deviation = max(math.dist(a, b) for a, b in zip(tracks[0], tracks[-1]))
    assert deviation < 0.003, deviation
    print(kind, "settled, 25 vs 100 fps peak tip difference (mm)", round(deviation * 1000, 3))


def test_reach(root):
    path = root / "limbs.f32"

    def record(target=0.4, hint=1, upper=0.3):
        return struct.pack("<11f", 0, 0, 0, 0, 0, target, 0, hint, 0, upper, 0.4)

    path.write_bytes(record() + record(hint=-1) + record(2) + record(0.01))
    result = call("reach", path)
    assert result == call("reach", path)
    poses = result["poses"]
    assert [p["clamped"] for p in poses] == [False, False, True, True]
    assert poses[0]["bend"]["y"] > 0 > poses[1]["bend"]["y"]
    for pose, z in zip(poses, [0.4, 0.4, 0.7, 0.1]):
        bend, end = [[pose[k][c] for c in "xyz"] for k in ("bend", "end")]
        assert abs(end[2] - z) < 1e-6
        assert abs(math.dist(bend, [0, 0, 0]) - 0.3) < 1e-6
        assert abs(math.dist(bend, end) - 0.4) < 1e-6
    for bad in [b"", record()[:-1], record(0), record(hint=0), record(upper=-1), record(math.nan)]:
        path.write_bytes(bad)
        assert call("reach", path, expected=2)["code"].startswith("reach_")
    print("two-link reach, bend direction, reach limits and invalid poses OK")


with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    test_reach(root)
    schema = call("schema")
    assert schema["version"] == "0.2.0" and schema == call()
    source = root / "rig"
    source.mkdir()
    rig = schema["operations"]["pack-rig"]["rig.json"]
    save(source / "rig.json", rig)
    identity = struct.pack("<7f", 0, 0, 0, 0, 0, 0, 1)
    for invalid in [
        identity,
        identity * 2 + b"x",
        bytes(56),
        identity + struct.pack("<f", 0.1) + identity[4:],
    ]:
        (source / "poses.f32").write_bytes(invalid)
        assert call("pack-rig", source, root / "unity", expected=2)["code"] == "rig"
        assert not (root / "unity").exists()
    (source / "poses.f32").write_bytes(identity * 2)
    report = call("pack-rig", source, root / "unity")
    blob = (root / "unity/rig.bytes").read_bytes()
    assert blob.startswith(b"MFR2") and blob.endswith(identity * 2)
    assert report["output_sha256"] == hashlib.sha256(blob).hexdigest()
    assert call("pack-rig", source, root / "unity", expected=2)["code"] == "exists"
    print("rig packaging, malformed data, open loop, digest, no overwrite OK")
    for profile in ["hair", "coat", "banner"]:
        test_fixture(root, profile)
    test_errors(root)
    for profile in ["hair", "coat"]:
        test_rates(root, profile)
