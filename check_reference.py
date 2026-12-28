"""추출에 쓰지 않은 '인피니티 사가 배우 목록' 문서와 인물·영화 연결을 대조한다.

이름은 배우로 맞춘다. 같은 영화에서 같은 배우가 맡은 인물이면 같은 인물로 본다.
실행: python check_reference.py
"""
import re
import sys
from collections import defaultdict

import names
from build_graph import AFTER, ROOT, load, squash

REF = next((ROOT / "data/reference").glob("마블*"))
# 대조 문서와 우리 문서의 배우 표기가 다른 경우
ACTOR = {"폴 베터니": "폴 베타니", "크리스 에번스": "크리스 에반스"}


def plain(s):
    s = re.sub(r"<ref[^>]*/>|<ref.*?</ref>|<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"\{\{(?:small|작게)\|([^{}]*)\}\}", r"\1", s)
    s = re.sub(r"\{\{ref\|[^{}]*\}\}|\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s)
    return re.sub(r"<(?:br|hr)\s*/?\s*>|<br/ >", "\n", s)


def read_tables():
    """(인물 표기, 영화, 배우들)을 돌려준다."""
    films = {squash(n["name"]).lower(): n["name"] for _, n in load(AFTER).nodes(data=True) if n["type"] == "Film"}
    out = []
    for table in re.findall(r"(?ms)^\{\|.*?^\|\}", REF.read_text(encoding="utf-8")):
        header = [films.get(squash(plain(x)).lower()) for x in re.findall(r'(?m)^! (?:style="[^"]*" \| )?"(.*?)"\s*(?:<ref.*)?$', table)]
        span = {}
        for row in re.split(r"(?m)^\|-.*$", table):
            head = re.search(r'(?ms)^! *scope="row"([^|\n]*)\|(.*?)(?=^\| |\Z)', row)
            if not head or "colspan" in head[1]:
                continue
            col = 0
            for cell in re.split(r"(?m)^\| ?", row[head.end():])[1:]:
                while span.get(col, 0) > 0:
                    span[col] -= 1
                    col += 1
                attrs, _, body = cell.partition("|") if re.match(r'(?:\s*(?:col|row)span|\s*style)', cell) else ("", "", cell)
                empty = "cEmpty" in cell
                if empty:
                    attrs, body = cell.split("{{cEmpty")[0], ""
                width = int((re.search(r'colspan="?(\d+)', attrs) or [0, 1])[1])
                height = int((re.search(r'rowspan="?(\d+)', attrs) or [0, 1])[1])
                actors = [ACTOR.get(a, a) for a in (re.sub(r"\(.*?\)", "", x).strip() for x in plain(body).split("\n")) if a]
                for c in range(col, col + width):
                    if height > 1:
                        span[c] = height - 1
                    if actors and c < len(header) and header[c]:
                        out.append((plain(head[2]).split("\n")[0].strip(), header[c], {names.people(a)[0] for a in actors}))
                col += width
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    g = load(AFTER)
    ours = defaultdict(set)        # (배우, 영화) → 인물
    for u, v, d in g.edges(data=True):
        if d["relation"] == "PLAYED":
            for film in d["props"]["films"]:
                ours[g.nodes[u]["name"], film].add(g.nodes[v]["name"])
    appears = {(g.nodes[u]["name"], g.nodes[v]["name"]) for u, v, d in g.edges(data=True) if d["relation"] == "APPEARS_IN"}

    table = read_tables()
    votes = defaultdict(lambda: defaultdict(int))   # 대조 문서 인물 → 우리 인물
    for ref_name, film, actors in table:
        for a in actors:
            for c in ours.get((a, film), ()):
                votes[ref_name][c] += 1
    match = {r: max(c, key=c.get) for r, c in votes.items()}
    known = {n["name"] for _, n in g.nodes(data=True) if n["type"] == "Character"}
    for r in {r for r, *_ in table} - set(match):
        same = names.characters(r, "")[0]
        if same in known:
            match[r] = same

    ref = {(match[r], film) for r, film, _ in table if r in match}
    scope = set(match.values())
    mine = {(c, f) for c, f in appears if c in scope}
    print(f"대조 문서의 등장 {len({(r, f) for r, f, _ in table})}건, 이름이 맞는 인물 {len(match)}명")
    print(f"둘 다 있음 {len(ref & mine)} / 우리만 있음 {len(mine - ref)} / 대조 문서에만 있음 {len(ref - mine)}")
    for title, items in (("우리만 있음", mine - ref), ("대조 문서에만 있음", ref - mine)):
        by = defaultdict(list)
        for c, f in items:
            by[c].append(f)
        print(f"\n[{title}]")
        for c in sorted(by):
            print(f"  {c}: {', '.join(sorted(by[c]))}")
    split = [(r, dict(c)) for r, c in votes.items() if len(c) > 1]
    print("\n[한 인물이 우리 그래프에서 둘 이상으로 갈린 의심]", *split, sep="\n  ")


if __name__ == "__main__":
    main()
