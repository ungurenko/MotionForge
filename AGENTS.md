# Running MotionForge as an agent

Work with one asset component at a time. Preserve its source rig and original animation. Keep prepared jobs and takes in a trusted working directory outside version control.

1. Discover the contract with `motion_schema` or `bin/motionforge schema`. When the executable is missing, run `mkdir -p bin && blood build --release -o bin/motionforge` in the repository root.
2. Get moving targets in a common world space. Compute hair guides from the head, clothing from the pelvis and fabric from its attachment. Remove any existing secondary offsets from those targets to avoid applying motion twice. Export the first row as the attachment. See `examples/scene.py` for packing.
3. Call `motion_plan` on a job ID. Check scale, warmup and the goal. The MCP workspace contains direct child directories. Use `motion_variant` for changes to responses or goals. Carry forward the hard limits specified by the owner.
4. Call `motion_solve` with a fresh run ID and the plan's `input_sha256`. In a shell, supply the same digest as the last argument to `solve`. Re-plan if it reports `stale`.
5. On `rejected`, inspect all `trials`. Keep the previous take. Locate each failing peak by frame and point. Check attachment paths and proxy radii for overlap, check target discontinuities for high strain, or try larger responses for excessive travel. Change one cause per iteration.
6. On `ok`, read `trials[selected]`. Pass the frame and point of its largest relevant peak to `motion_inspect` with radius 2. Compare the returned trajectory against the driver. Inspect the actual bound mesh including edges and trims between samples. Record visible issues separately from numerical acceptance.
7. For review, render the baseline and candidate on identical poses with the same camera, lighting and timing. Keep game assets, footage and caches private unless their owner specifically requests publication.

For engine changes, run the verification commands in README.md. Rebuild before testing the CLI or adapter. Keep all physics and candidate selection in Blood. The Python bridge handles transport and short sample reads.
