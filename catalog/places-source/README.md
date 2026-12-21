# Offline place catalog

The release-candidate catalog contains **241,894 distinct GeoNames IDs**. It includes 237,779 populated-place records, 3,865 first-order administrative areas and 250 country-level records. Each result retains the source decimal latitude and longitude of its representative point. These approximate place coordinates do not indicate a street address or the position where a photograph was made.

| Coverage | 66-test baseline | Release candidate |
| --- | ---: | ---: |
| Populated-place rows | 34,274 | 237,779 |
| U.S. populated-place rows | 3,413 | 21,793 |
| Selectable countries and dependent territories | 0 | 250 |
| Selectable first-order regions | 0 | 3,865 |

## Data and attribution

Place data © GeoNames contributors, used under CC BY 4.0. PhotoPrivacy joins the published records, retains their original WGS84 points, normalizes names for search and builds its own indexes. The source manifest identifies the files, dates, checksums and full-archive mirror revision. [GeoNames](https://www.geonames.org/) · [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/) · [GeoNames extract definitions](https://download.geonames.org/export/dump/readme.txt) · [Pinned manifest](manifest.json)

- The December 11, 2026 **cities500** archive includes settlements above 500 residents and local administrative seats down to PPLA4. It includes every name, ID and coordinate in the previous cities15000 snapshot. The cities1000 download was about 11 MiB and cities500 about 13 MiB. The lower threshold brings additional small communities into a portable database. Rare localities, street addresses and many settlements below the threshold are outside this catalog. [GeoNames downloads](https://download.geonames.org/export/dump/)
- December 11, 2026 country and administrative lookup files provide compact display names. The coordinates and alternate names for those IDs come from the October 1, 2026 **allCountries** archive. All 252 country lookup IDs and all 3,865 first-order IDs matched published rows. The two former political entities marked PCLH are excluded from country suggestions. The bundled areas.zip contains the 4,117 verbatim matched rows sorted by numeric ID. The immutable copy of the full archive records the GeoNames URL, upload timestamp and original SHA-256. [Archived source manifest](https://huggingface.co/datasets/yuiseki/geonames/resolve/f11302971633d42c2f9d806862f62b299e92852b/raw/20261001/MANIFEST.json)
- U.S. settlement types also use the **2026 U.S. Census Bureau National Places Gazetteer**. Its descriptor distinguishes incorporated cities, towns and villages and census-designated communities. The importer accepts a unique normalized name in the same state with representative points within 8 km and discards ambiguous links. A matched row retains the Census GEOID for audit. This supplies 17,966 corroborated type labels. The position and primary ID still come from GeoNames. [Census Gazetteer](https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html) · [Place descriptors](https://www.census.gov/library/reference/code-lists/legal-status-codes.html) · [Census data and public access policy](https://www2.census.gov/foia/ds_policies/ds027.pdf#page=9)
- For other populated records, source flags identify districts, historical places and administrative seats. Capital and first-order seats and places with at least 50,000 residents display as cities. Smaller populated places display as “City / town” above 1,999 residents or “Community” below that threshold, including unknown population. These size labels aid browsing. Legally defined city and town classifications differ by jurisdiction.
- Each searchable spelling comes from the place name, ASCII spelling, bundled alternate-name column, administrative lookup, country code or documented search abbreviation. This covers common exonyms without shipping the separate global alternateNamesV2 history or language/time annotations. The SQLite B-trees, prefix tables and spelling index are precomputed offline. Lookup opens the runtime database in immutable, read-only mode.

## Reproduce and verify

From the project directory, use the installed Python 3.12 environment with SQLite FTS5. The compact sources are included for offline rebuilds. The build checks their hashes, stages a new database, checks its record count and SQLite integrity, then replaces the completed index. Close the running app before replacing an installed database on Windows.

```powershell
.\.venv\Scripts\python.exe -B tools\build_places.py
.\.venv\Scripts\python.exe -B -m unittest -v tests.test_places
```

To reproduce the area slice itself, download the exact allCountries.zip specified by **area_source.mirror_url** in the manifest and supply its path. This developer operation verifies the full archive hash before reading the matching rows.

```powershell
.\.venv\Scripts\python.exe -B tools\build_places.py --extract-areas .\allCountries.zip
```

The runtime requires only catalog/places.sqlite3 and attribution. The source archives and build tools can remain in the development project. Every indexed ID and coordinate is compared with pinned input data in the regression suite.
