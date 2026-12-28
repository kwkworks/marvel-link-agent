"""영화 문서의 도입부, 줄거리, 배역에서 LLM으로 관계를 뽑는다.

문서마다 결과를 data/raw/에 저장하고, 이미 있으면 다시 부르지 않는다.
실행: python extract.py
"""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel

ROOT = Path(__file__).parent
RAW = ROOT / "data/raw"
MODEL = "gpt-5.6-luna"
KEEP = re.compile(r"줄거리|배역|출연|캐스팅|대립 팀")   # 성우진, 제작, 흥행 부분은 보내지 않는다
Stone = Literal["스페이스 스톤", "리얼리티 스톤", "파워 스톤", "마인드 스톤", "타임 스톤", "소울 스톤"]


class Cast(BaseModel):
    actor: str
    character: str | None
    quote: str


class Mention(BaseModel):
    character: str
    quote: str


class StoneUse(BaseModel):
    stone: Stone
    quote: str


class FilmFacts(BaseModel):
    directors: list[str]
    cast: list[Cast]
    plot_characters: list[Mention]
    stones: list[StoneUse]


class StoneFilm(BaseModel):
    stone: Stone
    film: str
    quote: str


class StoneFacts(BaseModel):
    links: list[StoneFilm]


FILM_PROMPT = """마블 영화 한 편의 한국어 위키백과 문서에서 사실만 뽑는다. 문서에 없는 내용은 아는 것이라도 적지 않는다.
- directors: 이 영화의 감독으로 적힌 사람. 없으면 빈 목록.
- cast: 배역 목록의 배우와 배역. 배역은 문서 표기 그대로 적되 '역', 설명, (카메오), (목소리)는 뺀다.
  배역 이름이 없거나 '본인 역', 카메오라고만 적힌 배우도 빼지 말고 넣되 character를 null로 둔다.
  '헐크 목소리'처럼 목소리만 맡은 배우도 넣는다.
  한국어 더빙 성우는 뺀다. '로버트 다우니 주니어(홍시호) - 토니 스타크'에서 배우는 로버트 다우니 주니어다.
  '홍시호 - 아이언맨(로버트 다우니 주니어)'처럼 성우가 앞에 온 줄은 통째로 뺀다.
- plot_characters: 줄거리에서 직접 행동하거나 화면에 나오는 이름 있는 인물. 말로만 언급된 인물, 단체, 물건은 뺀다.
- stones: 이 영화에 나오는 인피니티 스톤. 테서랙트=스페이스, 에테르=리얼리티, 오브=파워, 로키의 창이나 홀=마인드, 아가모토의 눈=타임.
  어느 스톤인지 문서로 알 수 있을 때만 적는다.
- quote: 근거가 되는 부분을 문서에서 한 글자도 바꾸지 말고 60자 안으로 옮긴다."""

STONE_PROMPT = """인피니티 스톤 문서에서, 각 스톤이 어느 마블 영화에 나오는지 뽑는다.
문서에 영화 이름과 스톤이 함께 적힌 경우만 적는다. film은 아래 목록의 이름으로 적는다.
quote는 문서에서 한 글자도 바꾸지 말고 60자 안으로 옮긴다.
영화 목록: """


def sections(text):
    """도입부와 필요한 큰 제목 아래의 글만 남긴다."""
    head, *rest = re.split(r"(?m)^(?=== [^=])", text)
    picked = "\n".join([head] + [s for s in rest if KEEP.search(s.split("\n")[0])])
    return re.split(r"(?m)^=== 한국어판", picked)[0]   # 캡틴 마블 문서는 배역 아래에 성우 목록이 붙어 있다


def ask(client, prompt, text, schema):
    r = client.chat.completions.parse(model=MODEL, response_format=schema,
                                      messages=[{"role": "system", "content": prompt}, {"role": "user", "content": text}])
    return r.choices[0].message.parsed.model_dump(), r.usage


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv(ROOT / ".env")
    client = OpenAI(timeout=120, max_retries=3)
    RAW.mkdir(parents=True, exist_ok=True)
    films = json.loads((ROOT / "data/manifest.json").read_text(encoding="utf-8"))["films"]
    jobs = [(f["file"].replace(".md", ".json"), FILM_PROMPT,
             sections((ROOT / "data/docs" / f["file"]).read_text(encoding="utf-8")), FilmFacts) for f in films]
    stone_doc = next((ROOT / "data/reference").glob("인피니티_스톤*")).read_text(encoding="utf-8")
    jobs.append(("stones.json", STONE_PROMPT + ", ".join(f["film"] for f in films), stone_doc, StoneFacts))

    def run(job):
        name, prompt, text, schema = job
        if (RAW / name).exists():
            return name, None
        facts, usage = ask(client, prompt, text, schema)
        (RAW / name).write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
        return name, usage

    total_in = total_out = 0
    with ThreadPoolExecutor(8) as pool:
        for name, usage in pool.map(run, jobs):
            if usage:
                total_in += usage.prompt_tokens
                total_out += usage.completion_tokens
            print(name, "건너뜀" if usage is None else f"입력 {usage.prompt_tokens} 출력 {usage.completion_tokens}")
    print(f"토큰 합계: 입력 {total_in:,} 출력 {total_out:,}")


if __name__ == "__main__":
    main()
