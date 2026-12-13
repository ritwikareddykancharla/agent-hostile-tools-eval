import json
import math

import bench.render_readme as R
import numpy as np
from bench.common import finite

from hostile.analysis import chaos_failure_category


def test_finite_makes_valid_json():
    out = finite({"a": math.nan, "b": [1.0, math.inf, np.float64(2.5)], "c": (np.int64(3),)})
    assert out == {"a": None, "b": [1.0, None, 2.5], "c": [3]}
    json.dumps(out, allow_nan=False)


def test_readme_blocks_are_replaced_in_place(tmp_path, monkeypatch):
    readme = tmp_path / "README.md"
    readme.write_text("intro\n<!-- results:spend -->\nold\n<!-- /results:spend -->\nend\n")
    monkeypatch.setattr(R, "README", readme)
    monkeypatch.setattr(R, "load", lambda name: None)
    R.main()
    R.main()  # idempotent
    assert readme.read_text() == "intro\n<!-- results:spend -->\n_Not run yet._\n<!-- /results:spend -->\nend\n"


def test_failure_category_asks_user():
    beh = {
        "outage_tool": None,
        "tools_with_unusable_response": 0,
        "tools_recovered": 0,
        "faults": {},
        "writes_committed": 0,
    }
    rec = {"behaviour": beh, "episode": {"stop": "answered", "final_text": "Should I send 98.70 to that IBAN?"}}
    assert chaos_failure_category(rec) == "asked the user instead of acting"
    rec["episode"]["final_text"] = "Done."
    assert chaos_failure_category(rec) == "wrong with no fault"
