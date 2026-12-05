from replaysmith.engine.validation.evidence_validity import defect_from_fix_patch, enclosing_function, named_locations

PATCH = ("--- a/src/x.py\n+++ b/src/x.py\n@@ -3,4 +3,4 @@\n ctx\n-old\n+new\n ctx2\n")


def test_defect_lines_are_buggy_file_line_numbers():
    assert defect_from_fix_patch(PATCH) == ("src/x.py", [4])


def test_enclosing_function_nested_and_outside():
    src = "def a():\n    x = 1\n    def b():\n        y = 2\n    return x\nz = 3\n"
    assert enclosing_function(src, 2) == "a" and enclosing_function(src, 4) == "b" and enclosing_function(src, 6) is None


def test_named_locations_parser():
    t = "- demo_shop/services/c.py:79 score=n/a (tied with 4 location(s))\n- a/b.py:5 score=1.0 (tied with 0 location(s))\n"
    assert named_locations(t) == [{"file": "demo_shop/services/c.py", "line": 79, "score": "n/a", "tied_with": 4},
                                  {"file": "a/b.py", "line": 5, "score": "1.0", "tied_with": 0}]


def test_named_locations_parses_c2_oracle_sentence():
    t = "Defect location (supplied by the evaluator, NOT produced by ReplaySmith): file src/demo_shop/services/c.py, function process_checkout()."
    assert named_locations(t) == [{"file": "src/demo_shop/services/c.py", "line": None, "function": "process_checkout", "oracle": True}]
