"""두 영화가 어떻게 이어지는지 그래프에서 찾아 답하는 LangGraph 에이전트.

전과 후는 같은 코드를 쓰고 그래프만 바꿔 끼운다. LLM은 질문 해석과 답변 쓰기만 맡고, 경로는 코드가 찾는다.
1홉은 '영화 → 인물·스톤·배우·감독 → 다음 영화'다. 1홉이 있으면 1홉을, 없으면 2홉(중간 영화 한 편)을 쓴다.
실행: python agent.py "아이언맨과 블랙 팬서는 어떻게 이어져?"
"""
import os
import re
import sys
from functools import lru_cache
from typing import Literal, TypedDict

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph
from openai import OpenAI
from pydantic import BaseModel

from build_graph import AFTER, BEFORE, ROOT, load, squash

MODEL = "gpt-5.6-luna"
MAX_PATHS = 5      # 2홉 경로는 많으므로 순위가 높은 것만 답변에 쓴다
MINOR = ": 보조 배역"
NO_RANK = 20       # 감독과 스톤에는 배역 순서가 없어 중간 순위로 둔다
LINKS = {"전체": {"ACTED_IN", "DIRECTED", "APPEARS_IN", "FEATURED_IN"}, "감독": {"DIRECTED"}, "스톤": {"FEATURED_IN"}}
GRAPHS = {"before": BEFORE, "after": AFTER}
ALIASES = {   # 대표 제목 → 자주 쓰는 다른 이름. 제목의 일부만 적은 것은 find_film이 찾는다
    "아이언맨": ["아이언맨 1"], "토르: 천둥의 신": ["토르 1"], "토르: 다크 월드": ["토르 2"], "토르: 라그나로크": ["토르 3"],
    "퍼스트 어벤져": ["캡틴 아메리카: 퍼스트 어벤져", "캡틴 아메리카 1"], "캡틴 아메리카: 윈터 솔져": ["캡틴 아메리카 2", "윈터 솔저"],
    "캡틴 아메리카: 시빌 워": ["캡틴 아메리카 3"], "어벤져스": ["어벤져스 1"], "어벤져스: 에이지 오브 울트론": ["어벤져스 2"],
    "어벤져스: 인피니티 워": ["어벤져스 3"], "어벤져스: 엔드게임": ["어벤져스 4"], "앤트맨": ["앤트맨 1"], "앤트맨과 와스프": ["앤트맨 2"],
    "가디언즈 오브 갤럭시": ["가오갤", "가오갤 1", "가디언즈 오브 갤럭시 1"],
    "가디언즈 오브 갤럭시 VOL. 2": ["가오갤 2", "가디언즈 오브 갤럭시 2"],
}


class Intent(BaseModel):
    films: list[str]
    focus: Literal["전체", "감독", "스톤"]


class State(TypedDict, total=False):
    question: str
    intent: dict
    films: list[str]
    problem: str          # 조회하지 못한 이유
    paths: list[list]     # [영화, 연결고리, 영화] 또는 [영화, 연결고리, 중간 영화, 연결고리, 영화]
    total: int            # 잘라 내기 전의 경로 수
    triples: list[dict]
    answer: str


@lru_cache
def client():
    load_dotenv(ROOT / ".env")
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError(".env 파일에 OPENAI_API_KEY를 적어 주세요. 형식은 .env.example에 있습니다.")
    return OpenAI()


@lru_cache(maxsize=256)
def interpret(question):
    """질문에서 영화 제목과 관심사를 뽑는다. 결과를 기억해 전후 에이전트가 같은 해석을 쓰게 한다."""
    reply = client().chat.completions.parse(model=MODEL, response_format=Intent, messages=[
        {"role": "system", "content": """마블 영화 질문에서 조회 조건을 뽑는다. 질문에 답하지 않는다.
- films: 질문에 나온 영화 제목. 질문에 적힌 표기 그대로 옮기고, 부제를 덧붙이거나 고치지 않는다. 인물 이름은 넣지 않는다.
- focus: 감독이 같은지 등 감독을 물으면 "감독", 인피니티 스톤을 물으면 "스톤", 나머지는 "전체"."""},
        {"role": "user", "content": question}])
    return reply.choices[0].message.parsed.model_dump()


def find_film(text, titles):
    """적힌 제목에 맞는 영화 후보를 돌려준다. 정확한 이름이 먼저이고, 없으면 제목의 일부로 찾는다."""
    def norm(s):
        return squash(s).lower().replace("져", "저")   # 어벤저스와 어벤져스, 솔저와 솔져를 같게 본다

    key = norm(re.sub(r"(\d)\s*편", r"\1", text))   # "아이언맨 2편"은 "아이언맨 2"로 찾는다
    known = {t: [norm(n) for n in [t, *ALIASES.get(t, [])]] for t in titles}
    return [t for t in titles if key in known[t]] or [t for t in titles if key and any(key in n for n in known[t])]


def order(ranked):
    """순위가 같으면 이름 순으로 놓는다. 영화 두 편의 순서를 바꿔 물어도 같은 경로가 나온다."""
    rank, path = ranked
    return rank, path[2] if len(path) == 5 else "", sorted(path[1::2])


def connectors(g, film, kinds):
    """영화에 붙은 연결고리. {노드: (순위, 관계)}"""
    out = {}
    for u, _, d in g.in_edges(f"Film:{film}", data=True):
        if d["relation"] in kinds:
            rank = d["props"].get("rank", NO_RANK)
            if u not in out or rank < out[u][0]:
                out[u] = (rank, d["relation"])
    return out


def find_paths(g, a, b, focus="전체"):
    """1홉을 모두 찾고, 없으면 2홉을 찾는다. 두 영화의 배역 목록에서 앞에 적힌 인물을 지나는 경로가 먼저다."""
    kinds = LINKS[focus]
    ca, cb = connectors(g, a, kinds), connectors(g, b, kinds)
    found = [(ca[x][0] + cb[x][0], [a, x, b]) for x in ca.keys() & cb.keys()]
    if not found and focus == "전체":   # "같은 스톤이 나와?"에 중간 영화를 거친 경로로 답하면 헷갈린다
        for m in (d["name"] for _, d in g.nodes(data=True) if d["type"] == "Film" and d["name"] not in (a, b)):
            cm = connectors(g, m, kinds)
            found += [(ca[x][0] + cm[x][0] + cm[y][0] + cb[y][0], [a, x, m, y, b])
                      for x in ca.keys() & cm.keys() for y in cm.keys() & cb.keys()]
        found = sorted(found, key=order)
        return [p for _, p in found[:MAX_PATHS]], len(found)
    return [p for _, p in sorted(found, key=order)], len(found)


def path_triples(g, paths, focus="전체"):
    """경로에 쓰인 관계를 삼중항으로 모은다. 인물이면 그 영화에서 맡은 배우도 함께 담는다."""
    out = {}
    for path in paths:
        for i in range(1, len(path), 2):
            for film in (path[i - 1], path[i + 1]):
                for _, target, d in g.out_edges(path[i], data=True):
                    if target == f"Film:{film}" and d["relation"] in LINKS[focus]:
                        out[path[i], d["relation"], film] = {
                            "subject": path[i], "relation": d["relation"], "object": f"Film:{film}",
                            "character": d["props"].get("character", ""), "films": [], "quote": d["quote"]}
                played = [(d["props"]["ranks"][film], actor) for actor, _, d in g.in_edges(path[i], data=True)
                          if d["relation"] == "PLAYED" and film in d["props"]["films"]]
                for rank, actor in sorted(played):
                    # 한 영화에서 여러 배우가 같은 인물을 맡았으면(아역, 목소리) 먼저 적힌 배우가 주된 배우다
                    label = film if (rank, actor) == min(played) else film + MINOR
                    t = out.setdefault((actor, "PLAYED", path[i]), {
                        "subject": actor, "relation": "PLAYED", "object": path[i], "character": "", "films": [], "quote": ""})
                    if label not in t["films"]:
                        t["films"].append(label)
    return list(out.values())


def bare(node):
    return node.split(":", 1)[1]


def triple_text(t):
    extra = t["character"] or ", ".join(t["films"])
    return f"({bare(t['subject'])}) -[{t['relation']}{f' {{{extra}}}' if extra else ''}]-> ({bare(t['object'])})"


def cast_lines(triples):
    """배우 관계를 영화별로 다시 묶는다. LLM이 직접 맞추면 주된 배우를 빠뜨리는 일이 있었다."""
    cast = {}
    for t in triples:
        if t["relation"] == "PLAYED":
            for label in t["films"]:
                film = label.removesuffix(MINOR)
                cast.setdefault((bare(t["object"]), film), []).append((label != film, bare(t["subject"])))
    return [f"《{film}》의 {who}: " + ", ".join(name + (" (보조 배역)" if minor else "") for minor, name in sorted(actors))
            for (who, film), actors in cast.items()]


def path_text(path):
    return " → ".join(bare(p) if i % 2 else f"《{p}》" for i, p in enumerate(path))


ANSWER_PROMPT = """마블 영화 팬에게 두 영화의 연결고리를 한국어 존댓말로 설명한다.
- 아래 경로와 관계만 근거로 쓴다. 알고 있는 마블 지식을 보태지 않고, 이어지는 이유나 줄거리를 지어내지 않는다.
- 질문에 먼저 답하고, 맨 위 경로부터 설명한다. 전체 2~4문장. 연결고리가 많으면 앞의 서너 개만 말하고 모두 몇 개인지 알린다.
- 중간 영화를 거치는 경로면 첫 문장에서 두 영화가 바로 이어지지는 않고 그 영화를 거친다고 밝힌다.
- 경로의 순서는 배역 목록 순위다. 경로마다 길이는 같으니 "가장 짧은"이라고 쓰지 않는다.
- 관계의 뜻: ACTED_IN은 배우의 출연({}는 배역), DIRECTED는 연출, APPEARS_IN은 인물의 등장, FEATURED_IN은 스톤의 등장.
- 같은 인물을 영화마다 다른 배우가 맡았으면 그 사실을 말한다. "보조 배역"은 아역이나 목소리 등으로 함께 맡은 것이다. 질문이 묻지 않으면 말하지 않는다.
- 질문이 근거에 없는 내용을 물으면 그 부분은 그래프에 근거가 없다고 말한다. 제목은 《》로 적고 관계 이름(영어)은 쓰지 않는다."""


def build_agent(which):
    """which는 'before' 또는 'after'. 그래프 말고는 모든 것이 같다."""
    g = load(GRAPHS[which])
    titles = [d["name"] for _, d in g.nodes(data=True) if d["type"] == "Film"]

    def parse(state):
        return {"intent": interpret(state["question"])}

    def resolve(state):
        films, problems = [], []
        for text in state["intent"]["films"]:
            hits = find_film(text, titles)
            if not hits:
                problems.append(f"'{text}': 인피니티 사가 23편에 없는 영화라 답할 근거가 없습니다.")
            elif len(hits) > 1:
                problems.append(f"'{text}': 맞는 영화가 여러 편입니다. {', '.join(hits)} 가운데 하나로 다시 물어봐 주세요.")
            elif hits[0] not in films:
                films.append(hits[0])
        if not problems and len(films) != 2:
            problems.append("서로 다른 영화 두 편의 제목을 적어 주세요.")
        return {"films": films, "problem": " ".join(problems)}

    def lookup(state):
        focus = state["intent"]["focus"]
        paths, total = find_paths(g, *state["films"], focus)
        what = {"전체": "연결고리", "감독": "같은 감독", "스톤": "같은 인피니티 스톤"}[focus]
        pair = ", ".join(f"《{f}》" for f in state["films"])
        problem = "" if paths else f"그래프에서 근거를 찾지 못했습니다. {pair}: 2홉 안에 두 영화를 잇는 {what} 정보가 없습니다."
        if not paths and focus != "전체":
            has = {f: sorted(map(bare, connectors(g, f, LINKS[focus]))) for f in state["films"]}
            if any(has.values()):   # 한쪽이라도 기록이 없으면 "아니요"라고 단정하지 않는다
                start = f"아니요, {what}이 아닙니다." if focus == "감독" else f"아니요, {what}은 나오지 않습니다."
                problem = (start if all(has.values()) else f"{what}인지 알 수 없습니다." if focus == "감독" else f"{what}은 찾지 못했습니다.") + "".join(
                    f" 《{f}》: {', '.join(names) or '그래프에 기록 없음'}." for f, names in has.items())
        return {"paths": paths, "total": total, "triples": path_triples(g, paths, focus), "problem": problem}

    def answer(state):
        direct = len(state["paths"][0]) == 3
        kind = "두 영화가 바로 이어짐" if direct else "바로 이어지지 않음, 중간 영화 한 편을 거침"
        evidence = "\n".join([f"[경로] {kind}. 모두 {state['total']}개 가운데 순위가 높은 {len(state['paths'])}개",
                              *map(path_text, state["paths"]),
                              "[관계]", *(triple_text(t) for t in state["triples"] if t["relation"] != "PLAYED"),
                              "[영화별 배우]", *cast_lines(state["triples"])])
        reply = client().chat.completions.create(model=MODEL, messages=[
            {"role": "system", "content": ANSWER_PROMPT},
            {"role": "user", "content": f"질문: {state['question']}\n\n{evidence}"}])
        return {"answer": reply.choices[0].message.content.strip()}

    def no_evidence(state):   # LLM을 부르지 않는다. 근거 없이 지어낼 틈을 주지 않기 위해서다
        return {"answer": state["problem"], "paths": [], "triples": [], "total": 0}

    flow = StateGraph(State)
    for name, fn in (("parse", parse), ("resolve", resolve), ("lookup", lookup), ("write", answer), ("no_evidence", no_evidence)):
        flow.add_node(name, fn)
    flow.add_edge(START, "parse")
    flow.add_edge("parse", "resolve")
    flow.add_conditional_edges("resolve", lambda s: "no_evidence" if s["problem"] else "lookup", ["no_evidence", "lookup"])
    flow.add_conditional_edges("lookup", lambda s: "write" if s["paths"] else "no_evidence", ["write", "no_evidence"])
    flow.add_edge("write", END)
    flow.add_edge("no_evidence", END)
    return flow.compile()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    question = " ".join(sys.argv[1:]) or "아이언맨과 블랙 팬서는 어떻게 이어져?"
    print(f"질문: {question}")
    for which, title in (("before", "바꾸기 전"), ("after", "바꾼 후")):
        out = build_agent(which).invoke({"question": question})
        print(f"\n===== {title} =====\n{out['answer']}")
        if out["paths"]:
            print(f"\n[경로] {out['total']}개 가운데 앞의 {min(MAX_PATHS, len(out['paths']))}개")
            print(*(f"  {path_text(p)}" for p in out["paths"][:MAX_PATHS]), sep="\n")
            print("[삼중항]")
            print(*(f"  {triple_text(t)}" for t in out["triples"][:10]), sep="\n")


if __name__ == "__main__":
    main()
