"""Precompile immutable app resources in place before the containing app is signed."""

import importlib.util
import os
from pathlib import Path
import py_compile
import sys


def fail(message):
    raise SystemExit(f"error: SwiftPython bytecode: {message}")


def sources(app, relative):
    path = Path(relative)
    if not path.parts or path.is_absolute() or ".." in path.parts:
        fail(f"expected an app-relative directory, got {relative!r}")
    root = app / path
    if not root.is_dir() or root.resolve() != root:
        fail(f"missing or linked directory {relative!r}")
    # Only traverse app resources. Never follow developer links or write
    # through linked cache directories, including on an incremental build.
    for folder, dirs, files in os.walk(root, onerror=fail):
        folder = Path(folder)
        if any((folder / name).is_symlink() for name in dirs + files):
            fail(f"linked resource under {folder.relative_to(app)}")
        if "__pycache__" in dirs:
            dirs.remove("__pycache__")
        for name in files:
            if name.endswith(".py"):
                yield folder / name


def main():
    if (sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 13)
            or importlib.util.MAGIC_NUMBER.hex() != "f30d0d0a"):
        fail("expected a compatible CPython 3.13 interpreter")
    app = Path(sys.argv[1]).resolve(strict=True)
    if app.suffix != ".app":
        fail("expected the containing application")
    roots = ["python/lib/python3.13"]
    extra = os.environ.get("SWIFTPYTHON_BYTECODE_ROOTS", "")
    if extra:
        roots.extend(extra.split(":"))
    files = sorted({src for root in roots for src in sources(app, root)})
    for src in files:
        # Always rebuild. The signed copy is immutable, so imports can skip
        # re-reading source to validate timestamps or hashes on the device.
        py_compile.compile(
            str(src), dfile=str(src.relative_to(app)), doraise=True, optimize=0,
            invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
        )
    print(f"SwiftPython precompiled {len(files)} modules for the signed app")


if __name__ == "__main__":
    main()
