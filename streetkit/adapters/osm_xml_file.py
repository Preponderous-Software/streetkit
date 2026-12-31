"""OpenStreetMap XML files: reading them (any number of overlapping blocks), reducing them to a committable sample,
and reading a boundary relation.

A sample is OpenStreetMap XML reduced to what the tile build reads.

An OSM download carries each object's editor name, user id, changeset and timestamps, along with names, addresses,
phone numbers and websites. None of that is needed to draw a block, so none of it is kept: only geometry, element ids
(which pick colours) and the tags in KEEP_TAGS. Street names live apart, in street-names.csv.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from ..core.osm_model import KEPT_TAGS as KEEP_TAGS, OsmData, assemble, join_ways
from ..ports.map_source import LonLatBox
from ..ports.projection import Projection

ROOT_ATTRIBUTES = {"version": "0.6", "generator": "streetkit sanitize", "copyright": "OpenStreetMap and contributors",
                   "attribution": "https://www.openstreetmap.org/copyright",
                   "license": "https://opendatacommons.org/licenses/odbl/1-0/"}


def _tags(el, keep_node=None, keep_way=None) -> dict:
    tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
    keep = {"node": keep_node, "way": keep_way}.get(el.tag)
    extra = keep(tags) if keep else {}
    return {**{k: v for k, v in tags.items() if k in KEEP_TAGS}, **extra}


def sanitize(paths: list[Path], out: Path, keep_node=None, keep_way=None) -> dict:
    """Merges overlapping downloads into one file at `out`, and returns how many of each element it kept.
    `keep_node(tags)` and `keep_way(tags)` name the further tags an area's style reads of a node or a way; a node
    `keep_node` keeps any of is kept."""
    nodes, ways, relations = {}, {}, {}
    for path in paths:
        for el in ET.parse(path).getroot():
            tags = _tags(el, keep_node, keep_way)
            if el.tag == "node":
                nodes[el.get("id")] = (el.get("lat"), el.get("lon"), tags)
            elif el.tag == "way":
                ways[el.get("id")] = ([n.get("ref") for n in el.findall("nd")], tags)
            elif el.tag == "relation" and tags.get("type") == "multipolygon" and set(tags) != {"type"}:
                members = [(m.get("type"), m.get("ref"), m.get("role")) for m in el.findall("member")]
                relations[el.get("id")] = (members, tags)

    member_ways = {ref for members, _ in relations.values() for typ, ref, _role in members if typ == "way"}
    kept_ways = {i: w for i, w in ways.items() if w[1] or i in member_ways}
    used = {ref for refs, _ in kept_ways.values() for ref in refs}
    kept_nodes = {i: n for i, n in nodes.items() if i in used or n[2].get("natural") == "tree" or (keep_node and keep_node(n[2]))}

    root = ET.Element("osm", ROOT_ATTRIBUTES)
    for nid in sorted(kept_nodes, key=int):
        lat, lon, tags = kept_nodes[nid]
        el = ET.SubElement(root, "node", {"id": nid, "lat": lat, "lon": lon})
        kept = tags if tags.get("natural") == "tree" else keep_node(tags) if keep_node else {}
        for k in sorted(kept):
            ET.SubElement(el, "tag", {"k": k, "v": kept[k]})
    for wid in sorted(kept_ways, key=int):
        refs, tags = kept_ways[wid]
        el = ET.SubElement(root, "way", {"id": wid})
        for ref in refs:
            ET.SubElement(el, "nd", {"ref": ref})
        for k in sorted(tags):
            ET.SubElement(el, "tag", {"k": k, "v": tags[k]})
    for rid in sorted(relations, key=int):
        members, tags = relations[rid]
        el = ET.SubElement(root, "relation", {"id": rid})
        for typ, ref, role in members:
            if typ == "way":
                ET.SubElement(el, "member", {"type": typ, "ref": ref, "role": role})
        for k in sorted(tags):
            ET.SubElement(el, "tag", {"k": k, "v": tags[k]})
    ET.indent(root, space="")
    out.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(out, encoding="utf-8", xml_declaration=True)
    return {"nodes": len(kept_nodes), "ways": len(kept_ways), "relations": len(relations)}


def parse(paths: list[Path], projection: Projection) -> OsmData:
    nodes, node_tags, ways, relations = {}, {}, {}, {}
    for path in paths:
        for el in ET.parse(path).getroot():
            tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
            if el.tag == "node":
                nodes[el.get("id")] = (float(el.get("lon")), float(el.get("lat")))
                if tags:
                    node_tags[el.get("id")] = tags
            elif el.tag == "way":
                ways[el.get("id")] = ([n.get("ref") for n in el.findall("nd")], tags)
            elif el.tag == "relation":
                relations[el.get("id")] = ([(m.get("type"), m.get("ref"), m.get("role")) for m in el.findall("member")], tags)
    return assemble(nodes, node_tags, ways, relations, projection)


def boundary_rings(path: Path, projection: Projection) -> list:
    """The outer rings of a boundary relation, from the XML of `relation/<id>/full`, in the grid's projected metres."""
    root = ET.parse(path).getroot()
    nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat"))) for n in root.findall("node")}
    ways = {w.get("id"): [nd.get("ref") for nd in w.findall("nd")] for w in root.findall("way")}
    outers = [ways[m.get("ref")] for m in root.find("relation").findall("member")
              if m.get("type") == "way" and m.get("role") == "outer" and m.get("ref") in ways]
    rings = []
    for refs in join_ways(outers):
        lon, lat = np.array([nodes[r] for r in refs]).T
        rings.append(np.column_stack(projection.to_projected(lon, lat))[:-1])
    return rings


class OsmXmlFiles:
    """A MapSource over downloaded or committed OSM XML. The files are the whole map, whatever box is asked for."""

    def __init__(self, paths: list[Path], projection: Projection):
        self._paths, self._projection = list(paths), projection

    def load(self, box: LonLatBox) -> OsmData:
        return parse(self._paths, self._projection)
