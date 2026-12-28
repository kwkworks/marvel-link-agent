"""추출 결과로 '바꾸기 전'과 '바꾼 후' 그래프를 만든다.

두 그래프는 같은 추출 결과와 같은 이름표를 쓴다. 그래서 차이는 스키마에서만 나온다.
실행: python build_graph.py
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx

import names
from extract import sections

ROOT = Path(__file__).parent
BEFORE = ROOT / "data/graph_before.json"
AFTER = ROOT / "data/graph_after.json"
PLOT_RANK = 50   # 배역 목록에 없고 줄거리에만 나온 인물은 뒤로 보낸다
STONE_DOC = next((ROOT / "data/reference").glob("인피니티_스톤*"))


def squash(s):
    return re.sub(r"[\W_]", "", s)


def load_facts():
    """추출 결과를 읽고, 근거 인용이 원문에 있는지 확인하고, 이름을 합친다."""
    films = json.loads((ROOT / "data/manifest.json").read_text(encoding="utf-8"))["films"]
    facts = {"acted": [], "directed": [], "appears": [], "stones": []}
    report = Counter()

    def checked(quote, name, source):
        """인용이 원문 그대로면 쓴다. 인용이 다듬어졌어도 이름이 원문에 있으면 인용 없이 남긴다."""
        if squash(quote) in source:
            return True, quote
        if squash(name) in source:
            report["인용이 원문과 달라 인용만 버림"] += 1
            return True, ""
        report["원문에 없어 버림"] += 1
        return False, ""

    for f in films:
        film = f["film"]
        raw = json.loads((ROOT / "data/raw" / f["file"].replace(".md", ".json")).read_text(encoding="utf-8"))
        source = squash(sections((ROOT / "data/docs" / f["file"]).read_text(encoding="utf-8")))
        facts["directed"] += [(p, film) for d in raw["directors"] for p in names.people(d)]
        for rank, c in enumerate(raw["cast"], 1):   # 배역 목록에 적힌 순서. 1이면 첫 번째로 적힌 주연이다
            ok, quote = checked(c["quote"], c["actor"], source)
            if not ok:
                continue
            actor = names.people(c["actor"])[0]
            facts["acted"].append((actor, film, c["character"] or "", quote, rank))
            for who in names.characters(c["character"], film) if c["character"] else []:
                facts["appears"].append((who, film, actor, quote, "배역", rank))
        for c in raw["plot_characters"]:
            ok, quote = checked(c["quote"], c["character"], source)
            if ok:
                for who in names.characters(c["character"], film):
                    if (who, film) in names.NOT_ON_SCREEN:
                        report["대화에만 나와 버림"] += 1
                        continue
                    facts["appears"].append((who, film, None, quote, "줄거리", PLOT_RANK))
        for s in raw["stones"]:
            facts["stones"].append((s["stone"], film, checked(s["quote"], "", source)[1], film))
    stone_text = squash(STONE_DOC.read_text(encoding="utf-8"))
    titles = {f["film"] for f in films}
    for s in json.loads((ROOT / "data/raw/stones.json").read_text(encoding="utf-8"))["links"]:
        film = s["film"].replace("캡틴 아메리카: 퍼스트 어벤져", "퍼스트 어벤져")
        if film not in titles:
            report["범위 밖 영화라 버림"] += 1
            continue
        quote = re.sub(r"\[\[(?:[^|\]]*\|)?|\]\]", "", s["quote"]) if squash(s["quote"]) in stone_text else ""
        facts["stones"].append((s["stone"], film, quote, "인피니티 스톤"))
    return films, facts, report


def node(g, kind, name, **attrs):
    g.add_node(f"{kind}:{name}", name=name, type=kind, **attrs)
    return f"{kind}:{name}"


def base_graph(films):
    g = nx.MultiDiGraph()
    for f in films:
        node(g, "Film", f["film"], order=f["order"])
    return g


def build_before(films, facts):
    """수업에서 쓴 방식: 배역은 ACTED_IN의 속성으로만 남는다."""
    g = base_graph(films)
    for person, film in facts["directed"]:
        g.add_edge(node(g, "Person", person), f"Film:{film}", "DIRECTED", relation="DIRECTED", props={}, quote="", source=film)
    for actor, film, role, quote, rank in facts["acted"]:
        g.add_edge(node(g, "Person", actor), f"Film:{film}", "ACTED_IN",
                   relation="ACTED_IN", props={"character": role, "rank": rank}, quote=quote, source=film)
    return g


def build_after(films, facts):
    """배역을 Character로, 인피니티 스톤을 Item으로 꺼낸다."""
    g = base_graph(films)
    played = defaultdict(dict)   # (배우, 인물) → {영화: 배역 순서}
    for who, film, actor, quote, where, rank in facts["appears"]:
        c, f = node(g, "Character", who), f"Film:{film}"
        if not g.has_edge(c, f, "APPEARS_IN"):   # 배역 목록이 줄거리보다 먼저 들어온다
            g.add_edge(c, f, "APPEARS_IN", relation="APPEARS_IN", props={"where": where, "rank": rank}, quote=quote, source=film)
        if actor:
            ranks = played[node(g, "Person", actor), c]
            ranks[film] = min(rank, ranks.get(film, rank))
    for (person, c), shared in played.items():
        order = sorted(shared, key=lambda x: g.nodes[f"Film:{x}"]["order"])
        g.add_edge(person, c, "PLAYED", relation="PLAYED", props={"films": order, "ranks": shared}, quote="", source=order[0])
    for stone, film, quote, source in facts["stones"]:
        s, f = node(g, "Item", stone), f"Film:{film}"
        if not g.has_edge(s, f, "FEATURED_IN"):
            g.add_edge(s, f, "FEATURED_IN", relation="FEATURED_IN", props={}, quote=quote, source=source)
    return g


def film_links(g, kinds):
    """두 영화를 바로 잇는 노드를 모은다. {(영화, 영화): {노드 이름}}"""
    links = defaultdict(set)
    for n, d in g.nodes(data=True):
        if d["type"] in kinds:
            films = sorted({v for v in g.successors(n) if g.nodes[v]["type"] == "Film"}, key=lambda v: g.nodes[v]["order"])
            for i, a in enumerate(films):
                for b in films[i + 1:]:
                    links[a[5:], b[5:]].add(d["name"])
    return links


def save(g, path):
    path.write_text(json.dumps(nx.node_link_data(g, edges="edges"), ensure_ascii=False), encoding="utf-8")


def load(path):
    return nx.node_link_graph(json.loads(Path(path).read_text(encoding="utf-8")), edges="edges")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    films, facts, report = load_facts()
    before, after = build_before(films, facts), build_after(films, facts)
    save(before, BEFORE)
    save(after, AFTER)
    for reason, n in report.items():
        print(f"{reason}: {n}")

    rows = [("노드 전체", len(before), len(after)), ("엣지 전체", before.number_of_edges(), after.number_of_edges())]
    for label, pick in (("노드", lambda g: Counter(d["type"] for _, d in g.nodes(data=True))),
                        ("관계", lambda g: Counter(d["relation"] for *_, d in g.edges(data=True)))):
        b, a = pick(before), pick(after)
        rows += [(f"{label} {k}", b[k], a[k]) for k in sorted(b | a)]
    lb, la = film_links(before, {"Person"}), film_links(after, {"Character", "Item"})
    rows.append(("바로 이어지는 영화 쌍 (전체 253쌍)", len(lb), len(la)))
    (ROOT / "output").mkdir(exist_ok=True)
    with open(ROOT / "output/schema_diff.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["항목", "바꾸기 전", "바꾼 후", "차이"])
        w.writerows((*r, r[2] - r[1]) for r in rows)
    print("\n항목 | 전 | 후")
    for r in rows:
        print(" | ".join(map(str, r)))


if __name__ == "__main__":
    main()
