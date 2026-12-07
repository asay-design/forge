import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from slug import slugify


def test_REQ_001_a_lowercases_and_joins():
    assert slugify("Hello World") == "hello-world"


def test_REQ_001_b_strips_punctuation():
    assert slugify("Hello, World!") == "hello-world"
