"""Exercise the actual MCP transport, including stale data and path confinement."""

import asyncio
import json
import struct
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from scene import create
from combat import create as combat_job


async def run():
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        h = create(root, "hair")
        (root / "alias").symlink_to(h, target_is_directory=True)
        args = [str(ROOT / "integrations/mcp_server.py"), str(root)]
        p = StdioServerParameters(command=sys.executable, args=args)
        async with stdio_client(p) as streams, ClientSession(*streams) as session:
            await session.initialize()
            assert len((await session.list_tools()).tools) == 8

            async def call(tool, **kw):
                result = await session.call_tool("motion_" + tool, kw)
                assert not result.isError, result
                return result.structuredContent

            assert (await call("schema"))["engine"] == "MotionForge"
            combat_job(root / "fighter")
            job = await call("combat_plan", job="fighter")
            assert job["status"] == "ready" and len(job["rig"]["tracks"]) == 4
            assert (await call("combat_plan", job="../outside"))["code"] == "workspace"
            combat = dict(job="fighter", run="moves")
            assert (await call("combat", **combat, input_sha256="b" * 64))["code"] == "stale"
            assert not (root / "moves").exists()
            take = await call("combat", **combat, input_sha256=job["input_sha256"])
            assert take["status"] == "ok" and (root / "moves/rig.bytes").is_file()
            assert len(take["attacks"]) == 4 and all(s["passed"] for s in take["attacks"])
            source = root / "joints"
            source.mkdir()
            spec = (await call("schema"))["operations"]["pack-rig"]["rig.json"]
            (source / "rig.json").write_text(json.dumps(spec))
            (source / "poses.f32").write_bytes(struct.pack("<7f", 0, 0, 0, 0, 0, 0, 1) * 2)
            result = await call("pack_rig", job="joints", run="unity")
            assert result["format"] == "MFR2" and (root / "unity/rig.bytes").is_file()
            for bad in ["../escape", "/tmp", "alias"]:
                assert (await call("plan", job=bad))["code"] == "workspace"
            plan = await call("plan", job="hair")
            goal = plan["recipe"]["goal"]
            variant = {"job": "hair", "variant": "soft", "goal": goal}
            assert (await call("variant", **variant, responses=[0]))["code"] == "job_shape"
            assert not (root / "soft").exists()
            soft = await call("variant", **variant, responses=[0.6, 0.75])
            assert soft["input_sha256"] != plan["input_sha256"]
            assert (await call("plan", job="hair")) == plan
            assert (await call("solve", job="soft", run="soft1", input_sha256=soft["input_sha256"]))[
                "status"
            ] == "ok"
            kw = {"job": "hair", "run": "try1"}
            assert (await call("solve", **kw, input_sha256="a" * 64))["code"] == "stale"
            report = await call("solve", **kw, input_sha256=plan["input_sha256"])
            assert report["status"] == "ok"
            assert (await call("solve", **kw, input_sha256=plan["input_sha256"]))["code"] == "exists"
            peak = report["trials"][report["selected"]]["travel_m"]
            kw.update(point=peak["point"], frame=peak["frame"])
            trace = await call("inspect", **kw)
            assert trace["status"] == "ok" and 1 <= len(trace["trace"]) <= 5
            assert (await call("inspect", **kw, radius=9))["code"] == "range"
            with (root / "try1/points.f32").open("r+b") as output:
                output.write(b"BAD!")
            assert (await call("inspect", **kw))["code"] == "digest"
            print(
                "MCP OK: discovery, combat plan and bake, confinement, variant, stale plan, solve, no overwrite, trace, integrity"
            )


asyncio.run(run())
