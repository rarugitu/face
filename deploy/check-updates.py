"""Compares the software that Face is made of with the known security problems at https://osv.dev.

"make check-updates" runs this, and so does GitHub once a week. It covers the Python and npm
packages in the lock files, and libheif, libde265 and FFmpeg in the Dockerfile. It does not cover
Python, Debian and Postgres themselves: "make update" gets those. It sends only names and versions of
public packages. known-problems.toml lists what it leaves out, and why.
"""

import json
import re
import sys
import tomllib
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parent.parent
IGNORED = ROOT / "deploy" / "known-problems.toml"
OSV = "https://api.osv.dev/v1"


@dataclass(frozen=True, order=True)
class Package:
    kind: str  # as osv.dev calls it. "GIT" for a library that is built from a commit.
    name: str
    version: str

    def question(self) -> dict[str, Any]:
        if self.kind == "GIT":
            return {"commit": self.version}
        return {"package": {"ecosystem": self.kind, "name": self.name}, "version": self.version}


# Old versions with known problems. If osv.dev finds nothing in them, its silence means nothing.
PROOF = (
    Package("PyPI", "pillow", "9.0.0"),
    Package("npm", "react-router", "7.0.0"),
    Package("GIT", "libheif", "cd95b113d78d0696105a9e678cbd19487ee13d6c"),  # 1.19.5
    Package("GIT", "libde265", "7ba65889d3d6d8a0d99b5360b028243ba843be3a"),  # 1.0.16
    Package("GIT", "FFmpeg", "083443d67cb159ce469e5d902346b8d0c2cd1c93"),  # 7.0
)


def python_packages(file: str) -> Iterator[Package]:
    for package in tomllib.loads((ROOT / file).read_text())["package"]:
        if "registry" in package["source"]:  # not our own
            yield Package("PyPI", package["name"], package["version"])


def npm_packages(file: str) -> Iterator[Package]:
    """Reads only the names in the lists called "packages", as "  '@types/node@24.1.0':"."""
    inside = False
    for line in (ROOT / file).read_text().splitlines():
        if re.match(r"\S", line):
            inside = line == "packages:"
        elif inside and re.match(r"  \S", line):
            if not (found := re.fullmatch(r"  '?(@?[^@']+)@(\d[^'():]*)'?:", line)):
                raise SystemExit(f"Cannot understand this line in {file}: {line}")
            yield Package("npm", found[1], found[2])


def built_libraries(file: str) -> Iterator[Package]:
    fetched = r"https://github\.com/\S+/(\S+)\s*\\\n\s*([0-9a-f]{40})\b"
    for name, commit in re.findall(fetched, (ROOT / file).read_text()):
        yield Package("GIT", name, commit)


def ask(path: str, body: object = None) -> Any:
    data = json.dumps(body).encode() if body else None
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(f"{OSV}/{path}", data, headers)  # noqa: S310  # a fixed address
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
            return json.load(answer)
    except OSError as error:
        raise SystemExit(f"Nothing was checked. osv.dev does not answer: {error}") from error


def find_problems(packages: list[Package]) -> dict[Package, list[str]]:
    """The numbers of the known problems of each package."""
    found: dict[Package, list[str]] = {package: [] for package in packages}
    waiting = [(package, package.question()) for package in packages]
    while waiting:
        now, waiting = waiting[:500], waiting[500:]
        results = ask("querybatch", {"queries": [question for _, question in now]})["results"]
        for (package, question), result in zip(now, results, strict=True):
            found[package] += [problem["id"] for problem in result.get("vulns", [])]
            if more := result.get("next_page_token"):
                waiting.append((package, question | {"page_token": more}))
    return found


def fixed_versions(problem: dict[str, Any], package: Package) -> str:
    fixed = {
        event["fixed"]
        for affected in problem.get("affected", [])
        if package.kind == "GIT" or affected.get("package", {}).get("name") == package.name
        for versions in affected.get("ranges", [])
        for event in versions["events"]
        if "fixed" in event
    }
    return f"Fixed in {', '.join(sorted(fixed))}" if fixed else "No fixed version is known"


def main() -> None:
    files: dict[Package, list[str]] = {}  # the files that ask for each package
    for read, file in (
        (python_packages, "server/uv.lock"),
        (python_packages, "prototype/uv.lock"),
        (npm_packages, "web/pnpm-lock.yaml"),
        (built_libraries, "deploy/Dockerfile"),
    ):
        for package in read(file):
            files.setdefault(package, []).append(file)
    packages = sorted(files)
    libraries = {package.name for package in packages if package.kind == "GIT"}
    if libraries != {"libheif", "libde265", "FFmpeg"}:
        raise SystemExit("Cannot find the commits of all three libraries in deploy/Dockerfile")

    found = find_problems(sorted({*packages, *PROOF}))
    if silent := [package.name for package in PROOF if not found[package]]:
        raise SystemExit(f"This check is broken: osv.dev finds nothing in an old {silent[0]}")

    ignored = tomllib.loads(IGNORED.read_text())["problem"]
    unused = {(entry["id"], entry["package"]) for entry in ignored}
    bad = 0
    for package in packages:
        for number in found[package]:
            problem = ask(f"vulns/{number}")
            names = {number, *problem.get("aliases", [])}
            entry = next(
                (e for e in ignored if e["id"] in names and e["package"] == package.name), None
            )
            if entry:
                unused.discard((entry["id"], entry["package"]))
                if date.today() <= entry["until"]:
                    print(f"Left out until {entry['until']}: {entry['id']} in {package.name}")
                    continue
            bad += 1
            print(f"\n{package.name} {package.version}, from {' and '.join(files[package])}")
            print(f"  {', '.join(sorted(names))}")
            print(f"  {problem.get('summary') or problem.get('details', '').splitlines()[0]}")
            print(f"  {fixed_versions(problem, package)}")
            print(f"  https://osv.dev/{number}")
            if entry:
                print(f"  It was left out until {entry['until']}. Look at it again.")
    for number, name in sorted(unused):
        print(f"No longer needed in {IGNORED.name}: {number} in {name}")

    print()
    if bad:
        print(
            f"Known security problems: {bad}. Update these packages. If a problem cannot affect "
            f"Face, add it to deploy/{IGNORED.name}, with the reason and an end date."
        )
        sys.exit(1)
    print(f"No known security problems in {len(packages)} packages")


main()
