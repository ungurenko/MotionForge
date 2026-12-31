"""A four-bone animal demonstrates custom motion without humanoid IK."""
import json
import sys
from pathlib import Path


def example():
    def xyz(x=0, y=0, z=0):
        return dict(x=x, y=y, z=z)

    def bone(name, parent, offset):
        return dict(name=name, parent=parent, offset=offset, rotation=dict(x=0, y=0, z=0, w=1))

    def pose(phase, pitch, forward=0):
        return dict(phase=phase, degrees=xyz(x=pitch), offset=xyz(y=forward))

    bones = [
        bone("body", -1, xyz(z=.8)), bone("neck", 0, xyz(y=.24, z=.12)),
        bone("head", 1, xyz(y=.30, z=.08)), bone("jaw", 2, xyz(y=.04, z=-.04)),
    ]
    curves = [
        dict(bone="body", keys=[pose(.25, 0, -.09), pose(.5, 0, .23), pose(.7, 0, .12)]),
        dict(bone="neck", keys=[pose(.27, 21), pose(.5, 0), pose(.58, -6), pose(.8, 5)]),
        dict(bone="head", keys=[pose(.31, -10), pose(.5, 0), pose(.59, 3)]),
        dict(bone="jaw", keys=[pose(.32, -34), pose(.43, -30), pose(.5, 0), pose(.68, -4)]),
    ]
    return dict(version=1, fps=60, bones=bones, marker=dict(bone="jaw", tip=xyz(y=.19)),
                attacks=[dict(name="bite", kind="keyed", duration=1, contact=.5, power=1,
                              aim=True, target=xyz(y=1, z=.96), curves=curves)])


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True)
    (folder / "combat.json").write_text(json.dumps(example(), indent=2) + "\n")
