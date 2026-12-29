"""Expand the audited FirstWorker XcodeGen input in a fresh, independent directory."""
import argparse
import plistlib
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEMO = "com.swiftpython.demo.firstworker"


def once(text, key, value):
    if text.count(key) != 1:
        raise ValueError(f"unexpected FirstWorker template at {key!r}")
    return text.replace(key, value)


def generate(kit, output, host, workers, group=None):
    if type(workers) is not int or not 1 <= workers <= 64:
        raise ValueError("expected 1...64 workers")
    for identifier in ([host, group] if group is not None else [host]):
        if not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", identifier) or len(identifier) > 255:
            raise ValueError("invalid bundle or group identifier")
    if group is not None and not group.startswith("group."):
        raise ValueError("expected group.<identifier>")
    if len(f"{host}.calculation{workers}") > 255:
        raise ValueError("worker identifier too long")
    if output.parent.resolve() != kit.resolve().parent or kit.name != "SwiftPython-iOS":
        raise ValueError("create the project beside SwiftPython-iOS")
    example = kit / "Example"
    template = once((example / "project.yml").read_text(), DEMO, host)
    template = once(template, "    path: ..\n", "    path: ../SwiftPython-iOS\n")
    template = once(template, "../Integration/embed.sh", "../SwiftPython-iOS/Integration/embed.sh")
    prefix, rest = template.split("\n  Calculation:\n")
    worker, suffix = rest.split("\nschemes:\n")
    names = [f"Calculation{i}" for i in range(1, workers + 1)]
    prefix = once(prefix, "      - target: Calculation\n        embed: true",
                  "\n".join(f"      - target: {name}\n        embed: true" for name in names))
    item = "            - $(DEMO_IDENTIFIER).calculation"
    prefix = once(prefix, item, "\n".join(f"{item}{i}" for i in range(1, workers + 1)))
    if group:
        prefix = once(prefix, "    CODE_SIGN_STYLE: Automatic",
                      "    CODE_SIGN_STYLE: Automatic\n    CODE_SIGN_ENTITLEMENTS: Shared.entitlements")
    targets = []
    for i, name in enumerate(names, 1):
        body = once(worker, ".calculation'", f".calculation{i}'")
        body = once(body, "Generated/Worker-Info", f"Generated/{name}-Info")
        targets.append(f"\n  {name}:\n{body}")
    binding = (example / "Worker/Calculation.swift").read_text()
    bound = once(binding, DEMO, host)
    output.mkdir()
    if group:
        (output / "Shared.entitlements").write_bytes(plistlib.dumps(
            {"com.apple.security.application-groups": [group]}))
    (output / "project.yml").write_text(prefix + "".join(targets) + "\nschemes:\n" + suffix)
    for folder in ("App", "Worker"):
        (output / folder).mkdir()
    shutil.copyfile(example / "App/FirstWorker.swift", output / "App/FirstWorker.swift")
    (output / "Worker/Calculation.swift").write_text(bound)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory beside SwiftPython-iOS")
    parser.add_argument("--host", required=True, help="containing app bundle identifier")
    parser.add_argument("--workers", type=int, required=True, help="number of embedded extension identities")
    parser.add_argument("--group", help="optional provisioned App Group for the host and workers")
    generate(HERE.parent, **vars(parser.parse_args()))
