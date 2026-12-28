"""마블 영화 연결고리 데모. 실행: streamlit run app.py"""
import networkx as nx
import streamlit as st

from agent import GRAPHS, MINOR, bare, build_agent, path_text
from build_graph import load
from visualize import draw, legend

TITLES = {"before": "바꾸기 전", "after": "바꾼 후"}
SHOWN = 10   # 화면에 보이는 경로 수. 인피니티 스톤은 순위가 낮아도 모두 보인다
KO = {"ACTED_IN": "출연", "DIRECTED": "연출", "APPEARS_IN": "등장", "PLAYED": "배역을 맡음", "FEATURED_IN": "등장"}

agent = st.cache_resource(build_agent)
graph = st.cache_resource(lambda which: load(GRAPHS[which]))


def shown(paths):
    return paths[:SHOWN] + [p for p in paths[SHOWN:] if any(n.startswith("Item:") for n in p[1::2])]


def path_graph(which, out):
    """경로를 왼쪽 영화에서 오른쪽 영화로 늘어놓는다. 배우 이름은 인물 이름 아래에 적는다."""
    g, paths = graph(which), shown(out["paths"])
    actors = {}
    for t in out["triples"]:
        if t["relation"] == "PLAYED" and any(not f.endswith(MINOR) for f in t["films"]):
            actors.setdefault(t["object"], []).append(bare(t["subject"]))
    sub, columns = nx.MultiDiGraph(), {}
    for path in paths:
        nodes = [n if i % 2 else f"Film:{n}" for i, n in enumerate(path)]
        for i, n in enumerate(nodes):
            columns.setdefault(i, {})[n] = None   # 처음 나온 순서를 지킨다
            name = bare(n)
            sub.add_node(n, **g.nodes[n], label=f"{name}\n({' → '.join(actors[n])})" if n in actors else name.replace(": ", ":\n"))
        for i in range(1, len(nodes), 2):
            for film in (nodes[i - 1], nodes[i + 1]):
                for key, d in g[nodes[i]][film].items():
                    sub.add_edge(nodes[i], film, key, **d)
    last = max(columns)
    gap = 420 if last == 2 else 260
    pos = {n: ((i - last / 2) * gap, (row - (len(col) - 1) / 2) * 175) for i, col in columns.items() for row, n in enumerate(col)}
    tall = max(map(len, columns.values()))
    height = max(260, min(1300, 100 * tall))
    return draw(sub, {f"Film:{f}" for f in out["films"]}, pos, height=f"{height}px", wide=True), height + 20, sub


def show(which, out):
    st.subheader(TITLES[which])
    if not out["paths"]:
        st.warning(out["answer"])
        return
    st.write(out["answer"])
    st.markdown(f"**연결 경로** (모두 {out['total']}개 가운데 {len(shown(out['paths']))}개)")
    st.markdown("\n".join(f"{i}. {path_text(p)}" for i, p in enumerate(shown(out["paths"]), 1)))
    page, height, sub = path_graph(which, out)
    st.iframe(page, height=height, alt="연결 경로 그래프")
    st.html(f'<style>.key{{display:inline-flex;align-items:center;gap:6px;margin-right:16px;font-size:14px}}.key i{{width:12px;height:12px}}'
            f'.key i.line{{width:26px;height:0}}</style>{legend({d["type"] for _, d in sub.nodes(data=True)}, {d["relation"] for *_, d in sub.edges(data=True)})}')
    st.markdown(f"**조회한 삼중항** ({len(out['triples'])}개)")
    st.dataframe([{"주어": bare(t["subject"]), "관계": f"{t['relation']} ({KO[t['relation']]})", "대상": bare(t["object"]),
                   "배역 또는 맡은 영화": t["character"] or ", ".join(t["films"]), "원문 근거": t["quote"]} for t in out["triples"]],
                 hide_index=True)


st.set_page_config(page_title="마블 영화 연결고리", layout="wide")
st.title("마블 영화 연결고리")
st.write("인피니티 사가 23편에서 두 영화가 어떤 인물과 인피니티 스톤으로 이어지는지 찾습니다.")

nodes = graph("after").nodes(data=True)
films = [d["name"] for _, d in sorted(nodes, key=lambda n: n[1].get("order", 0)) if d["type"] == "Film"]
way = st.radio("묻는 방법", ["영화 고르기", "직접 묻기"], horizontal=True)
with st.form("ask"):
    if way == "영화 고르기":
        left, right = st.columns(2)
        a = left.selectbox("첫 번째 영화", films, index=films.index("아이언맨 3"))
        b = right.selectbox("두 번째 영화", films, index=films.index("블랙 팬서"))
        question = f"《{a}》와 《{b}》는 어떻게 이어져?"
    else:
        question = st.text_input("질문", placeholder="예: 토르: 라그나로크와 캡틴 마블을 이어 주는 스톤이 있어?", max_chars=200).strip()
    compare = st.checkbox("바꾸기 전 그래프의 답과 비교하기", value=True)
    asked = st.form_submit_button("연결고리 찾기", type="primary")

if asked and not question:
    st.info("영화 두 편을 넣어 질문을 적어 주세요.")
elif asked:
    try:
        with st.spinner("그래프에서 찾고 있습니다"):
            st.session_state.result = question, {w: agent(w).invoke({"question": question})
                                                 for w in (["before", "after"] if compare else ["after"])}
    except RuntimeError as e:      # .env에 키가 없을 때
        st.session_state.pop("result", None)
        st.error(str(e))
    except Exception as e:         # 키 오류, 연결 끊김 등. 자세한 내용에 키 일부가 들어갈 수 있어 종류만 보인다
        st.session_state.pop("result", None)
        st.error(f"OpenAI에서 답을 받지 못했습니다 ({type(e).__name__}). 인터넷 연결과 API 키를 확인한 뒤 다시 시도해 주세요.")

if "result" in st.session_state:
    question, outs = st.session_state.result
    st.divider()
    st.markdown(f"**질문:** {question}")
    for column, (which, out) in zip(st.columns(len(outs), gap="large"), outs.items()):
        with column:
            show(which, out)
