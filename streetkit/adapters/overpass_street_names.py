"""Street names from the public Overpass servers: the id and name of each public road, and nothing else about it."""

from __future__ import annotations

import json
import urllib.parse

from ..core.area import Area
from ..core.streets import ROADS
from ..ports.http import HttpClient

OVERPASS = ("https://overpass.private.coffee/api/interpreter", "https://overpass-api.de/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter")


class OverpassStreetNames:
    def __init__(self, http: HttpClient, hosts: tuple = OVERPASS, roads: tuple = ROADS):
        self._http, self._hosts, self._roads = http, hosts, roads

    def rows(self, area: Area) -> tuple[list, str]:
        """((way id, name) for each named road in the area, the host that answered)."""
        w, s, e, n = area.bounds()
        lon0, lat0 = area.projection.to_lonlat(w, s)
        lon1, lat1 = area.projection.to_lonlat(e, n)
        roads = "|".join(self._roads)
        query = (f'[out:json][timeout:60];way["highway"~"^({roads})(_link)?$"]["name"]'
                 f"({lat0:.5f},{lon0:.5f},{lat1:.5f},{lon1:.5f});out tags;")
        body = urllib.parse.urlencode({"data": query}).encode()
        for host in self._hosts:  # the public servers are often busy
            try:
                ways = json.loads(self._http.get(host, timeout=90, data=body))["elements"]
                return [(w["id"], w["tags"]["name"]) for w in ways], host
            except (OSError, ValueError) as failure:  # a busy server can answer with an HTML error page, not JSON
                print(f"{host}: {failure}")
        raise RuntimeError("no Overpass server answered")
