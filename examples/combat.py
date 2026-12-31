"""Write a standalone humanoid and four editable attacks. No game assets needed."""
import json
import sys
from pathlib import Path


def example():
    bones = []
    binding = {"hips": "pelvis", "spine": "waist", "chest": "ribs", "head": "skull"}

    def xyz(x, y, z):
        return dict(x=x, y=y, z=z)

    def bone(name, parent, x, y, z):
        bones.append(dict(name=name, parent=parent, offset=xyz(x, y, z),
                          rotation=dict(x=0, y=0, z=0, w=1)))
        return len(bones) - 1

    root = bone("root", -1, 0, 0, 0)
    hip = bone("pelvis", root, 0, 0, 1)
    waist = bone("waist", hip, 0, 0, .13)
    chest = bone("ribs", waist, 0, 0, .23)
    bone("skull", chest, 0, .02, .34)
    for side, letter in ((-1, "R"), (1, "L")):
        arm = [f"{letter}_{part}" for part in ("shoulder", "elbow", "wrist")]
        leg = [f"{letter}_{part}" for part in ("hip", "knee", "ankle")]
        binding["arm" if side < 0 else "off_arm"] = arm
        binding["lead_leg" if side < 0 else "rear_leg"] = leg
        shoulder = bone(arm[0], chest, .19 * side, 0, .16)
        elbow = bone(arm[1], shoulder, .105 * side, .015, -.30)
        wrist = bone(arm[2], elbow, .075 * side, .245, -.10)
        if side < 0:
            bone("blade", wrist, 0, .045, 0)
        thigh = bone(leg[0], hip, .10 * side, 0, 0)
        knee = bone(leg[1], thigh, .07 * side, .125 - side * .06, -.41)
        bone(leg[2], knee, .08 * side, -.125 - side * .06, -.45)
    binding["tip"] = xyz(0, .045, .78)
    attacks = [
        dict(name=name, kind=kind, duration=duration, contact=.48, power=power,
             aim=False, target=xyz(0, 0, 0))
        for name, kind, duration, power in [
            ("cut", "sweep", 1.1, 1.0), ("breaker", "overhead", 1.55, 1.12),
            ("lunge", "thrust", 1.25, 1.0), ("order", "command", 1.7, .9)
        ]
    ]
    return dict(version=1, fps=60, bones=bones, binding=binding, attacks=attacks)


def create(folder):
    folder = Path(folder)
    folder.mkdir(parents=True)
    (folder / "combat.json").write_text(json.dumps(example(), indent=2) + "\n")
    return folder


if __name__ == "__main__":
    create(sys.argv[1])
