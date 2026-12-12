#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = ["graphifyy==0.9.124", "tree-sitter-language-pack==0.13.0"]
# ///
"""Refine the graphify code graph for Marshmallow. Needs no LLM.

    uv run --no-build .agents/graphify_refine.py            # refine the current graph
    uv run --no-build .agents/graphify_refine.py --update   # re-read changed code first

graphify reads QML as JavaScript, so it finds functions but not which component
uses which. This script parses QML properly, drops links that only match by
name, and writes two graphs:

    graphify-out/graph.json                     product code (what queries read)
    graphify-out/full/graphify-out/graph.json   also tests, CI and external names

The unrefined graph is kept in graphify-out/raw/graph.json and always used as
the input, so running this again gives the same result.
"""

import argparse
import collections
import json
import posixpath
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "graphify-out"
GRAPH, RAW, FULL = OUT / "graph.json", OUT / "raw/graph.json", OUT / "full/graphify-out/graph.json"
MARK = "marshmallow_refined"
# tests/shell_components.py copies companion-shell to "shell" beside the tests.
TEST_SHELL = ("tests/qml/shell", "companion-shell")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)


def source(node):
    return (node or {}).get("source_file") or ""


def suffix(path):
    return path.rsplit(".", 1)[-1] if "." in path else ""


# ---- 1. QML ----------------------------------------------------------------------

class Qml:
    """One parsed QML file: its imports, ids and public API."""

    def __init__(self, path, tree):
        self.path, self.root, self.dir = path, tree.root_node, posixpath.dirname(path)
        self.dirs, self.aliases, self.modules, self.js = [], {}, [], {}
        self.module_aliases, self.ids, self.inline = {}, {}, {}
        self.props, self.signals, self.funcs = {}, {}, {}
        self.base = self.object = None


def text(node):
    return node.text.decode("utf-8", "replace") if node is not None else ""


def line(node):
    return f"L{node.start_point[0] + 1}"


class QmlLinks:
    def __init__(self, data):
        from tree_sitter_language_pack import get_parser

        self.nodes, self.new_nodes = data["nodes"], []
        self.links = {}
        listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-coz", "--exclude-standard"],
                                check=True, stdout=subprocess.PIPE).stdout.decode("utf-8").split("\0")
        self.files = {name for name in listed if name and (ROOT / name).is_file()}
        self.by_label, self.file_node = collections.defaultdict(dict), {}
        for node in self.nodes:
            path, label = source(node), node.get("label", "")
            if not path:
                continue
            if node.get("source_location") == "L1" and label.endswith(posixpath.basename(path)):
                self.file_node.setdefault(path, node["id"])
            self.by_label[path].setdefault(label, node["id"])
        self.qmldirs, self.module_dirs = {}, collections.defaultdict(list)
        for name in sorted(self.files, key=lambda item: (item.startswith("tests/"), item)):
            if posixpath.basename(name) == "qmldir":
                self.read_qmldir(name)
        parser = get_parser("qmljs")
        self.qml, self.unparsed = {}, []
        for name in sorted(name for name in self.files if name.endswith(".qml")):
            item = Qml(name, parser.parse((ROOT / name).read_bytes()))
            if item.root.has_error:
                self.unparsed.append(name)
            self.qml[name] = item

    def read_qmldir(self, name):
        folder, table = posixpath.dirname(name), {}
        for row in (ROOT / name).read_text(encoding="utf-8").splitlines():
            words = row.split("#")[0].split()
            if not words:
                continue
            if words[0] == "module" and len(words) > 1:
                self.module_dirs[words[1]].append(folder)
            elif words[-1].endswith(".qml"):
                kind = words[1] if words[0] in ("singleton", "internal") else words[0]
                table.setdefault(kind, posixpath.normpath(posixpath.join(folder, words[-1])))
        self.qmldirs[folder] = table

    # -- paths and types

    def path(self, folder, relative):
        result = posixpath.normpath(posixpath.join(folder, relative))
        if result == TEST_SHELL[0] or result.startswith(TEST_SHELL[0] + "/"):
            result = TEST_SHELL[1] + result[len(TEST_SHELL[0]):]
        return result

    def module(self, item, name):
        """Where a module lives. Tests ship stand-ins for Quickshell; only tests use those."""
        return [folder for folder in self.module_dirs.get(name, ())
                if is_test(item.path) or not is_test(folder + "/qmldir")][:1]

    def lookup(self, folder, kind):
        found = self.qmldirs.get(folder, {}).get(kind)
        if found in self.qml:
            return found
        name = posixpath.join(folder, kind + ".qml")
        return name if name in self.qml else None

    def resolve(self, item, name):
        """A type name -> (file, inline component or None), or None for Qt's own."""
        parts = name.split(".")
        if len(parts) == 1:
            if name in item.inline:
                return item.path, name
            folders = [item.dir, *item.dirs]
            folders += [folder for module in item.modules for folder in self.module(item, module)]
            for folder in folders:
                found = self.lookup(folder, name)
                if found:
                    return found, None
        elif len(parts) == 2:
            head, tail = parts
            if head in item.aliases:
                found = self.lookup(item.aliases[head], tail)
                return (found, None) if found else None
            if head in item.module_aliases:
                for folder in self.module(item, item.module_aliases[head]):
                    found = self.lookup(folder, tail)
                    if found:
                        return found, None
            owner = self.resolve(item, head)
            if owner and tail in self.qml[owner[0]].inline:
                return owner[0], tail
        return None

    def target(self, kind):
        path, inline = kind
        return self.qml[path].inline[inline] if inline else self.file_node.get(path)

    # -- graph

    def add_node(self, item, label, location, slug):
        node_id = re.sub(r"[^a-z0-9]+", "_", f"{item.path} qml {slug}".lower()).strip("_")
        node_id += f"_{location.lower()}"
        self.new_nodes.append({"id": node_id, "label": label, "_origin": "ast", "file_type": "code",
                               "norm_label": label.lower(), "source_file": item.path,
                               "source_location": location})
        return node_id

    def link(self, item, start, end, relation, context, location):
        if start and end and start != end:
            key = (start, end, relation)
            self.links.setdefault(key, {
                "source": start, "target": end, "relation": relation, "_origin": "ast",
                "confidence": "EXTRACTED", "confidence_score": 1.0, "context": context,
                "source_file": item.path, "source_location": location, "weight": 1.0})

    # -- first pass: what every file offers

    def declare(self, item):
        self.file_node.setdefault(item.path, None)
        if self.file_node[item.path] is None:
            self.file_node[item.path] = self.add_node(item, posixpath.basename(item.path), "L1", "file")
        me = self.file_node[item.path]
        for child in item.root.named_children:
            if child.type == "ui_import":
                self.read_import(item, child)
            elif child.type == "ui_object_definition":
                item.object = child
        stack = [item.root]
        while stack:
            node = stack.pop()
            if node.type == "ui_inline_component":
                name = text(node.child_by_field_name("name"))
                item.inline[name] = self.add_node(item, name, line(node), f"component {name}")
                self.link(item, me, item.inline[name], "contains", "qml_inline", line(node))
            stack.extend(node.named_children)
        if item.object is None:
            return
        for child in members(item.object):
            name = text(child.child_by_field_name("name"))
            if child.type == "ui_property":
                item.props[name] = self.add_node(item, f"{stem(item.path)}.{name}", line(child), f"property {name}")
                self.link(item, me, item.props[name], "contains", "qml_property", line(child))
            elif child.type == "ui_signal":
                item.signals[name] = self.add_node(item, f"{stem(item.path)}.{name}", line(child), f"signal {name}")
                self.link(item, me, item.signals[name], "contains", "qml_signal", line(child))
            elif child.type == "function_declaration":
                found = self.by_label[item.path].get(name + "()")
                if not found:
                    found = self.add_node(item, name + "()", line(child), f"function {name}")
                    self.link(item, me, found, "contains", "qml_function", line(child))
                item.funcs[name] = found

    def read_import(self, item, node):
        what, alias = node.child_by_field_name("source"), text(node.child_by_field_name("alias"))
        value = text(what)
        if what.type != "string":
            if alias:
                item.module_aliases[alias] = value
            else:
                item.modules.append(value)
            return
        path = self.path(item.dir, value.strip("\"'"))
        if path.endswith((".js", ".mjs")):
            if alias:
                item.js[alias] = path
            self.link(item, self.file_node[item.path], self.file_node.get(path), "imports_from",
                      "import", line(node))
        elif alias:
            item.aliases[alias] = path
        else:
            item.dirs.append(path)

    def find_ids(self, item):
        stack = [(item.root, None)]
        while stack:
            node, kind = stack.pop()
            if node.type in OBJECTS:
                kind = "self" if node == item.object else self.resolve(item, type_name(node))
                if node == item.object:
                    item.base = self.resolve(item, type_name(node))
                for child in members(node):
                    if child.type == "ui_binding" and text(child.child_by_field_name("name")) == "id":
                        item.ids[text(child.child_by_field_name("value")).strip().rstrip(";")] = kind
            stack.extend((child, kind) for child in node.named_children)

    def api(self, kind, name, depth=0):
        """The node for a member of a component, searching what it extends."""
        if not kind or kind[1] or depth > 8:
            return None
        item = self.qml[kind[0]]
        for table in (item.props, item.signals, item.funcs):
            if name in table:
                return table[name]
        return self.api(item.base, name, depth + 1)

    def handler(self, kind, name):
        """onFooChanged / onFoo -> the property or signal it answers."""
        if not re.match(r"on[A-Z]", name):
            return None
        name = name[2].lower() + name[3:]
        found = self.api(kind, name)
        if not found and name.endswith("Changed"):
            found = self.api(kind, name[:-len("Changed")])
        return found

    # -- second pass: what every file uses

    def member(self, item, owner, name, shadowed):
        """The node `owner.name` means, or None."""
        if owner in shadowed:
            return None
        if owner in item.js:
            table = self.by_label[item.js[owner]]
            return table.get(name + "()") or table.get(name)
        if owner in item.ids:
            kind = item.ids[owner]
            return self.api((item.path, None) if kind == "self" else kind, name)
        if owner[:1].isupper():
            return self.api(self.resolve(item, owner), name)
        return None

    def use(self, item):
        me = self.file_node[item.path]
        stack = [(child, me, None, frozenset()) for child in item.root.named_children]
        while stack:
            node, owner, kind, shadowed = stack.pop()
            skip = None
            if node.type in OBJECTS:
                kind = self.resolve(item, type_name(node))
                if kind:
                    relation = "inherits" if node == item.object else "references"
                    self.link(item, me, self.target(kind), relation, "qml_component", line(node))
                if type_name(node) == "Connections":
                    kind = self.connections_target(item, node)
            elif node.type == "ui_inline_component":
                base = node.child_by_field_name("component")
                base = self.resolve(item, type_name(base)) if base is not None else None
                if base:
                    self.link(item, item.inline[text(node.child_by_field_name("name"))],
                              self.target(base), "inherits", "qml_component", line(node))
            elif node.type == "ui_binding":
                name = text(node.child_by_field_name("name"))
                found = self.handler(kind, name) or self.api(kind, name)
                self.link(item, me, found, "references", "qml_binding", line(node))
            elif node.type == "ui_property":
                found = self.resolve(item, text(node.child_by_field_name("type")))
                if found:
                    self.link(item, me, self.target(found), "references", "qml_type", line(node))
            elif node.type == "function_declaration":
                name = text(node.child_by_field_name("name"))
                self.link(item, me, self.handler(kind, name), "references", "qml_handler", line(node))
                owner = self.by_label[item.path].get(name + "()") or item.funcs.get(name) or owner
                shadowed = shadowed | local_names(node)
            elif node.type in ("arrow_function", "function_expression"):
                shadowed = shadowed | local_names(node)
            elif node.type == "call_expression":
                called = node.child_by_field_name("function")
                found = None
                if called.type == "identifier" and text(called) not in shadowed:
                    found = self.by_label[item.path].get(text(called) + "()") or self.api(item.base, text(called))
                elif called.type == "member_expression":
                    found, skip = self.read_member(item, called, shadowed), called
                self.link(item, owner, found, "calls", "call", line(node))
            elif node.type == "member_expression":
                self.link(item, owner, self.read_member(item, node, shadowed), "references", "qml_member", line(node))
            elif node.type == "string":
                value = text(node).strip("\"'`")
                if value.endswith(".qml"):
                    path = self.path(item.dir, value)
                    self.link(item, me, self.file_node.get(path), "references", "qml_load", line(node))
            for child in node.named_children:
                if child != skip:
                    stack.append((child, owner, kind, shadowed))
            if skip is not None:
                stack.extend((child, owner, kind, shadowed) for child in skip.named_children
                             if child.type not in ("identifier", "property_identifier"))

    def read_member(self, item, node, shadowed):
        owner, name = node.child_by_field_name("object"), text(node.child_by_field_name("property"))
        if owner is None or owner.type not in ("identifier", "member_expression"):
            return None
        return self.member(item, text(owner), name, shadowed)

    def connections_target(self, item, node):
        for child in members(node):
            if child.type == "ui_binding" and text(child.child_by_field_name("name")) == "target":
                value = text(child.child_by_field_name("value")).strip().rstrip(";")
                kind = item.ids.get(value)
                return (item.path, None) if kind == "self" else kind or self.resolve(item, value)
        return None

    def run(self):
        for item in self.qml.values():
            self.declare(item)
        for item in self.qml.values():
            self.find_ids(item)
        for item in self.qml.values():
            if item.object is not None:
                self.use(item)
        return self


OBJECTS = ("ui_object_definition", "ui_object_definition_binding")


def stem(path):
    return posixpath.basename(path).rsplit(".", 1)[0]


def type_name(node):
    return text(node.child_by_field_name("type_name"))


def members(node):
    body = node.child_by_field_name("initializer")
    return body.named_children if body is not None else []


def local_names(function):
    names, stack = set(), list(function.named_children)
    while stack:
        node = stack.pop()
        if node.type in ("required_parameter", "variable_declarator", "optional_parameter"):
            target = node.child_by_field_name("pattern") or node.child_by_field_name("name")
            if target is not None:
                names.add(text(target))
        stack.extend(node.named_children)
    # An arrow function may take one bare parameter.
    single = function.child_by_field_name("parameter")
    return frozenset(names | ({text(single)} if single is not None else set()))


# ---- 2. links that only match by name ----------------------------------------------

def is_test(path):
    parts = path.split("/")
    return any(part in ("tests", "test") for part in parts[:-1]) or bool(
        re.match(r"(test_|tst_|benchmark_)|.*_tests?\.", parts[-1]))


def false_link(link, nodes, imports):
    """An inferred link that nothing but a shared name supports."""
    if link.get("confidence") != "INFERRED" or link["relation"] not in ("calls", "indirect_call"):
        return False
    start, end = source(nodes.get(link["source"])), source(nodes.get(link["target"]))
    if not start or not end or start == end or suffix(start) == "yml":
        return False
    if is_test(end) and not is_test(start):
        return True
    if suffix(start) not in ("py", "js", "qml"):
        return False
    near = imports.get(start, set())
    return end not in near and not any(end in imports.get(middle, ()) for middle in near)


# ---- 3. product code ---------------------------------------------------------------

def rust_test_lines(path, cache={}):
    """Line ranges of `#[cfg(test)] mod name { ... }` in a Rust file."""
    if path not in cache:
        ranges, start = [], None
        try:
            rows = (ROOT / path).read_text(encoding="utf-8").splitlines()
        except OSError:
            rows = []
        for number, row in enumerate(rows, 1):
            if start is None and row.startswith("mod ") and row.rstrip().endswith("{") \
                    and any("cfg(test)" in before for before in rows[max(0, number - 4):number - 1]):
                start = number
            elif start is not None and row.startswith("}"):
                ranges.append((start, number))
                start = None
        cache[path] = ranges
    return cache[path]


def is_product(node):
    path = source(node)
    if not path or path.startswith(".github/") or is_test(path):
        return False
    if path.endswith(".rs"):
        match = re.match(r"L(\d+)", node.get("source_location") or "")
        if match and any(a <= int(match[1]) <= b for a, b in rust_test_lines(path)):
            return False
    return True


# ---- 4. communities -----------------------------------------------------------------

def name_communities(graph, communities):
    """`folder: main files`, or with the busiest symbol when that is taken."""
    names, taken = {}, set()
    for cid, ids in sorted(communities.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        paths = [source(graph.nodes[i]) for i in ids]
        paths = [path for path in paths if path]
        hub = max(ids, key=lambda i: (graph.degree(i), i))
        hub_name = str(graph.nodes[hub].get("label") or hub).removesuffix("()").strip(".")
        if not paths:
            base = hub_name
        else:
            folder = collections.Counter(posixpath.dirname(path) for path in paths).most_common(1)[0][0]
            folder = "/".join(part for part in folder.split("/") if part not in ("src", "rust", "qml")) or "root"
            count = collections.Counter(stem(path) for path in paths)
            main = [name for name, size in count.most_common(2) if size * 4 >= len(paths)] or [count.most_common(1)[0][0]]
            base = f"{folder}: {', '.join(main)}"
        name = base
        if name in taken:
            name = f"{base} ({hub_name})"
        number = 2
        while name in taken:
            name, number = f"{base} ({hub_name} {number})", number + 1
        taken.add(name)
        names[cid] = name
    return names


def cluster_graph(data):
    import networkx as nx
    from graphify.cluster import cluster

    graph = nx.Graph()
    for node in data["nodes"]:
        graph.add_node(node["id"], **{key: value for key, value in node.items() if key != "id"})
    for link in data["links"]:
        graph.add_edge(link["source"], link["target"], _src=link["source"], _tgt=link["target"],
                       **{key: value for key, value in link.items() if key not in ("source", "target")})
    communities = cluster(graph)
    names = name_communities(graph, communities)
    where = {i: cid for cid, ids in communities.items() for i in ids}
    for node in data["nodes"]:
        node["community"] = where.get(node["id"])
        node["community_name"] = names.get(where.get(node["id"]))
    return graph, communities, names


def write_report(graph, communities, names, data):
    from graphify.analyze import god_nodes, suggest_questions, surprising_connections
    from graphify.cluster import score_all
    from graphify.report import generate

    cohesion, gods = score_all(graph, communities), god_nodes(graph)
    surprises = surprising_connections(graph, communities)
    questions = suggest_questions(graph, communities, names)
    report = generate(graph, communities, cohesion, names, gods, surprises,
                      {"warning": "product code only; see .agents/graphify_refine.py"},
                      {"input": 0, "output": 0}, str(ROOT), suggested_questions=questions,
                      built_at_commit=data.get("built_at_commit"))
    (OUT / "GRAPH_REPORT.md").write_text(report, encoding="utf-8")
    save(OUT / ".graphify_labels.json", {str(key): value for key, value in names.items()})
    save(OUT / ".graphify_analysis.json", {
        "communities": {str(key): value for key, value in communities.items()},
        "cohesion": {str(key): value for key, value in cohesion.items()},
        "gods": gods, "surprises": surprises, "questions": questions})
    return gods


# ---- all together --------------------------------------------------------------------

def refine(data):
    nodes = {node["id"]: node for node in data["nodes"]}
    imports = collections.defaultdict(set)
    qml = QmlLinks(data).run()
    for link in [*data["links"], *qml.links.values()]:
        if link["relation"] in ("imports", "imports_from"):
            start, end = source(nodes.get(link["source"])), source(nodes.get(link["target"]))
            if start and end and start != end:
                imports[start].add(end)

    added = {node["id"]: node for node in qml.new_nodes}
    nodes.update({key: node for key, node in added.items() if key not in nodes})
    stats = collections.Counter()
    # The graph holds one link per pair of nodes, so a link read from QML wins.
    pairs = {}
    for link in qml.links.values():
        pairs.setdefault(frozenset((link["source"], link["target"])), link)
    stats["qml_nodes"], stats["qml_links"] = len(added), len(pairs)
    stats["component_links"] = sum(link["context"] in ("qml_component", "qml_load", "qml_type") for link in pairs.values())
    for link in data["links"]:
        start = source(nodes.get(link["source"]))
        if link["relation"] in ("calls", "indirect_call") and start in qml.qml and start not in qml.unparsed:
            if start != source(nodes.get(link["target"])):
                stats["false_links_dropped"] += frozenset((link["source"], link["target"])) not in pairs
                continue
        if false_link(link, nodes, imports):
            stats["false_links_dropped"] += 1
            continue
        pairs.setdefault(frozenset((link["source"], link["target"])), link)
    data["nodes"] = list(nodes.values())
    data["links"] = list(pairs.values())
    data["graph"] = {**data.get("graph", {}), MARK: True}
    return stats, qml


def main():
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--update", action="store_true", help="re-read changed code with graphify first")
    options = options.parse_args()
    if options.update:
        if RAW.is_file():
            shutil.copyfile(RAW, GRAPH)
        subprocess.run(["graphify", "update", str(ROOT), "--no-cluster"], check=True)
    if not GRAPH.is_file() and not RAW.is_file():
        print("No graph yet. Run: graphify extract . --code-only", file=sys.stderr)
        return 1
    # A graph without the mark was just written by graphify itself.
    if GRAPH.is_file() and not load(GRAPH).get("graph", {}).get(MARK):
        RAW.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(GRAPH, RAW)
    data = load(RAW)
    if not data.get("built_at_commit"):  # `graphify update --no-cluster` leaves it out
        data["built_at_commit"] = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], check=True,
                                                 stdout=subprocess.PIPE, text=True).stdout.strip()
    print(f"before: {len(data['nodes'])} nodes, {len(data['links'])} links")
    stats, qml = refine(data)
    print(dict(stats))
    if qml.unparsed:
        print("QML with syntax errors, read in part:", ", ".join(qml.unparsed))

    cluster_graph(data)
    save(FULL, data)
    print(f"full: {len(data['nodes'])} nodes, {len(data['links'])} links")

    kept = [node for node in data["nodes"] if is_product(node)]
    ids = {node["id"] for node in kept}
    product = {**data, "nodes": kept,
               "links": [link for link in data["links"] if link["source"] in ids and link["target"] in ids]}
    graph, communities, names = cluster_graph(product)
    save(GRAPH, product)
    gods = write_report(graph, communities, names, product)
    print(f"product: {len(kept)} nodes, {len(product['links'])} links, {len(communities)} communities")
    print("most connected:", ", ".join(item["label"] for item in gods))
    subprocess.run(["graphify", "export", "html"], cwd=ROOT, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
