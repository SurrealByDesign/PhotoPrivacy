"""Great-circle lookup in the existing immutable GeoNames database."""
from contextlib import closing
from math import asin, cos, isfinite, radians, sin, sqrt

from places import _connect, get_place


def nearest(latitude, longitude):
    lat, lon = float(latitude), float(longitude)
    if not (isfinite(lat) and isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180):
        return None
    if lat == lon == 0:
        return None
    # No spatial index in the shipping DB. Restrict by latitude before doing
    # trigonometry. Beyond 100 km a settlement would make a poor local hint.
    # Every point within 100 km is inside this band, even at a pole.
    with closing(_connect()) as db:
        candidates = db.execute("""
            SELECT id, latitude, longitude FROM places
            WHERE CAST(latitude AS REAL) BETWEEN ? AND ?
            AND kind IN ('City','City / town','Village','Town','Community')
            AND feature_code NOT IN ('PPLH','PPLQ','PPLW')
            """, (lat - 0.9, lat + 0.9))
        best = (101, None)
        for ident, north, east in candidates:
            y = float(north)
            a = (sin(radians(y-lat)/2)**2 +
                 cos(radians(lat))*cos(radians(y))*sin(radians(float(east)-lon)/2)**2)
            km = 12742.0 * asin(sqrt(min(1, a)))
            if km <= 100 and (km, ident) < best:
                best = km, ident
    return (get_place(best[1]), best[0]) if best[1] is not None else None
# SPDX-License-Identifier: MPL-2.0
