# MotionForge

An offline secondary motion solver for AI agents, written in Blood. Give it moving attachment points, a set of candidate responses and a motion goal. It tests each candidate, rejects limit violations and returns a point cache plus the exact frames to review.

**0.2.0** · [MIT](LICENSE) · CPU · [Agent workflow](AGENTS.md) · [Wire format](#job-format)

| Profile | Model |
| --- | --- |
| `banner` | Woven grid with wind pressure, shear, bend resistance and a pinned hoist |
| `hair` | Independent guide chains with cross-flow drag, inertia and shape retention |
| `coat` | Mass-weighted cloth panels with moving anchors and friction against moving spheres |

All profiles run locally. The solver has no package dependencies. The optional [MCP tools](#agent-tools) use Python. No artist assets, accounts or network services are needed to run the examples.

## Run a first job

Use [Blood 0.0.25](https://github.com/anomalyco/blood/tree/v0.0.25) and Python 3.9+ for the sample generator. Tested on macOS with Apple Silicon. Start in the repository root with a fresh `outputs/demo` directory name.

```sh
mkdir -p bin
blood build --release -o bin/motionforge
bin/motionforge schema
python3 examples/scene.py outputs/demo
bin/motionforge plan outputs/demo/hair
bin/motionforge solve outputs/demo/hair outputs/demo/take-01
```

The example creates three jobs called `hair`, `coat` and `banner`. Each includes a move followed by a stop. The last row should lag behind, oscillate and settle. To explore a new material or motion target, change the recipe and choose a new output directory.

## Agent tools

A single invocation writes one JSON value to stdout. The binary embeds its own schema. No shell parsing or progress log scraping is needed.

| Call | Effect |
| --- | --- |
| `schema` | Return the job schema, binary layout, operations and example. |
| `plan JOB_DIR` | Read and validate all three input files. Return the input fingerprint, point count, output size and substep count without writes. |
| `solve JOB_DIR NEW_DIR [expected_input_sha256]` | Optionally require the planned fingerprint. Evaluate all responses and write only an accepted result into a fresh directory. |
| `pack-rig RIG_DIR NEW_DIR` | Validate prepared joint keys and emit a [Unity clip](#unity-playback) plus its digest. |

Exit 0 means success. Exit 2 includes an error code and a repair hint. Exit 3 returns the measurements for rejected candidates and creates no directory. A complete run has a `report.json` written last. For solves, check its `status`, input fingerprint and output digest before binding. Version 0.2 uses a new plan fingerprint. Re-plan old jobs in a fresh run directory and retain the original takes.

### Optional Model Context Protocol (MCP)

For a local tool client, install the adapter in a dedicated Python 3.12 environment. The executable above must already be built.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r integrations/requirements.txt
.venv/bin/python integrations/mcp_server.py outputs/demo
```

The last line starts a stdio server. Configure your client with absolute paths for the interpreter, script and workspace. Use a dedicated directory containing trusted jobs. The server accepts direct child IDs only. It refuses traversal, symlinks and existing destinations. It does not sandbox other processes that can modify the workspace.

- `motion_schema()` discovers the contract.
- `motion_plan(job)` reads the recipe and validates its tracks.
- `motion_variant(job, variant, goal, responses)` creates a separately validated job. The source stays intact.
- `motion_solve(job, run, input_sha256)` requires a matching plan.
- `motion_inspect(job, run, point, frame, radius)` checks both fingerprints and returns up to 17 samples of one point and its target.
- `motion_pack_rig(job, run)` packages fitted joint keys in a fresh directory.

## Unity playback

Fit the solved points to your character's skeleton in the host exporter. Keep the primary animation unchanged. Use the character's parent space and the host clip's own frame times. The packer accepts two files in a directory.

- `rig.json` lists the bones and tracks. Use the example at `operations["pack-rig"]["rig.json"]` in the schema. Each loop includes its matching endpoint.
- `poses.f32` stores seven little-endian float32 values per key, ordered by track, then frame, then bone. Use XYZ translation relative to the bind offset in metres, followed by an absolute parent-local unit quaternion XYZW. Both use Unity axes.

Run `bin/motionforge pack-rig prepared packed`. Check the SHA-256 of `packed/rig.bytes` against `packed/report.json`. Copy the bytes as a TextAsset and include [MotionForgeRig.cs](integrations/unity/MotionForgeRig.cs) in your Unity project.

```cs
var rig = MotionForge.MotionForgeRig.Read(asset.bytes);
var track = rig.Tracks[0];
var pose = track.Sample(phase, boneIndex);
```

Resolve bone names once. Add `pose.Offset` to the local bind position and use `pose.Rotation` as the local orientation. The reader returns System.Numerics values. Use `Key(frame, boneIndex)` when the game already interpolates its own clips. Otherwise sample by normalized phase. Looped tracks wrap and one-shots clamp. Seeking and replay require no simulation history. Cache the result at load time and keep the original clips as a fallback.

## Job format

Use one job per independent panel or group of hair guides. The job directory contains three files. The [example generator](examples/scene.py) shows exact packing.

1. `job.json` describes dimensions, timing, profile, response multipliers and goal. Run `schema` for the required fields. All frames include warmup. Keep the driver steady for the warmup if the first visible frame should be settled.
2. `drive.f32` contains one record per frame. Each record stores `rows * cols` target XYZ positions, wind XYZ and then `spheres` moving XYZR colliders. Frame zero sets rest lengths. The first row is pinned. For hair, each column is a separate guide from root to tip.
3. `material.f32` contains one pair per point, in row-major order. The pair is tracking stiffness in N/m followed by mass in kg. Give every point positive mass and set pin stiffness to zero. A useful starting point for tracking frequency f in Hz is stiffness = mass × (2πf)². A response multiplier scales angular frequency. The solver rejects values above 210 rad/s for stability.

All arrays use headerless little-endian float32, right-handed XYZ space, Z up, metres and seconds. Use one consistent space for geometry, sphere centres and wind. The solver adds a 6 mm contact margin. Place collision proxies inside the relevant body part and check clearance on the final skinned mesh.

### Selection and output

The solver measures every retained frame. The hard limits are `max_strain` (absolute fractional distortion of primary links), `max_penetration_m` (remaining sphere overlap) and `max_travel_m` (offset from the driver). Pin error must also stay below 10 micrometres. Among eligible responses the closest to `tip_rms_m` wins. This soft target is the root mean square distance of the last row from its driver across all retained frames. The first candidate wins a tie.

`points.f32` contains the accepted XYZ animation with warmup removed. Seek to byte `12 * (frame * rows * cols + point)` for one sample. All indices are zero-based. The report includes all trials, the selected index, peak values with frame and point, and the SHA-256 digest of the accepted cache. The input fingerprint covers the normalized recipe and both arrays.

### Physical scope

The solver uses at least 300 substeps per second and seven alternating projection passes per substep. The [XPBD method](https://mmacklin.com/xpbd.pdf) motivates the compliant distance constraints. The hair and coat profiles share corrections by normalized inverse mass. The banner profile retains equal constraint weights and separate aerodynamic calibration. Tracking springs damp velocity relative to moving targets. Hair and coat use tangential friction when moving against a collider.

This version is an offline approximation for animation. It uses discrete sphere contacts. It does not model continuous collision detection, self-contact, interactions across separate jobs, or individual hair fibres. Strain and contact limits are sampled on the solver grid. Fine trim or a finger can still intersect between grid points. Inspect the bound mesh at full and intermediate frames before accepting an animation. Exact byte equality across CPU architectures or compiler versions is unverified.

## Verify

```sh
blood check
blood lint
blood test --release
python3 tests/acceptance.py
.venv/bin/python tests/mcp_smoke.py
```

Build the release binary first. Only the final test requires the optional adapter. Tests cover pinning, inverse mass, contact response, independent guides, malformed input, retries, rejection, reproducibility, settling, sampling at different frame rates and a real MCP client session.
