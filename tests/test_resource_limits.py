"""Real cgroup budgets, and low-contrast footage that must not become a webcam."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, ".")
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-resources-")
from studio import load, facecam
import numpy as np

with tempfile.TemporaryDirectory(prefix="pc-cgroup-") as tmp:
    root = Path(tmp)
    (root / "cpu.stat").write_text("usage_usec 1500000\n")
    (root / "cpu.max").write_text("200000 100000\n")
    (root / "memory.max").write_text("2000000000")
    (root / "memory.current").write_text("1800000000")
    (root / "memory.stat").write_text("inactive_file 100000000\n")
    with patch.object(load, "_cgroup_dirs", return_value=[root]), \
            patch.object(load.os, "sched_getaffinity", return_value={0, 1, 2}), \
            patch.object(load.time, "monotonic", return_value=10):
        assert load._container_cpu_times() == (1_500_000, 20_000_000)
        assert 0.29 <= load._ram_free_gb() <= 0.3
        (root / "cpu.max").write_text("max 100000\n")
        assert load._container_cpu_times() == (1_500_000, 30_000_000)
        parent = root / "parent"
        parent.mkdir()
        (parent / "cpu.max").write_text("50000 100000\n")
        with patch.object(load, "_cgroup_dirs", return_value=[root, parent]):
            assert load._container_cpu_times() == (1_500_000, 5_000_000)
        (root / "cpu.stat").write_text("garbled")
        assert load._container_cpu_times() is None

# Noise below the old six-level threshold still moves just like the game. Its compression
# blocks are not a still camera, however crisp their borders are.
still = np.full((facecam.H, facecam.W), 4.0, dtype=np.float32)
light = np.full_like(still, 20.0)
a, b = int(facecam.W * .25), int(facecam.H * .25)
assert facecam._plausible(0, 0, a, b, still, light, 4.0) is None
still[:b, :a] = .2
assert facecam._plausible(0, 0, a, b, still, light, 4.0) is not None
# Even noise below one grey level must not become a high-confidence camera.
for game in (0.99, 0.5, 0.2):
    still = np.full((facecam.H, facecam.W), game, dtype=np.float32)
    assert facecam._plausible(0, 0, a, b, still, light, game) is None
    still[:b, :a] = game * .05
    assert facecam._plausible(0, 0, a, b, still, light, game) is not None
print("Resource budgets and low-contrast webcam checks passed")
