"""Register and screen a batch of public Waterloo EUC_2D instances."""

import argparse
import html
import re
import sys
from pathlib import Path
from urllib.request import urlopen

from screen import BINARY_SHA, SEEDS, dump, load, results, sha, signals, write_spec

WATERLOO = "https://www.math.uwaterloo.ca/tsp/"
COLLECTIONS = {"world": "Waterloo National", "vlsi": "Bonn VLSI"}


def fetch(url, path):
    if not path.exists():
        with urlopen(url, timeout=30) as stream:
            path.write_bytes(stream.read())
    return path.read_bytes()


def proven_optima(page):
    optima = {}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, re.I | re.S):
        cells = [html.unescape(re.sub(r"<[^>]*>", "", cell)).strip() for cell in
                 re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.I | re.S)]
        if len(cells) >= 4 and cells[1] == "Optimal":
            bound, cost = (int(re.sub(r"[,.]", "", cell)) for cell in cells[2:4])
            assert bound == cost, cells
            optima[cells[0]] = cost
    return optima


def register(root, selections, inventory, tsp):
    bks = load(root / "bks.json")
    selected = []
    for selection in selections:
        collection, name = selection.split("/", 1)
        assert re.fullmatch(r"[a-z]+[0-9]+", name), name
        assert name not in selected and (name not in bks or name in inventory), name
        base = WATERLOO + collection + "/"
        summary = base + "summary.html"
        page = fetch(summary, root / "source" / f"{collection}-summary.html")
        bks_value = proven_optima(page.decode("latin-1"))[name]
        url = base + name + ".tsp"
        path = root / "instances" / f"{name}.tsp"
        payload = fetch(url, path)
        n = tsp.size(path)
        assert 1000 <= n <= 20000
        info = {"name": name, "dataset": COLLECTIONS[collection], "n": n, "bks": bks_value,
                "url": url, "sha256": sha(payload), "reference": summary, "reference_sha256": sha(page)}
        assert name not in inventory or inventory[name] == info, name
        inventory[name] = info
        bks[name] = bks_value
        selected.append(name)
    dump(root / "supplement-inventory.json", list(inventory.values()))
    dump(root / "bks.json", dict(sorted(bks.items())))
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("repo", type=Path)
    parser.add_argument("phase", choices=("screening", "validation"))
    parser.add_argument("batch")
    parser.add_argument("instances", nargs="*", help="Collection and name, e.g. world/eg7146")
    args = parser.parse_args()
    root, repo = args.root.resolve(), args.repo.resolve()
    assert re.fullmatch(r"\d{2}", args.batch)
    solver, = (root.parent / "t10-stock/baseline/bin").glob("lkh2-stock_*/solver")
    assert sha(solver.read_bytes()) == BINARY_SHA
    sys.path.insert(0, str(repo / "framework"))
    from problems import tsp

    stage = f"supplement-{args.phase}-{args.batch}"
    path = root / "supplement-inventory.json"
    inventory = {row["name"]: row for row in load(path)} if path.exists() else {}
    if args.phase == "screening":
        assert args.instances
        selected = register(root, args.instances, inventory, tsp)
        seeds = SEEDS[:1]
    else:
        screening = root / f"supplement-screening-{args.batch}"
        rows = results(screening / "results.jsonl")
        expected = load(screening / "spec.json")["suites"].keys()
        assert len(rows) == len(expected) and {row["name"] for row in rows} == expected
        selected = [row["name"] for row in rows if any(signals(row))]
        seeds = SEEDS[1:]
    write_spec(root, stage, solver, inventory, selected, seeds, tsp)


if __name__ == "__main__":
    main()
