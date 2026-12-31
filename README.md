# MotionForge

MotionForge is an offline animation engine written in Blood. [Create combat clips](#combat-animation) from a character skeleton or solve secondary motion from moving attachment points. Both workflows produce reproducible takes and identify frames to review.

**0.2.0** · [MIT](LICENSE) · CPU · [Agent workflow](AGENTS.md) · [Wire format](#job-format)

| Profile | Model |
| --- | --- |
| `combat` | One-shot skeletal attacks with timed contacts, planted feet and weapon grips, or authored motion for arbitrary skeletons |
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
| `combat-plan JOB_DIR` | Validate combat.json and return the input fingerprint, bone order and track lengths without writing files. |
| `combat JOB_DIR NEW_DIR [expected_input_sha256]` | Bake a compatible set of attacks into rig.bytes and report.json. |
| `reach LIMBS.f32` | Solve elbow or knee positions for a batch of two-link limbs. Returns JSON without writing files. |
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
- `motion_combat_plan(job)` validates a skeleton and its attacks.
- `motion_combat(job, run, input_sha256)` bakes a matching plan into a fresh take.

## Combat animation

Start with a [fighter](examples/combat.py) or a [four-bone creature](examples/bite.py). Both examples generate editable `combat.json` files. Use fresh folders for each take.

```sh
python3 examples/combat.py outputs/fighter
bin/motionforge combat-plan outputs/fighter
bin/motionforge combat outputs/fighter outputs/fighter-01
python3 examples/bite.py outputs/creature
bin/motionforge combat outputs/creature outputs/bite-01
```

### Import a character

For an existing RFG2 character, [the optional importer](examples/rfg2.py) reads the bind skeleton, converts its axes and verifies the job with the local engine. The first command lists the bones in authoring space. The second creates a new job. No game files are modified.

```sh
python3 examples/rfg2.py character.bytes
python3 examples/rfg2.py character.bytes outputs/hero
bin/motionforge combat outputs/hero outputs/hero-01
```

By default the importer uses the parent chains of `hand-1`, `hand1`, `foot1` and `foot-1`. It assumes the first hand strikes with a bare fist. Inspect the mapping and measure the weapon before using the result. Add `--tip X Y Z` and `--guard shield` when importing a shield user. To reuse an existing setup, add `--template path/to/combat.json`. This replaces the template's skeleton with the new one and keeps the attack settings. For other anatomies, match the marker and curve names to the listed bones and use a keyed template. Review the stance, contact positions and any extra limbs on every new character.

### Map a fighter once

1. Export a neutral fighting stance, with +Y forward and Z up, in metres. Provide one root and list parents before children. Each bone has a unique name, a parent index (−1 for the root), a parent-local offset and an absolute parent-local unit quaternion `{x,y,z,w}`. Preserve the original axes and bone order when importing the result.
2. Set `binding` to the names of the hips, spine, chest and head. Use an empty string for a missing chest. Map `arm`, `off_arm`, `lead_leg` and `rear_leg` from the proximal joint to the distal joint. Each limb needs three consecutive bones, such as shoulder, elbow and wrist. Passive spacers between the torso and shoulders are fine. Swap the arm roles for a left-handed attack. To anchor the hips of a legless fighter, set both leg arrays to `[]`. For more than two legs, add up to six three-joint arrays under `binding.extra_legs`. The importer recognizes `footH1` and `footH-1` as additional hind feet.
3. Measure `tip` in the active wrist's local frame. Use a zero vector for a fist. Choose `guard` from `free`, `shield`, `paired` or `two_hand`. The last mode locks the relative wrist transform from the supplied stance. Place both hands on the weapon before exporting. The paired mode keeps the other blade in guard and tracks one striking tip per clip.
4. Optionally add `binding.accents` for a tail, plume or other accessory. Each entry specifies a bone, a delay in normalized motion time (0–0.18) and an XYZ rotation vector in local degrees (length up to 45). These joints must sit outside the paths to mapped bones.

### Direct each attack

Use `sweep` for a horizontal cut, `overhead` for a downward blow, `thrust` for a forward drive or `command` for a signal. All four coordinate weight transfer, torso turn, gaze, weapon travel and recovery. Each starts and ends in the supplied stance. The feet stay planted. There is no automatic step towards a distant target.

- Set `duration` in seconds (0.4–5), `contact` as a fraction of duration (0.30–0.70) and `power` as a motion scale (0.4–1.35). The engine snaps contact to the closest output frame and retimes both sides of the action to preserve that pose.
- Set `aim` to false for a free swing and supply a zero `target`. With `aim` true, supply the desired world-space impact point in the same space as the skeleton. The engine adjusts the active arm around impact and measures the tip after reconstructing the exported pose.
- For a different anatomy, use a `marker` with a bone and local tip in place of `binding`. Use `kind: "keyed"` and supply per-bone `curves` as in the bite example. Supply increasing phases strictly between 0 and 1. Offsets add to the parent-local rest offset. Rotations apply X, then Y, then Z in rest space. Power scales both. Monotone cubic interpolation adds neutral endpoints with zero tangents. In this mode you author the support and grip. Aiming checks the marker without moving it.

### Review a take

The [Unity reader](#unity-playback) loads `rig.bytes` directly. The engine preserves bone order, converts XYZ to Unity (−X, Z, Y) and writes one non-looping MFR2 track per attack. Read `report.json` alongside the clip. Match tracks by name. Trigger effects when playback crosses `contact_seconds`, or use `contact_frame / (frames - 1)` for normalized playback. Do not rely on an exact frame match during slow or fast playback.

Inspect the tip at contact, the interval ending at `peak_frame` for peak speed and the bone and frame in `step_degrees` for the fastest joint change. Indices start at zero. The whole batch is rejected if a joint changes more than 90° in one sample, a planted ankle or shared grip drifts by more than 0.1 mm, or an aimed contact misses by more than 2 mm. Disabled checks report zero. A rejected batch returns measurements on stdout and leaves the destination available for a retry.

These are checks at exported sample times. Review the skinned mesh at normal speed and between samples for anatomical limits, collisions, silhouettes and continuity with adjacent actions. For secondary motion, use those same poses to drive the hair and cloth jobs. Keep the original animation as a fallback.

## Two-link reach (CLI)

Use `bin/motionforge reach LIMBS.f32` to pose an arm or leg before generating
secondary motion. Each record contains 11 little-endian float32 values in
metres, in one coordinate system. Supply the start point XYZ, target XYZ,
bend hint point XYZ, upper length and lower length. Use a shoulder, wrist
goal and elbow hint for a weapon arm, or a hip, fixed ankle and knee hint
for a planted leg. The hint is a point on the desired side of the limb.
Keep it on a consistent side across poses. Records are independent.

Supply 1–16,384 records, points within 100 m of the origin and lengths
from 0.001 to 10 m. The target must be at least 0.1 mm from the start.
Keep the hint at least 0.1 mm off the start-to-target line. An invalid
record rejects the batch. Each entry in `poses` contains `bend` and `end`
points with `x`, `y`, `z` fields and a `clamped` flag. When the flag is true,
the endpoint is the closest reachable point along the ray. Review the
root motion or grip before binding. The host chooses the twist, joint
limits and end orientation and converts these positions to local keys.

## Unity playback

Fit the solved points to your character's skeleton in the host exporter. Keep the primary animation unchanged. Use the character's parent space and the host clip's own frame times. The packer accepts two files in a directory.

- `rig.json` lists the bones and tracks. Use the example at `operations["pack-rig"]["rig.json"]` in the schema. Each loop includes its matching endpoint.
- `poses.f32` stores seven little-endian float32 values per key, ordered by track, then frame, then bone. Use XYZ translation relative to the bind offset in metres, followed by an absolute parent-local unit quaternion XYZW. Both use Unity axes.

Run `bin/motionforge pack-rig prepared packed`. Check the SHA-256 of `packed/rig.bytes` against `packed/report.json`. Copy the bytes as a TextAsset and include [MotionForgeRig.cs](integrations/unity/MotionForgeRig.cs) in your Unity project.

```cs
var rig = MotionForge.MotionForgeRig.Read(asset.bytes);
var map = rig.MapBones(runtimeBoneNames);
var track = rig.Tracks[0];
var pose = track.Sample(phase, boneIndex);
int joint = map[boneIndex];
```

Resolve bone names once. The map indexes the runtime skeleton by clip bone. Add `pose.Offset` to the local bind position of `joint` and use `pose.Rotation` as its local orientation. Leave runtime-only joints on their original animation. Name mapping requires a compatible hierarchy and bind pose. The reader returns System.Numerics values. Use `Key(frame, boneIndex)` when the game already interpolates its own clips. Otherwise sample by normalized phase. Looped tracks wrap and one-shots clamp. Seeking and replay require no simulation history. Cache the result at load time and keep the original clips as a fallback.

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
blood build --release -o bin/motionforge
python3 tests/acceptance.py
python3 tests/combat.py
.venv/bin/python tests/mcp_smoke.py
```

Only the final test requires the optional adapter. Tests cover pinning, inverse mass, contact response, independent guides, malformed input, retries, rejection, reproducibility, settling, sampling at different frame rates and a real MCP client session. The combat suite decodes the final clip independently and checks feet, grips, rotations, attack directions, event timing and target error.
