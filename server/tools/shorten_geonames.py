"""For developers: makes the list of towns in src/face/geonames/ from a GeoNames file.

GeoNames replaces its files every day, so the list cannot be downloaded while building. To renew it:

    curl -O https://download.geonames.org/export/dump/cities500.zip
    uv run python tools/shorten_geonames.py cities500.zip

Then change the date in src/face/geonames/LICENCE.txt. The next start of the app loads the new list.
"""

import argparse
import gzip
import io
import math
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from face.places import EARTH_RADIUS_KM, TOWNS

DISTRICT = "PPLX"
GONE = {"PPLH", "PPLQ", "PPLW", "PPLCH"}  # historical, abandoned and destroyed
# Capitals and seats of large regions, such as Versailles next to Paris, are towns of their own.
ALWAYS_A_TOWN = {"PPLC", "PPLA", "PPLA2"}

# GeoNames lists many districts, such as "Paris 16 Passy", and does not say which city they are in.
# A city is taken to be a circle with this many people per square kilometre.
DENSITY = 5000
DENSITY_FOR_DISTRICTS = 2500  # these are certainly part of a city, so look further


@dataclass
class Town:
    id: int
    name: str
    latitude: float
    longitude: float
    kind: str
    country_code: str
    population: int
    city: Town | None = None
    closeness: float = math.inf  # to the centre of that city: 0 is the centre, 1 the edge


def read(lines: Iterable[str]) -> Iterator[Town]:
    for line in lines:
        columns = line.rstrip("\n").split("\t")
        town = Town(
            id=int(columns[0]),
            name=columns[1].strip(),
            latitude=float(columns[4]),
            longitude=float(columns[5]),
            kind=columns[7],
            country_code=columns[8],
            population=int(columns[14] or 0),
        )
        if not town.name or "\\" in town.name or len(town.country_code) != 2:
            raise ValueError(f"Unexpected name or country for number {town.id}")
        if town.kind.startswith(("PPL", "STLMT")) and town.kind not in GONE:
            yield town


def distance_km(a: Town, b: Town) -> float:
    south, north = math.radians(a.latitude), math.radians(b.latitude)
    east = math.radians(b.longitude - a.longitude)
    part = (
        math.sin((north - south) / 2) ** 2
        + math.cos(south) * math.cos(north) * math.sin(east / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(min(1, math.sqrt(part)))


def join_districts(towns: list[Town]) -> list[Town]:
    """Finds the city of each district. Leaves out districts of an unknown city."""
    squares: defaultdict[tuple[int, int], list[Town]] = defaultdict(list)
    for town in towns:
        squares[math.floor(town.latitude), math.floor(town.longitude)].append(town)

    # From large to small, so it is known whether a place is a district before it is used as a city.
    for city in sorted(towns, key=lambda town: (-town.population, town.id)):
        if city.city or city.kind == DISTRICT or not city.population:
            continue
        row, column = math.floor(city.latitude), math.floor(city.longitude)
        for near in (
            town
            for r in range(row - 1, row + 2)
            for c in range(column - 1, column + 2)
            for town in squares.get((r, c), ())
        ):
            if (
                near.population >= city.population
                or near.country_code != city.country_code
                or near.kind in ALWAYS_A_TOWN
            ):
                continue
            density = DENSITY_FOR_DISTRICTS if near.kind == DISTRICT else DENSITY
            radius = math.sqrt(city.population / density / math.pi)
            if abs(near.latitude - city.latitude) * 111 > radius:  # quick, and rules out most
                continue
            closeness = distance_km(city, near) / radius
            if closeness < min(1, near.closeness):
                near.city, near.closeness = city, closeness
    return [town for town in towns if town.city or town.kind != DISTRICT]


def shorten(lines: Iterable[str]) -> str:
    """One line for each town: number, name, country, coordinates, its city, and people."""
    towns = sorted(join_districts(list(read(lines))), key=lambda town: town.id)
    return "".join(
        f"{town.id}\t{town.name}\t{town.country_code}"
        f"\t{town.latitude:.4f}\t{town.longitude:.4f}\t{town.city.id if town.city else ''}"
        f"\t{town.population}\n"
        for town in towns
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Makes the list of towns from a GeoNames file.")
    parser.add_argument("file", type=Path, help="cities500.zip from GeoNames")
    source: Path = parser.parse_args().file
    with zipfile.ZipFile(source) as archive, archive.open(f"{source.stem}.txt") as file:
        towns = shorten(io.TextIOWrapper(file, encoding="utf-8", newline="\n"))
    # Without the time, so that the same list always gives the same file.
    TOWNS.write_bytes(gzip.compress(towns.encode(), mtime=0))
    print(f"{towns.count('\n')} places, {TOWNS.stat().st_size} bytes")


if __name__ == "__main__":
    main()
