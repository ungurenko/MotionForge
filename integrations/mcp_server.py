"""Optional stdio tools. The Blood executable owns validation and physics."""

import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, Field

ENGINE = Path(__file__).resolve().parents[1] / "bin" / "motionforge"
server = FastMCP("MotionForge")


def fail(code, hint):
    return {"status": "error", "code": code, "hint": hint}


def location(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}", name):
        raise ValueError("Use a job or run ID, 1..96 letters, digits, underscores or hyphens.")
    path = ROOT / name
    if path.is_symlink() or any(
        (path / leaf).is_symlink()
        for leaf in [
            "job.json",
            "combat.json",
            "drive.f32",
            "material.f32",
            "report.json",
            "points.f32",
            "rig.json",
            "poses.f32",
        ]
    ):
        raise ValueError("Keep the job and its files inside the workspace without symlinks.")
    return path


def invoke(*args):
    try:
        p = subprocess.run([ENGINE, *args], check=False, capture_output=True, timeout=300)
        if p.returncode in (0, 2, 3):
            return json.loads(p.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return fail("engine", str(exc))
    return fail("engine", f"MotionForge stopped with exit {p.returncode}")


@server.tool()
def motion_schema() -> dict[str, Any]:
    """Discover the engine contract, goal fields, binary layout and an example."""
    return invoke("schema")


@server.tool()
def motion_combat_plan(job: str) -> dict[str, Any]:
    """Validate combat.json and list bone order and track lengths before baking."""
    try:
        return invoke("combat-plan", location(job))
    except (OSError, ValueError) as exc:
        return fail("workspace", str(exc))


@server.tool()
def motion_combat(job: str, run: str, input_sha256: str) -> dict[str, Any]:
    """Bake a combat plan into a new Unity MFR2 take. Check each contact before use."""
    if not re.fullmatch("[a-f0-9]{64}", input_sha256):
        return fail("plan", "Use the input_sha256 returned by motion_combat_plan.")
    try:
        return invoke("combat", location(job), location(run), input_sha256)
    except (OSError, ValueError) as exc:
        return fail("workspace", str(exc))


@server.tool()
def motion_pack_rig(job: str, run: str) -> dict[str, Any]:
    """Validate prepared local joint keys and package a new Unity MFR2 clip directory."""
    try:
        return invoke("pack-rig", location(job), location(run))
    except (OSError, ValueError) as exc:
        return fail("workspace", str(exc))


@server.tool()
def motion_plan(job: str) -> dict[str, Any]:
    """Validate a prepared job under the configured root. Returns its input_sha256 without writing."""
    try:
        src = location(job)
        plan = invoke("plan", src)
        if plan.get("status") == "ready":
            plan["recipe"] = json.loads((src / "job.json").read_bytes())
        return plan
    except (OSError, ValueError) as exc:
        return fail("workspace", str(exc))


class Goal(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    tip_rms_m: float = Field(ge=0, le=1000, description="Desired RMS travel of the free edge in metres")
    max_strain: float = Field(
        ge=0, le=1000, description="Hard fractional limit on primary edge distortion"
    )
    max_travel_m: float = Field(ge=0, le=1000, description="Maximum point displacement in metres")
    max_penetration_m: float = Field(
        ge=0, le=1000, description="Maximum overlap of collision proxies in metres"
    )


@server.tool()
def motion_variant(job: str, variant: str, goal: Goal, responses: list[float]) -> dict[str, Any]:
    """Plan a new candidate set from a prepared job. Preserve the source and copy only validated inputs."""
    try:
        src, dst = location(job), location(variant)
        if dst.exists():
            return fail("exists", "Choose a fresh variant ID.")
        plan = invoke("plan", src)
        if plan.get("status") != "ready":
            return plan
        spec = json.loads((src / "job.json").read_bytes())
        spec.update(goal=goal.model_dump(), responses=responses)
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            staging = Path(folder)
            (staging / "job.json").write_text(json.dumps(spec, allow_nan=False))
            for name in ("drive.f32", "material.f32"):
                shutil.copyfile(src / name, staging / name)
            ready = invoke("plan", staging)
            if ready.get("status") != "ready":
                return ready
            dst.mkdir()
            for name in ("drive.f32", "material.f32", "job.json"):
                (staging / name).rename(dst / name)
        return {**ready, "job": variant}
    except (OSError, ValueError) as exc:
        return fail("workspace", str(exc))


@server.tool()
def motion_solve(job: str, run: str, input_sha256: str) -> dict[str, Any]:
    """Bake a previously planned job into a new run ID. Review status and trials before binding."""
    if not re.fullmatch("[a-f0-9]{64}", input_sha256):
        return fail("plan", "Use the input_sha256 returned by motion_plan.")
    try:
        return invoke("solve", location(job), location(run), input_sha256)
    except (OSError, ValueError) as exc:
        return fail("workspace", str(exc))


@server.tool()
def motion_inspect(job: str, run: str, point: int, frame: int, radius: int = 2) -> dict[str, Any]:
    """Return a short local trace around a reported peak. Checks both input and output identities."""
    try:
        src, dst = location(job), location(run)
        plan = invoke("plan", src)
        if plan.get("status") != "ready":
            return plan
        if not (0 <= point < plan["points"] and 0 <= frame < plan["frames"] and 0 <= radius <= 8):
            return fail("range", "Use zero-based frame and point indices and radius 0..8.")
        report_path = dst / "report.json"
        if not report_path.is_file() or report_path.stat().st_size > 65536:
            return fail("report", "Expected a completed run with a small report.json.")
        report = json.loads(report_path.read_bytes())
        if not isinstance(report, dict) or report.get("input_sha256") != plan["input_sha256"]:
            return fail("stale", "The requested job differs from the original run.")
        points = dst / "points.f32"
        if not points.is_file() or points.stat().st_size != plan["output_bytes"]:
            return fail("length", "Regenerate this run. The point count changed.")
        data = points.read_bytes()
        if hashlib.sha256(data).hexdigest() != report.get("output_sha256"):
            return fail("digest", "Regenerate this run. Output content changed.")
        meta = json.loads((src / "job.json").read_bytes())
        stride = 4 * (3 * plan["points"] + 3 + 4 * meta["spheres"])
        trace = []
        with (src / "drive.f32").open("rb") as drive:
            for k in range(max(frame - radius, 0), min(frame + radius + 1, plan["frames"])):
                drive.seek((k + meta["warmup"]) * stride + point * 12)
                sample = struct.unpack_from("<3f", data, (k * plan["points"] + point) * 12)
                trace.append(
                    {"frame": k, "position_m": sample, "target_m": struct.unpack("<3f", drive.read(12))}
                )
        return {"status": "ok", "point": point, "fps": meta["fps"], "trace": trace}
    except (KeyError, OSError, ValueError, struct.error) as exc:
        return fail("workspace", str(exc))


if __name__ == "__main__":
    ROOT = Path(sys.argv[1]).resolve(strict=True)
    if not ROOT.is_dir():
        raise SystemExit("Pass a dedicated directory for trusted jobs and runs.")
    server.run(transport="stdio")
