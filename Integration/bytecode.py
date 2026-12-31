"""Precompile immutable app resources in place before the containing app is signed."""

import hashlib
import importlib.util
import os
from pathlib import Path
import py_compile
import sys
import tempfile
import zipfile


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


def pip_imports(stdlib):
    # The stdlib walker cannot see inside ensurepip's signed source wheel.
    # Produce a separate import archive in the app, never change the wheel.
    bundled = stdlib / "ensurepip" / "_bundled"
    if not bundled.exists():
        return
    wheels = list(bundled.glob("pip-*.whl"))
    if len(wheels) != 1 or not wheels[0].is_file():
        fail("expected one bundled pip wheel")
    with wheels[0].open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    # Pin the complete input, including the resource names and metadata.
    if digest != "fd7f4dfa8190e014013b9f08f3e973f4e4c26ffd179a204895533a7254813a70":
        fail("unexpected bundled pip wheel")
    target = bundled / f"swiftpython-pip-{digest}.zip"
    with tempfile.TemporaryDirectory(dir=bundled) as scratch:
        root = Path(scratch)
        src, pyc, archive = root / "module.py", root / "module.pyc", root / "imports.zip"
        with zipfile.ZipFile(wheels[0]) as wheel, zipfile.ZipFile(archive, "x") as out:
            # Fixed timestamps, order and module paths across build roots.
            for name in sorted(wheel.namelist()):
                data = wheel.read(name)
                out.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
                if name.endswith(".py"):
                    src.write_bytes(data)
                    py_compile.compile(
                        str(src), cfile=str(pyc), dfile=name, doraise=True, optimize=0,
                        invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH,
                    )
                    # zipimport expects adjacent .pyc files, not __pycache__.
                    out.writestr(zipfile.ZipInfo(name + "c"), pyc.read_bytes(),
                                 compress_type=zipfile.ZIP_DEFLATED)
        archive.replace(target)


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
    pip_imports(app / roots[0])
    print(f"SwiftPython precompiled {len(files)} modules for the signed app")


if __name__ == "__main__":
    main()
