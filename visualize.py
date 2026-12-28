"""바꾸기 전과 후의 그래프를 같은 조건으로 그려 비교한다.

맞춘 조건: 시작 영화, 반경, 노드 상한, 추출 결과와 이름표, 노드 위치, 확대 비율.
실행: python visualize.py            (아이언맨)
     python visualize.py "블랙 팬서"
"""
import html
import math
import sys
from collections import Counter, defaultdict

import networkx as nx
from pyvis.network import Network

from build_graph import AFTER, BEFORE, ROOT, film_links, load

RADIUS = 2       # 선 2개 = 영화 → 인물이나 배우 → 다음 영화 (에이전트의 1홉)
NODE_CAP = 80
OUT = ROOT / "output"
# 타입은 색과 모양으로 함께 구분한다
STYLE = {"Film": ("#8a8a8a", "square", "영화"), "Person": ("#257de0", "dot", "배우·감독"),
         "Character": ("#00b894", "triangle", "인물"), "Item": ("#f2a600", "diamond", "인피니티 스톤")}
RINGS = ["Character", "Item", "Person", "Film"]   # 안쪽부터 놓는 순서
NEW = {"APPEARS_IN", "FEATURED_IN", "PLAYED"}
NEW_COLOR, OLD_COLOR = "#f47230", "#b5b5b5"
KO = {"DIRECTED": "연출", "ACTED_IN": "출연", "PLAYED": "배역을 맡음", "APPEARS_IN": "등장", "FEATURED_IN": "등장"}


def neighborhood(g, seed, radius=RADIUS, cap=NODE_CAP):
    """시작 노드에서 가까운 순서로, 거리가 같으면 이름 순서로 상한까지 고른다."""
    dist = nx.single_source_shortest_path_length(g.to_undirected(as_view=True), seed, cutoff=radius)
    chosen = sorted(dist, key=lambda n: (dist[n], g.nodes[n]["name"]))[:cap]
    return g.subgraph(chosen).copy(), len(dist)


def ring_layout(g, seed):
    """시작 노드를 가운데 두고 타입별로 원을 그려 놓는다. 이웃과 가까운 각도에 놓아 선이 덜 엉키게 한다."""
    pos, angle, und, radius = {seed: (0, 0)}, {}, g.to_undirected(as_view=True), 0
    for kind in RINGS:
        ring = [n for n, d in g.nodes(data=True) if n != seed and d["type"] == kind]
        if not ring:
            continue

        def near(n):
            a = [angle[m] for m in und[n] if m in angle]
            mean = math.atan2(sum(map(math.sin, a)), sum(map(math.cos, a))) % math.tau if a else 0
            return (not a, mean, g.nodes[n]["name"])

        radius = max(radius + (190 if radius else 240), len(ring) * 95 / math.tau)
        for i, n in enumerate(sorted(ring, key=near)):
            angle[n] = math.tau * (i + 0.3) / len(ring)
            pos[n] = (radius * math.cos(angle[n]), radius * math.sin(angle[n]))
    return pos


def short(name, limit=13):
    return name if len(name) <= limit else name[:limit] + "…"   # 전체 이름은 마우스를 올리면 보인다


def edge_title(g, u, v, d):
    text = f"{g.nodes[u]['name']} → {g.nodes[v]['name']}: {KO.get(d['relation'], d['relation'])}"
    if d["props"].get("character"):
        text += f" ({d['props']['character']})"
    if d["props"].get("films"):
        text += "\n" + "\n".join(d["props"]["films"])
    if d["quote"]:
        text += f"\n원문: {d['quote']}"
    return text


def leads(g, seed):
    """시작 영화의 배역 목록에 첫 번째로 적힌 인물과 배우. 그림에서 크게 그린다."""
    first = {u for u, _, d in g.in_edges(seed, data=True) if d["props"].get("rank") == 1}
    return first | {u for c in first for u, _, d in g.in_edges(c, data=True)
                    if d["relation"] == "PLAYED" and g.nodes[seed]["name"] in d["props"]["films"]}


def draw(g, seeds, pos, height="640px", stars=frozenset(), wide=False):
    """부분 그래프를 인터랙티브 HTML 문자열로 만든다. seeds와 stars는 크게 그린다.
    wide면 가로로 긴 배치에 맞춰 가로와 세로를 따로 잰다."""
    net = Network(height=height, width="100%", directed=True, cdn_resources="in_line", bgcolor="#ffffff")
    net.toggle_physics(False)   # 위치를 고정해야 전후를 같은 자리에서 비교할 수 있다
    for n, d in g.nodes(data=True):
        color, shape, ko = STYLE[d["type"]]
        main, star = n in seeds, n in stars
        net.add_node(n, label=d.get("label") or short(d["name"]), title=f"{d['name']} ({ko})", color=color, shape=shape,
                     size=30 if main else 26 if star else 15, x=pos[n][0], y=pos[n][1], borderWidth=2,
                     font={"size": 34 if main or star else 24, "color": "#191919", "strokeWidth": 4, "strokeColor": "#ffffff"})
    for u, v, d in g.edges(data=True):
        new, star = d["relation"] in NEW, u in stars
        net.add_edge(u, v, title=edge_title(g, u, v, d), color=NEW_COLOR if new else OLD_COLOR,
                     width=(2 if new else 1) + 3 * star, dashes=d["relation"] == "PLAYED")
    net.options.edges.smooth.enabled = False
    net.options.interaction.hover = True
    # 자동 맞춤 대신 pos 전체 크기로 확대 비율을 정한다. 같은 pos를 넘긴 그래프는 비율도 같다
    reach = max(max(abs(x) + 170, abs(y) + 60) for x, y in pos.values())   # 양옆은 이름이 길어 더 넓게
    rx, ry = (max(abs(x) for x, _ in pos.values()) + 170, max(abs(y) for _, y in pos.values()) + 90) if wide else (reach, reach)
    fit = ("function sameScale(){var b=document.getElementById('mynetwork');"
           f"network.moveTo({{position:{{x:0,y:0}},scale:Math.min(b.clientWidth/{2 * rx:.0f},b.clientHeight/{2 * ry:.0f})}});}}"
           "network.once('afterDrawing',sameScale);window.addEventListener('resize',sameScale);")
    return net.generate_html(notebook=False).replace(
        "</body>", f"<script>{fit}</script><style>.card,#mynetwork{{border:0!important}}</style></body>")


def legend(kinds, relations=frozenset(KO)):
    shapes = {"square": "", "dot": "border-radius:50%", "triangle": "clip-path:polygon(50% 0,100% 100%,0 100%)",
              "diamond": "clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%)"}
    keys = [f'<span class="key"><i style="background:{c};{shapes[s]}"></i>{ko}</span>' for k, (c, s, ko) in STYLE.items() if k in kinds]
    lines = [({"ACTED_IN", "DIRECTED"}, f"2px solid {OLD_COLOR}", "기존 관계 (출연, 연출)"),
             ({"APPEARS_IN", "FEATURED_IN"}, f"3px solid {NEW_COLOR}", "새 관계: 등장"),
             ({"PLAYED"}, f"3px dashed {NEW_COLOR}", "새 관계: 배역을 맡음")]
    keys += [f'<span class="key"><i class="line" style="border-top:{style}"></i>{ko}</span>' for rel, style, ko in lines if rel & relations]
    return "".join(keys)


def table(head, rows):
    body = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return "<table><tr>" + "".join(f"<th>{h}</th>" for h in head) + f"</tr>{body}</table>"


def compare_page(name, panels, counts, links, kinds):
    figs = "".join(f'<section><h2>{t}</h2><p>{html.escape(n)}</p><iframe src="{f}" title="{t} 그래프"></iframe></section>'
                   for t, n, f in panels)
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8"><title>{html.escape(name)} 연결고리 전후 비교</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{{font-family:"Malgun Gothic",sans-serif;color:#191919;background:#f9f9f9;margin:24px;line-height:1.5}}
h1{{font-size:24px;margin:0 0 4px}}h2{{font-size:18px;margin:0}}p{{color:#666;margin:2px 0 10px}}
.panels{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,520px),1fr));gap:16px}}
section{{background:#fff;border:1px solid #e7e7e7;border-radius:8px;padding:16px;min-width:0}}
iframe{{width:100%;height:680px;border:0}}
.legend{{display:flex;flex-wrap:wrap;gap:6px 18px;margin:12px 0;font-size:14px}}
.key{{display:inline-flex;align-items:center;gap:6px}}i{{width:12px;height:12px;display:inline-block}}i.line{{width:26px;height:0}}
.tables{{display:flex;flex-wrap:wrap;gap:24px;margin-top:24px}}
table{{border-collapse:collapse;background:#fff;margin-top:8px;font-size:14px;font-variant-numeric:tabular-nums}}
td,th{{border:1px solid #e7e7e7;padding:6px 12px;text-align:left}}.num td:not(:first-child){{text-align:right}}
</style><h1>《{html.escape(name)}》에서 본 연결고리, 바꾸기 전과 후</h1>
<p>반경 {RADIUS} (영화 → 인물이나 배우 → 다음 영화), 노드 상한 {NODE_CAP}개. 두 그래프에 모두 있는 노드는 같은 자리에 있습니다.
크게 그린 것은 시작 영화의 배역 목록에
첫 번째로 적힌 주연입니다. 선에 마우스를 올리면 원문 근거가 보입니다.</p>
<div class="legend">{legend(kinds)}</div><div class="panels">{figs}</div>
<div class="tables"><div class="num"><h2>개수 변화</h2>{table(["항목", "바꾸기 전", "바꾼 후", "차이"], counts)}</div>
<div><h2>바로 이어지는 영화와 연결고리</h2>{table(["영화", "바꾸기 전 (배우·감독)", "바꾼 후 (인물·스톤)"], links)}</div></div></html>"""


def describe(g, connectors, start, other):
    """연결고리를 시작 영화의 배역 순서로 정렬하고, 인물에는 배우 이름을 붙인다."""
    ids = {d["name"]: n for n, d in g.nodes(data=True) if d["type"] != "Film" and d["name"] in connectors}

    def rank(name):
        return min((d["props"].get("rank", 99) for _, film, d in g.out_edges(ids[name], data=True) if film == f"Film:{start}"), default=99)

    out = []
    for name in sorted(connectors, key=lambda n: (rank(n), n)):
        actors = [[g.nodes[u]["name"] for u, _, d in g.in_edges(ids[name], data=True) if film in d["props"].get("films", [])]
                  for film in (start, other)]
        cast = list(dict.fromkeys(a for group in actors for a in group))   # 배우가 바뀌었으면 둘 다 적는다
        out.append(f"{name} ({' → '.join(cast)})" if cast else name)
    return out


def main(name="아이언맨"):
    sys.stdout.reconfigure(encoding="utf-8")
    seed, graphs = f"Film:{name}", [load(BEFORE), load(AFTER)]
    if seed not in graphs[0]:
        sys.exit(f"그래프에 '{name}' 영화가 없습니다.")
    subs, panels = [], []
    for g, title, file in zip(graphs, ("바꾸기 전", "바꾼 후"), ("graph_before.html", "graph_after.html")):
        sub, total = neighborhood(g, seed)
        subs.append(sub)
        note = f"노드 {len(sub)}개, 엣지 {sub.number_of_edges()}개"
        panels.append((title, note + (f" (반경 안의 {total}개 가운데 상한까지)" if total > len(sub) else ""), file))

    pos = ring_layout(nx.compose(*subs), seed)   # 두 그래프를 합쳐 위치를 한 번만 정한다
    OUT.mkdir(exist_ok=True)
    for sub, (_, _, file) in zip(subs, panels):
        (OUT / file).write_text(draw(sub, {seed}, pos, stars=leads(sub, seed)), encoding="utf-8")

    linked = []
    for g, kinds in zip(graphs, ({"Person"}, {"Character", "Item"})):
        linked.append({(b if a == name else a): describe(g, v, name, b if a == name else a) for (a, b), v in film_links(g, kinds).items() if name in (a, b)})
    order = {d["name"]: d["order"] for _, d in graphs[0].nodes(data=True) if d["type"] == "Film"}
    links = [(f, ", ".join(linked[0].get(f, [])) or "없음", ", ".join(linked[1].get(f, [])) or "없음")
             for f in sorted(linked[0].keys() | linked[1].keys(), key=order.get)]

    types = [Counter(d["type"] for _, d in s.nodes(data=True)) for s in subs]
    rels = [Counter(d["relation"] for *_, d in s.edges(data=True)) for s in subs]
    counts = [("노드 전체", *map(len, subs)), ("엣지 전체", *(s.number_of_edges() for s in subs)),
              ("바로 이어지는 영화", len(linked[0]), len(linked[1]))]
    counts += [(k, types[0][k], types[1][k]) for k in STYLE if k != "Film" and types[0][k] + types[1][k]]
    counts += [(k, rels[0][k], rels[1][k]) for k in sorted(rels[0] | rels[1])]
    counts = [(*r, f"{r[2] - r[1]:+}") for r in counts]
    (OUT / "compare.html").write_text(compare_page(name, panels, counts, links, set(types[0] | types[1])), encoding="utf-8")
    for r in counts + links:
        print(" | ".join(map(str, r)))


if __name__ == "__main__":
    main(*sys.argv[1:2])
