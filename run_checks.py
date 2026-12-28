"""확인 문항을 전후 에이전트에 똑같이 넣고 답과 경로를 저장한다. 판정은 사람이 data/judgments.csv에 적는다.

판정은 저장된 답에 대한 것이므로, 결과가 있으면 다시 실행하지 않는다. 새로 받으려면: python run_checks.py --again
실행: python run_checks.py
"""
import csv
import sys
from concurrent.futures import ThreadPoolExecutor

from agent import GRAPHS, ROOT, build_agent, interpret, path_text

RESULTS = ROOT / "output/check_results.csv"


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if RESULTS.exists() and "--again" not in sys.argv:
        sys.exit("이미 저장된 결과가 있습니다. 새로 받으려면 --again을 붙이고 판정도 다시 적으세요.")
    checks = read(ROOT / "data/checks.csv")
    agents = {which: build_agent(which) for which in GRAPHS}
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(interpret, [c["질문"] for c in checks]))   # 해석을 먼저 저장해 전후가 같은 해석을 쓴다
        jobs = [(c, which) for c in checks for which in agents]
        outs = list(pool.map(lambda j: agents[j[1]].invoke({"question": j[0]["질문"]}), jobs))
    with open(RESULTS, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["번호", "그래프", "질문", "답", "맨 위 경로", "경로 수"])
        for (c, which), out in zip(jobs, outs):
            top = path_text(out["paths"][0]) if out["paths"] else "없음"
            w.writerow([c["번호"], which, c["질문"], out["answer"], top, out["total"]])
            print(f"\n[{c['번호']} {which}] {c['질문']}\n  경로 {out['total']}개: {top}\n  {out['answer']}")


if __name__ == "__main__":
    main()
