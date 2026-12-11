"""Keep tests separate from the private workspace chosen by the operator."""
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


_workspace = TemporaryDirectory(prefix="cv-tests-")
_fixture_data = Path(_workspace.name) / "data"
_fixture_data.mkdir()
for name in ("base_cv.json", "base_cv_bilingual.json"):
    shutil.copy2(Path(__file__).resolve().parents[1] / "app/data" / name, _fixture_data / name)
os.environ["CV_WORKSPACE"] = _workspace.name
os.environ["CV_REQUIRE_OWNER"] = "false"
