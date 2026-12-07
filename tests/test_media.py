"""Checks may save screenshots for the user (FORGE_MEDIA_DIR); the run records them and the board serves only images."""
import os

from test_runner import setup


SHOT = '''import os
def test_REQ_001_a_draws():
    d = os.environ.get("FORGE_MEDIA_DIR")
    if d:
        open(os.path.join(d, "REQ-001-a-map.png"), "wb").write(b"\\x89PNG fake")
        open(os.path.join(d, "notes.txt"), "w").write("not an image")
'''


def test_check_screenshots_are_collected_and_served_as_images_only(env):
    setup(env)
    os.makedirs(env.path("tests"), exist_ok=True)
    open(env.path("tests", "test_shot.py"), "w").write(SHOT)
    import kits
    out = os.path.join(env.root, ".forge", "runs", "RUN-0009", "results", "CHK-1-loop1")
    res = kits.run_checks(["tests"], env.root, out)
    assert res["media"] == ["tests/media/REQ-001-a-map.png"]
    import board_server as B
    data, ctype = B.run_media("RUN-0009", "CHK-1-loop1/tests/media/REQ-001-a-map.png")
    assert data.startswith(b"\x89PNG") and ctype == "image/png"
    for bad in ("CHK-1-loop1/tests/media/notes.txt", "../../../forge.yaml", "CHK-1-loop1/../../run.yaml.png", "%2e%2e/%2e%2e/x.png"):
        try:
            B.run_media("RUN-0009", bad)
            raise AssertionError(bad)
        except B.ApiError:
            pass
