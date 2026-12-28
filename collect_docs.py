"""한국어 위키백과에서 인피니티 사가 영화 23편의 문서를 받는다.

실행: python collect_docs.py
"""
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://ko.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "student-graph-project/0.1"}   # 한글을 넣으면 인코딩 오류가 난다
DOCS = Path(__file__).parent / "data/docs"

# (개봉 순서대로) 위키백과 문서 제목, 그래프에서 쓸 영화 이름
SEEDS = [
    ("아이언맨 (영화)", "아이언맨"), ("인크레더블 헐크 (영화)", "인크레더블 헐크"), ("아이언맨 2", "아이언맨 2"),
    ("토르: 천둥의 신", "토르: 천둥의 신"), ("퍼스트 어벤져", "퍼스트 어벤져"), ("어벤져스 (영화)", "어벤져스"),
    ("아이언맨 3", "아이언맨 3"), ("토르: 다크 월드", "토르: 다크 월드"),
    ("캡틴 아메리카: 윈터 솔져", "캡틴 아메리카: 윈터 솔져"), ("가디언즈 오브 갤럭시 (영화)", "가디언즈 오브 갤럭시"),
    ("어벤져스: 에이지 오브 울트론", "어벤져스: 에이지 오브 울트론"), ("앤트맨 (영화)", "앤트맨"),
    ("캡틴 아메리카: 시빌 워", "캡틴 아메리카: 시빌 워"), ("닥터 스트레인지 (2016년 영화)", "닥터 스트레인지"),
    ("가디언즈 오브 갤럭시 VOL. 2", "가디언즈 오브 갤럭시 VOL. 2"), ("스파이더맨: 홈커밍", "스파이더맨: 홈커밍"),
    ("토르: 라그나로크", "토르: 라그나로크"), ("블랙 팬서 (영화)", "블랙 팬서"),
    ("어벤져스: 인피니티 워", "어벤져스: 인피니티 워"), ("앤트맨과 와스프", "앤트맨과 와스프"),
    ("캡틴 마블 (영화)", "캡틴 마블"), ("어벤져스: 엔드게임", "어벤져스: 엔드게임"),
    ("스파이더맨: 파 프롬 홈", "스파이더맨: 파 프롬 홈"),
]
# 결과를 대조할 때만 쓰는 문서. 추출에는 넣지 않는다
REFERENCE = ["마블 시네마틱 유니버스 영화의 배우 목록 (인피니티 사가)", "인피니티 스톤"]


def fetch(title):
    query = {"action": "query", "format": "json", "prop": "extracts|revisions", "titles": title, "redirects": 1,
             "explaintext": 1, "rvprop": "ids|content", "rvslots": "main"}
    req = urllib.request.Request(f"{API}?{urllib.parse.urlencode(query)}", headers=HEADERS)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                page = next(iter(json.load(r)["query"]["pages"].values()))
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 3:
                raise
            wait = int(e.headers.get("Retry-After") or 15)   # 서버가 정한 시간만큼 기다린다
            print(f"  요청이 많아 {wait}초 기다립니다")
            time.sleep(wait)
    time.sleep(1.5)
    if "missing" in page:
        raise SystemExit(f"문서가 없습니다: {title}")
    return page


def fill_cast(page):
    """배역 목록이 {{div col}} 틀 안에 있으면 일반 텍스트에서 빠진다. 그때는 위키 문법 원문에서 가져온다."""
    text = page["extract"]
    if not re.search(r"(?m)^== 배역 ==\s*(?=^==|\Z)", text):
        return text
    wiki = page["revisions"][0]["slots"]["main"]["*"]
    cast = re.search(r"(?ms)^==\s*배역\s*==\n(.*?)(?=^==[^=])", wiki)[1]
    cast = re.sub(r"<ref[^>]*>.*?</ref>|\{\{[^}]*\}\}", "", cast)
    cast = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", cast)
    cast = re.sub(r"(?m)^\*+\s*", "", cast).strip()
    return re.sub(r"(?m)^== 배역 ==\n", lambda m: m[0] + cast + "\n", text, count=1)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    DOCS.mkdir(parents=True, exist_ok=True)
    ref = DOCS.parent / "reference"
    ref.mkdir(exist_ok=True)
    saved = DOCS.parent / "manifest.json"
    old = {f["file"]: f for f in json.loads(saved.read_text(encoding="utf-8"))["films"]} if saved.exists() else {}
    manifest = []
    for order, (title, name) in enumerate(SEEDS, 1):
        file = f"{order:02d}_{name.replace(':', '').replace(' ', '_')}.md"
        if file in old and (DOCS / file).exists():   # 이미 받은 문서는 다시 요청하지 않는다
            manifest.append(old[file])
            continue
        page = fetch(title)
        (DOCS / file).write_text(f"# {name}\n\n{fill_cast(page)}", encoding="utf-8")
        manifest.append({"order": order, "film": name, "title": page["title"], "file": file,
                         "revision": page["revisions"][0]["revid"], "chars": len(page["extract"])})
        print(f"{order:2d} {name}: {len(page['extract']):,}자")
    for title in REFERENCE:
        page = fetch(title)
        text = page["revisions"][0]["slots"]["main"]["*"]   # 표가 살아 있는 위키 문법 원문
        (ref / f"{title.replace(' ', '_')}.wiki").write_text(text, encoding="utf-8")
    (DOCS.parent / "manifest.json").write_text(
        json.dumps({"source": "ko.wikipedia.org (CC BY-SA)", "films": manifest}, ensure_ascii=False, indent=1),
        encoding="utf-8")


if __name__ == "__main__":
    main()
