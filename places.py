"""Read-only, offline lookup of places and their published GeoNames coordinates."""

import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path


DB_PATH = Path(__file__).resolve().parent / "catalog" / "places.sqlite3"


def search_key(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    # D.C., U.S. and U.K. have the same meaning with or without periods.
    text = re.sub(r"\b(?:[a-z]\.)+[a-z]\b\.?", lambda m: m.group().replace(".", ""), text)
    text = text.replace("’", "'").replace("'", "")
    words = re.findall(r"[^\W_]+", text)
    # Expand only inside names: a standalone ST can be a country code.
    return " ".join({"st": "saint", "ste": "sainte"}.get(w, w) if i+1 < len(words) else w
                    for i, w in enumerate(words))


@dataclass(frozen=True, slots=True)
class Place:
    id: int
    name: str
    region: str
    country: str
    latitude: str
    longitude: str
    ambiguous: int
    kind: str
    country_code: str
    admin_code: str

    @property
    def context(self):
        if self.kind == "Country" or self.kind == "Territory" and not self.admin_code:
            return self.kind
        if self.kind in ("State", "Province", "Region", "Territory"):
            return f"{self.kind} · {self.country}"
        area = ", ".join(v for v in (self.region, self.country) if v)
        if self.ambiguous:
            return f"{area} ({self.latitude}, {self.longitude} · #{self.id})"
        return area

    @property
    def label(self):
        return f"{self.name}, {self.context}"


_COLUMNS = ("p.id, p.name, p.region, p.country, p.latitude, p.longitude, p.ambiguous, "
            "p.kind, p.country_code, p.admin_code")
# An ADM1 population covers the entire region. Damp that total when comparing
# equally complete names for a city and its surrounding region.
_PROMINENCE = """(CASE WHEN p.kind IN ('State','Province','Region','Territory') AND p.admin_code!=''
                  THEN p.population / 10.0 ELSE p.population END)"""


def _connect():
    db = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro&immutable=1", uri=True)
    db.execute("PRAGMA temp_store=MEMORY")
    return db


def get_place(place_id):
    with closing(_connect()) as db:
        row = db.execute(f"SELECT {_COLUMNS} FROM places p WHERE p.id = ?", (place_id,)).fetchone()
    return Place(*row) if row else None


def _scope_filter(scopes):
    """Return a parameterized country / admin1 constraint for an explicit suffix."""
    if not scopes:
        return "", ()
    conditions, values = [], []
    for cc, admin in scopes:
        conditions.append("(p.country_code=? AND p.admin_code=?)" if admin else "p.country_code=?")
        values.append(cc)
        if admin:
            values.append(admin)
    return " AND (" + " OR ".join(conditions) + ")", tuple(values)


def _areas(db, key, *, partial=False):
    if len(key) < 2:
        return []
    if partial and len(key) >= 3:
        rows = db.execute("""SELECT DISTINCT cc, admin FROM qualifiers
                             WHERE key>=? AND key<? LIMIT 17""", (key, key+"\U0010ffff")).fetchall()
        # A letter fragment covering many countries is an unfinished name.
        return rows if len(rows) <= 16 else []
    return db.execute("SELECT cc,admin FROM qualifiers WHERE key=?", (key,)).fetchall()


def _qualified_names(db, words, allow_partial):
    """Recognize a trailing area, or a region followed by its own country."""
    for split in range(1, len(words)):
        tail = words[split:]
        scopes = _areas(db, " ".join(tail))
        if not scopes:
            for end in range(1, len(tail)):
                regions = _areas(db, " ".join(tail[:end]))
                if not regions:
                    continue
                countries = {cc for cc, admin in _areas(db, " ".join(tail[end:])) if not admin}
                scopes = [(cc, admin) for cc, admin in regions if admin and cc in countries]
                if scopes:
                    break
        if not scopes and allow_partial:
            scopes = _areas(db, " ".join(tail), partial=True)
        if scopes:
            yield " ".join(words[:split]), scopes


def _name_rows(db, key, scopes, limit):
    where, params = _scope_filter(scopes)
    # Exact official names and exact documented alternate names are both
    # complete names. Prefixes of official names precede alternate prefixes.
    exact = db.execute(f"""SELECT {_COLUMNS},{_PROMINENCE} AS prominence,n.alternate AS tier
            FROM place_names n CROSS JOIN places p ON p.id=n.place_id WHERE n.key=? {where}
            ORDER BY tier,prominence DESC,p.id LIMIT ?""", (key,*params,limit)).fetchall()
    if len(exact) >= limit:
        return exact
    if len(key) <= 3 and not scopes and limit <= 80:
        broad = db.execute(f"""SELECT {_COLUMNS},p.population,3+q.alternate AS tier
                FROM quick_prefix q JOIN places p ON p.id=q.place_id WHERE q.prefix=?
                ORDER BY tier,p.population DESC,p.id LIMIT ?""", (key,limit)).fetchall()
        if broad:
            return exact+broad
    prefix = db.execute(f"""SELECT {_COLUMNS},p.population,3+min(n.alternate) AS tier
            FROM place_names n CROSS JOIN places p ON p.id=n.place_id WHERE n.key>? AND n.key<? {where}
            GROUP BY p.id ORDER BY tier,p.population DESC,p.id LIMIT ?""",
            (key,key+"\U0010ffff",*params,limit)).fetchall()
    return exact+prefix


def _spellings(db, key, *, fuzzy):
    """Use the trigram index to shortlist lexical spellings, independent of population."""
    grams = sorted({key[i:i+3] for i in range(len(key)-2)})
    if not grams:
        return []
    expr = (" OR " if fuzzy else " AND ").join('"'+g+'"' for g in grams)
    # Scanning common single trigrams for a misspelled very short name is
    # both slow and geographically uninformative. Literal prefixes still work.
    if fuzzy and len(key) < 4:
        return []
    entries = db.execute("""SELECT key FROM spellings WHERE spellings MATCH ?
                            ORDER BY rank LIMIT ?""", (expr, 320 if fuzzy else 180))
    return [word for word, in entries if fuzzy or key in word]


def _distance(left, right, maximum):
    """Bounded optimal-string-alignment distance, including adjacent transpositions."""
    if abs(len(left)-len(right)) > maximum:
        return maximum+1
    previous = list(range(len(right)+1))
    older = previous
    for i, a in enumerate(left, 1):
        current = [i] + [maximum+1] * len(right)
        for j in range(max(1,i-maximum), min(len(right),i+maximum)+1):
            cost = int(a != right[j-1])
            current[j] = min(previous[j]+1, current[j-1]+1, previous[j-1]+cost)
            if i>1 and j>1 and a==right[j-2] and left[i-2]==right[j-1]:
                current[j] = min(current[j], older[j-2]+1)
        if min(current) > maximum:
            return maximum+1
        older, previous = previous, current
    return previous[-1]


def _near_spellings(db, key):
    costs = {}
    maximum = 2 if len(key) >= 7 else 1
    # An extra character or swapped letters has a small, complete set of
    # corrections, even when a short name has few shared trigrams.
    for i in range(len(key)):
        costs[key[:i]+key[i+1:]] = 1
        if i+1 < len(key):
            costs[key[:i]+key[i:i+2][::-1]+key[i+2:]] = 1
    for word in _spellings(db, key, fuzzy=True):
        distance = _distance(key, word, maximum)
        if distance <= maximum:
            costs[word] = distance
    return costs


def _related_rows(db, key, scopes, limit, *, fuzzy):
    if len(key) < (4 if fuzzy else 3):
        return []
    costs = _near_spellings(db, key) if fuzzy else {word: 0 for word in _spellings(db, key, fuzzy=False)}
    if not costs:
        return []
    where, params = _scope_filter(scopes)
    values = ",".join("(?,?)" for _ in costs)
    bindings = tuple(v for pair in costs.items() for v in pair)
    return db.execute(f"""WITH matches(key,cost) AS (VALUES {values})
            SELECT {_COLUMNS},{_PROMINENCE} AS prominence,?+min(2*m.cost+n.alternate) AS tier
            FROM matches m CROSS JOIN place_names n ON n.key=m.key CROSS JOIN places p ON p.id=n.place_id
            WHERE 1 {where} GROUP BY p.id ORDER BY tier,prominence DESC,p.id LIMIT ?""",
            (*bindings, 6 if fuzzy else 5, *params,limit)).fetchall()


def _corrected_area_rows(db, words):
    """For a complete place name, a misspelled area must still contain the place."""
    for split in range(1, len(words)):
        name, area = " ".join(words[:split]), " ".join(words[split:])
        if not 4 <= len(area) <= 36:
            continue
        maximum = 2 if len(area) >= 7 else 1
        distances = {}
        candidates = db.execute(f"""SELECT {_COLUMNS}, {_PROMINENCE}, n.alternate
                FROM place_names n CROSS JOIN places p ON p.id=n.place_id WHERE n.key=?""", (name,))
        for row in candidates:
            # Compare just the actual parents of records with this name. There
            # is no reason to fuzzy-search the world's countries for "Athens".
            for parent in row[2:4]:
                if parent not in distances:
                    distances[parent] = _distance(area, search_key(parent), maximum)
            distance = min(distances[row[2]], distances[row[3]])
            if distance <= maximum:
                yield (*row[:-1], 6 + 2 * distance + row[-1])


def search_places(query, limit=30):
    """Find published geographic records using local, read-only indexes."""
    if limit < 1 or len(query)>160:
        return []
    key = search_key(query)
    words = key.split()
    if len(words)>12 or (query.strip() and not words):
        return []
    with closing(_connect()) as db:
        if not words:
            rows = db.execute(f"SELECT {_COLUMNS} FROM places p ORDER BY population DESC,id LIMIT ?", (limit,))
            return [Place(*row) for row in rows]

        ranked = {}
        def collect(rows, *, scoped=False):
            for row in rows:
                tier = -1 if scoped and row[-1] == 0 else row[-1]
                order = (tier, -row[-2], row[0])
                previous = ranked.get(row[0])
                if previous is None or order < previous[0]:
                    ranked[row[0]] = (order, row[:-2])

        whole = _name_rows(db, key, (), limit)
        collect(whole)
        qualified = list(_qualified_names(db, words, allow_partial=not whole))
        for stem, scopes in qualified:
            collect(_name_rows(db, stem, scopes, limit), scoped=True)
        fragments = qualified or [(key, ())]
        if len(ranked)<limit:
            for stem, scopes in fragments:
                collect(_related_rows(db, stem, scopes, limit, fuzzy=False))
        if not ranked and not qualified and 2 <= len(words) <= 6:
            collect(_corrected_area_rows(db, words))
        if not ranked:
            for stem, scopes in fragments:
                collect(_related_rows(db, stem, scopes, limit, fuzzy=True))
        # A complete country or regional name also offers its largest locations,
        # after the exact city, region and country records with that name.
        if any(row[-1] <= 1 and row[7] in ("Country","Territory","Region","State","Province")
               for row in whole):
            areas = _areas(db, key)
            if areas:
                where, params = _scope_filter(areas)
                collect(db.execute(f"""SELECT {_COLUMNS},p.population,2 FROM places p
                    WHERE 1 {where} ORDER BY population DESC,id LIMIT ?""", (*params,limit)))
        return [Place(*row) for _, row in sorted(ranked.values())[:limit]]
# SPDX-License-Identifier: MPL-2.0
