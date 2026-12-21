"""Read-only, offline lookup of camera tags observed together on public phone photos."""

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

CATALOG = Path(__file__).resolve().parent / "catalog" / "devices.json"


@dataclass(frozen=True)
class Observation:
    url: str
    member: str
    sha256: str
    tags: Mapping[str, str]
    software_kind: str
    gallery: str


@dataclass(frozen=True)
class Device:
    brand: str
    retail: str
    label: str
    make: str
    model: str
    software: tuple[str, ...]
    lenses: tuple[str, ...]
    observations: tuple[Observation, ...]


def _normalized(text):
    folded = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in folded if not unicodedata.combining(c))))


@lru_cache(maxsize=1)
def _catalog():
    document = json.loads(CATALOG.read_text(encoding="utf-8"))
    values, urls = document["values"], document["urls"]
    editing_software = {values[i] for i in document["editing_software"]}
    by_pair, index = {}, []
    for row in document["devices"]:
        observations = []
        for source in row["sources"]:
            tags = {tag: values[i] for tag, i in source["tags"].items()}
            kind = ""
            if tags.get("IFD0:Software", "").strip():
                kind = "editing software" if tags["IFD0:Software"] in editing_software else "recorded"
            observations.append(Observation(
                urls[source["url"]], source.get("member", ""), source["sha256"],
                MappingProxyType(tags), kind,
                urls[source["gallery"]] if "gallery" in source else "",
            ))
        first = observations[0].tags
        make, model = first["IFD0:Make"], first["IFD0:Model"]
        brand, retail = row["brand"], row["retail"]
        prefix = brand.split(" / ")[0]
        label = retail if retail.casefold().startswith(prefix.casefold()) else f"{prefix} {retail}"
        if model.casefold() != retail.casefold():
            label += f" ({model})"
        software = {o.tags["IFD0:Software"] for o in observations if o.software_kind == "recorded"}
        lenses = {o.tags["ExifIFD:LensModel"] for o in observations if o.tags.get("ExifIFD:LensModel", "").strip()}
        device = Device(brand, retail, label, make, model, tuple(sorted(software)),
                        tuple(sorted(lenses)), tuple(observations))
        by_pair[make, model] = device
        index.append((_normalized(" ".join((label, brand, make, model))), device))
    index.sort(key=lambda item: item[1].label.casefold())
    return by_pair, index


def find_device(make, model):
    """Return only an exact recorded Make/Model pairing, preserving case and spaces."""
    return _catalog()[0].get((make, model))


def search_devices(query="", limit=50):
    """Match brand, retail-name fragments and raw codes, ignoring punctuation and accents."""
    tokens = _normalized(query).split()
    results = []
    for key, device in _catalog()[1]:
        dense = key.replace(" ", "")
        if all(token in dense for token in tokens):
            results.append(device)
    if tokens:
        exact = _normalized(query).replace(" ", "")
        results.sort(key=lambda d: exact not in {
            _normalized(d.model).replace(" ", ""), _normalized(d.retail).replace(" ", ""),
            _normalized(d.label).replace(" ", ""),
        })
    return results if limit is None else results[:max(0, limit)]
# SPDX-License-Identifier: MPL-2.0
