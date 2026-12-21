"""Developer-side generation of the read-only name, qualifier and spelling indexes."""

from places import search_key

# Canada Post, "Canadian provinces and territories", Addressing guidelines:
# https://www.canadapost-postescanada.ca/cpc/en/support/articles/addressing-guidelines/symbols-and-abbreviations.page
CANADIAN_POSTAL = {
    "Alberta": "ab", "British Columbia": "bc", "Manitoba": "mb",
    "New Brunswick": "nb", "Newfoundland and Labrador": "nl", "Northwest Territories": "nt",
    "Nova Scotia": "ns", "Nunavut": "nu", "Ontario": "on", "Prince Edward Island": "pe",
    "Quebec": "qc", "Saskatchewan": "sk", "Yukon": "yt",
}


def create(db):
    db.execute("""CREATE TABLE place_names (
        key TEXT NOT NULL, place_id INTEGER NOT NULL, alternate INTEGER NOT NULL,
        PRIMARY KEY(key, place_id)) WITHOUT ROWID""")


def add(db, gid, name, ascii_name, alternates):
    if isinstance(alternates, str):
        alternates = alternates.split(",")
    canonical = search_key(name)
    names = {search_key(alias) for alias in (ascii_name, *alternates) if alias}
    names.add(canonical)
    db.executemany("INSERT INTO place_names VALUES (?,?,?)",
                   ((key, gid, int(key != canonical)) for key in sorted(names) if key))


def finalize(db):
    db.executemany("""INSERT OR IGNORE INTO place_names
        SELECT ?, id, 1 FROM places WHERE country_code='CA'
        AND kind IN ('Province','Territory') AND name_key=?""",
        ((code, search_key(name)) for name, code in CANADIAN_POSTAL.items()))
    # The trigram dictionary stores each spelling once, even for names shared
    # by hundreds of places. The name index resolves spellings back to records.
    db.executescript("""
        CREATE VIRTUAL TABLE spellings USING fts5(
            key, tokenize='trigram', detail=none
        );
        INSERT INTO spellings(key) SELECT DISTINCT key FROM place_names
            WHERE length(key) BETWEEN 3 AND 96 ORDER BY key;
        INSERT INTO spellings(spellings) VALUES ('optimize');
        CREATE TABLE qualifiers (
            key TEXT NOT NULL, cc TEXT NOT NULL, admin TEXT NOT NULL,
            PRIMARY KEY(key, cc, admin)) WITHOUT ROWID;
        CREATE TABLE quick_prefix (
            prefix TEXT NOT NULL, place_id INTEGER NOT NULL, alternate INTEGER NOT NULL,
            PRIMARY KEY(prefix, place_id)) WITHOUT ROWID;
        CREATE INDEX places_area ON places(country_code, admin_code, population DESC);
        CREATE INDEX places_country_population ON places(country_code, population DESC);
        CREATE INDEX place_names_by_id ON place_names(place_id);
    """)
    for gid, cc, admin, kind in db.execute("""SELECT id, country_code, admin_code, kind
                FROM places WHERE kind IN ('Country','Territory','State','Province','Region')"""):
        area = admin or ""
        db.execute("""INSERT OR IGNORE INTO qualifiers
                      SELECT key, ?, ? FROM place_names WHERE place_id=?""", (cc, area, gid))
        # GeoNames uses postal abbreviations as US admin1 codes. Other
        # countries often use unrelated numbers, which are poor queries.
        if not area or cc == "US":
            code = area or cc
            db.execute("INSERT OR IGNORE INTO qualifiers VALUES (?,?,?)", (search_key(code), cc, area))
    db.execute("DROP INDEX place_names_by_id")
    # For very broad prefixes precompute the first page. Rare prefixes and
    # longer queries use the ordinary B-tree directly. No query cache is written.
    for width in (1, 2, 3):
        db.execute("""WITH candidates AS (
                SELECT substr(n.key,1,?) AS prefix, n.place_id, min(n.alternate) AS alt, p.population
                FROM place_names n JOIN places p ON p.id=n.place_id WHERE length(n.key)>=?
                GROUP BY prefix, n.place_id
            ), ranked AS (
                SELECT prefix, place_id, alt,
                    row_number() OVER (PARTITION BY prefix ORDER BY alt, population DESC, place_id) AS pos,
                    count(*) OVER (PARTITION BY prefix) AS total FROM candidates
            )
            INSERT INTO quick_prefix
            SELECT prefix,place_id,alt FROM ranked WHERE total>256 AND pos<=80""", (width, width))
# SPDX-License-Identifier: MPL-2.0
