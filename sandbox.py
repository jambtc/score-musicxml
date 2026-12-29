"""Run each public conversion in a fresh Linux namespace."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent


def isolated(directory):
    python = Path(sys.executable)
    # uv can link to a version alias outside the project.
    base = Path(os.readlink(python)).parent.parent
    if not base.is_absolute() or base == Path("/"):
        raise ValueError("Expected an absolute uv Python symlink")
    args = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        sys.base_prefix,
        str(base),
        "--ro-bind",
        str(ROOT / ".venv"),
        "/app/.venv",
        "--ro-bind",
        str(ROOT / "schema"),
        "/app/schema",
        "--bind",
        directory,
        "/work",
        "--chdir",
        "/work",
        "--setenv",
        "HOME",
        "/work",
    ]
    for path in ROOT.glob("*.py"):
        args.extend(["--ro-bind", str(path), "/app/" + path.name])
    return [*args, "/app/.venv/bin/python", "/app/worker.py"]


if __name__ == "__main__":
    # Run inside the service before opening its listening socket.
    import json
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "score.pdf").write_bytes(b"%PDF-")
        result = subprocess.run(
            [*isolated(folder), "5"],
            check=True,
            timeout=15,
            capture_output=True,
            env={"PATH": os.defpath},
        )
        if json.loads(result.stdout) != {"error": "Invalid or encrypted PDF"}:
            raise SystemExit("Sandbox check failed")
