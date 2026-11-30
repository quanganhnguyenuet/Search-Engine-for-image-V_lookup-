"""The whole graph, one level at a time, for the overview page.

What hangs below a node:
  root (a view)  "category": the top-level categories; any other view: the values of that kind
  group:<l1>     the categories of a top-level category; group:none: products without one
  a value        the products linked to it
  a product      its values: brand, category, purposes, ingredients, models, places
Children come a page at a time, the largest first (products and relations by name or kind), and
can be filtered by name. It reads the GraphView the search draws, so it shows the released graph.
"""

from __future__ import annotations

from collections import Counter

from visualseek_api.application.graph_view import VALUE_TYPE, GraphView
from visualseek_retrieval.text import normalize

VIEWS = ("category", "brand", "purpose", "ingredient", "model", "place")
GROUP = "group:"
NO_CATEGORY = "group:none"
NO_CATEGORY_LABEL = "Chưa phân loại"
# The order of a product's relations.
KIND_ORDER = ("brand", "category", "purpose", "ingredient", "model", "place")
MAX_PAGE = 100


class UnknownNode(LookupError):
    pass


class GraphExplorer:
    def __init__(self, view: GraphView, taxonomy: dict | None, images: dict | None = None) -> None:
        self.view = view
        self.images = {} if images is None else images  # entity id -> image asset ids (live)
        review = view.review
        self.entities = [e for e in view.entities if review is None or review.canonical(e) == e]
        self.names = {e: view.entities[e]["name"] for e in self.entities}
        # value id -> number of products; values nothing links to are left out of the overview
        self.degree = {v: len(view.by_value.get(v, ())) for v in view.values}
        self.by_kind: dict[str, list[str]] = {kind: [] for kind in KIND_ORDER}
        for value_id, (kind, _) in view.values.items():
            if self.degree[value_id]:
                self.by_kind[kind].append(value_id)
        for values in self.by_kind.values():
            values.sort(key=self._largest_first)

        # top-level category -> (name, its categories in use)
        top_of: dict[str, str] = {}
        titles: dict[str, str] = {}
        for top in (taxonomy or {}).get("categories", ()):
            titles[top["id"]] = top["name"]
            for child in top.get("children", ()):
                top_of[f"category:{child['id']}"] = top["id"]
        self.groups: dict[str, list[str]] = {}
        for value_id in self.by_kind["category"]:
            top = top_of.get(value_id) or value_id.partition(":")[2].partition(".")[0]
            self.groups.setdefault(GROUP + top, []).append(value_id)
        self.group_titles = {g: titles.get(g[len(GROUP) :], g[len(GROUP) :]) for g in self.groups}
        self.group_sizes = {
            g: len({e for v in values for e in view.by_value[v]})
            for g, values in self.groups.items()
        }
        categorised = {e for v in self.by_kind["category"] for e in view.by_value[v]}
        self.uncategorised = sorted(
            (e for e in self.entities if e not in categorised),
            key=lambda e: self.names[e].casefold(),
        )
        self._folded: dict[str, str] = {}

    def _largest_first(self, value_id: str) -> tuple:
        return -self.degree[value_id], self.view.values[value_id][1].casefold(), value_id

    def _fold(self, text: str) -> str:
        folded = self._folded.get(text)
        if folded is None:
            folded = self._folded[text] = normalize(text)
        return folded

    # ---------------------------------------------------------------- nodes

    def node(self, node_id: str, view: str = "category", rel: str | None = None) -> dict:
        """One node: {id, kind, label, children, rel, detail, reviewed, thumb}."""
        node = {"id": node_id, "rel": rel, "detail": None, "reviewed": None, "thumb": None}
        if node_id == "root":
            return {**node, **self._root(view)}
        if node_id == NO_CATEGORY:
            return {**node, "kind": "group", "label": NO_CATEGORY_LABEL,
                    "children": len(self.uncategorised)}  # fmt: skip
        if node_id in self.groups:
            return {
                **node,
                "kind": "group",
                "label": self.group_titles[node_id],
                "children": len(self.groups[node_id]),
                "detail": f"{self.group_sizes[node_id]} sản phẩm",
            }
        if node_id in self.view.values:
            kind, label = self.view.values[node_id]
            return {**node, "kind": kind, "label": label, "children": self.degree[node_id]}
        if node_id in self.names:
            label = self.view.labels.get(node_id) or {}
            return {
                **node,
                "kind": "entity",
                "label": self.names[node_id],
                "children": len(self.view.out.get(node_id, {})),
                "detail": label.get("product_type") or None,
                "thumb": self._thumb(node_id),
            }
        raise UnknownNode(node_id)

    def _thumb(self, entity_id: str) -> str | None:
        """The product's first image that may be shown (admin can hide images at any time)."""
        hidden = getattr(self.view.review, "blocked_assets", ())
        return next((a for a in self.images.get(entity_id) or () if a not in hidden), None)

    def _root(self, view: str) -> dict:
        if view not in VIEWS:
            raise UnknownNode(view)
        if view == "category":
            count = len(self.groups) + bool(self.uncategorised)
        else:
            count = len(self.by_kind[view])
        return {"kind": "root", "label": "Toàn đồ thị", "children": count}

    def _child_refs(self, node_id: str, view: str) -> list[tuple[str, str | None, bool | None]]:
        """(child id, relation to it, reviewed) of every child, in order."""
        if node_id == "root":
            if view != "category":
                return [(v, None, None) for v in self.by_kind[view]]
            groups = sorted(
                self.groups,
                key=lambda g: (-self.group_sizes[g], self.group_titles[g].casefold()),
            )
            refs = [(g, None, None) for g in groups]
            return refs + ([(NO_CATEGORY, None, None)] if self.uncategorised else [])
        if node_id == NO_CATEGORY:
            return [(e, None, None) for e in self.uncategorised]
        if node_id in self.groups:
            return [(v, None, None) for v in self.groups[node_id]]
        if node_id in self.view.values:
            return [
                (e, rel, self.view.out[e][rel, node_id].get("reviewed"))
                for e in self.view.by_value.get(node_id, ())
                for rel in [self._relation(e, node_id)]
                if e in self.names
            ]
        edges = self.view.out.get(node_id, {})

        def order(edge: tuple[str, str]) -> tuple:
            kind, label = self.view.values[edge[1]]
            return KIND_ORDER.index(kind), label.casefold(), edge[1]

        return [
            (dst, rel, edges[rel, dst].get("reviewed")) for rel, dst in sorted(edges, key=order)
        ]

    def _relation(self, entity_id: str, value_id: str) -> str:
        return next(rel for rel, dst in self.view.out[entity_id] if dst == value_id)

    def _label_of(self, node_id: str) -> str:
        if node_id in self.names:
            return self.names[node_id]
        if node_id in self.view.values:
            return self.view.values[node_id][1]
        return self.group_titles.get(node_id, NO_CATEGORY_LABEL)

    def children(
        self,
        node_id: str,
        view: str = "category",
        offset: int = 0,
        limit: int = 20,
        query: str = "",
        exclude: str | None = None,
    ) -> dict:
        """A page of a node's children. ``exclude``: the node it was reached from."""
        parent = self.node(node_id, view)  # raises on an unknown node or view
        refs = [ref for ref in self._child_refs(node_id, view) if ref[0] != exclude]
        words = normalize(query).split()
        if words:
            refs = [r for r in refs if all(w in self._fold(self._label_of(r[0])) for w in words)]
        limit = max(1, min(limit, MAX_PAGE))
        page = refs[offset : offset + limit]
        children = [
            {**self.node(child, view, rel), "reviewed": reviewed} for child, rel, reviewed in page
        ]
        if node_id in self.names or node_id in self.view.values:
            # Opening a child leaves out this node, which it is linked to: its count says so.
            for child in children:
                child["children"] -= 1
        end = offset + len(page)
        return {
            "node": parent,
            "children": children,
            "total": len(refs),
            "offset": offset,
            "next": end if end < len(refs) else None,
        }

    # ---------------------------------------------------------------- overview and search

    def overview(self) -> dict:
        """How big the graph is: products, values per kind, edges per relation."""
        edges = Counter(rel for e in self.entities for rel, _ in self.view.out.get(e, {}))
        return {
            "products": len(self.entities),
            "uncategorised": len(self.uncategorised),
            "top_categories": len(self.groups),
            "values": {kind: len(self.by_kind[kind]) for kind in KIND_ORDER},
            "relations": {rel: edges[rel] for rel in VALUE_TYPE if edges[rel]},
        }

    def find(self, query: str, limit: int = 12) -> list[dict]:
        """Nodes whose name has every word of the query: names that start with it first, then
        the most connected."""
        words = normalize(query).split()
        if not words:
            return []
        phrase = " ".join(words)
        hits = []
        values = (v for v in self.view.values if self.degree[v])
        for node_id in [*self.groups, *values, *self.entities]:
            folded = self._fold(self._label_of(node_id))
            if not all(w in folded for w in words):
                continue
            size = self.group_sizes.get(node_id) or self.degree.get(node_id)
            if size is None:
                size = len(self.view.out.get(node_id, {}))
            rank = 0 if folded == phrase else 1 if folded.startswith(phrase) else 2
            hits.append((rank, -size, folded, node_id))
        hits.sort()
        return [self.node(node_id) for *_, node_id in hits[: max(1, min(limit, 50))]]
