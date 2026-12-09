"""Bundle a Git revision with prepared Windows x64 runtimes and web assets."""

from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
PREFIX = "soil-agent-windows-x64/"


def bundle_tree(archive: ZipFile, source: Path, destination: str, *, skip: set[str] | None = None) -> None:
    excluded = {"__pycache__", ".git", ".npmrc", "_virtualenv.pth", "_virtualenv.py"} | (skip or set())
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if not path.is_file() or excluded.intersection(relative.parts):
            continue
        if path.suffix in {".pyc", ".pdb", ".map"} or path.name == ".env" or path.name.startswith(".env."):
            continue
        archive.write(path, PREFIX + destination + "/" + relative.as_posix())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-home", type=Path, required=True)
    parser.add_argument("--node-home", type=Path, required=True)
    parser.add_argument("--python-packages", type=Path, required=True)
    parser.add_argument("--dsh-modules", type=Path, required=True)
    parser.add_argument("--frontend-dist", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ref", default="HEAD")
    args = parser.parse_args()

    expected = (
        args.python_home / "python.exe",
        args.python_home / "Lib" / "os.py",
        args.node_home / "node.exe",
        args.node_home / "LICENSE",
        args.python_packages / "fastapi" / "__init__.py",
        args.dsh_modules / "@deepseek-ai" / "dsh" / "lib" / "bin.js",
        args.frontend_dist / "index.html",
        args.frontend_dist / "agent.html",
    )
    for path in expected:
        if not path.is_file():
            parser.error(f"Missing required file: {path}")

    source = subprocess.check_output(["git", "archive", "--format=zip", args.ref], cwd=ROOT)
    with ZipFile(BytesIO(source)) as git_tree, ZipFile(args.output, "x", ZIP_DEFLATED, compresslevel=3) as bundle:
        for name in git_tree.namelist():
            if not name.endswith("/"):
                bundle.writestr(PREFIX + name, git_tree.read(name))
        for path in sorted(args.python_home.iterdir()):
            if path.is_file() and (path.suffix == ".dll" or path.name in {"python.exe", "LICENSE.txt"}):
                bundle.write(path, PREFIX + ".runtime/python/" + path.name)
        bundle_tree(bundle, args.python_home / "Lib", ".runtime/python/Lib", skip={"site-packages"})
        bundle_tree(bundle, args.python_home / "DLLs", ".runtime/python/DLLs")
        bundle_tree(bundle, args.python_packages, ".runtime/python/Lib/site-packages")
        for name in ("node.exe", "LICENSE"):
            bundle.write(args.node_home / name, PREFIX + ".runtime/node/" + name)
        bundle_tree(bundle, args.frontend_dist, "frontend/dist")
        bundle_tree(bundle, args.dsh_modules, "deploy/dsh-runtime/node_modules")

    print(f"{args.output}: {args.output.stat().st_size / 1024**2:.1f} MiB")


if __name__ == "__main__":
    main()
