import warnings

import bpy
from src import make_scene


def test_REQ_001_a_scene_has_a_crate():
    make_scene.build()
    assert "Crate" in bpy.data.objects, "no object named Crate"


def test_REQ_001_b_crate_sits_on_the_floor():
    make_scene.build()
    crate = bpy.data.objects["Crate"]
    warnings.warn("the crate has no material yet", UserWarning)
    assert abs(crate.location.z - 2.0) < 1e-6, f"crate centre at z={crate.location.z}, expected 2.0"
