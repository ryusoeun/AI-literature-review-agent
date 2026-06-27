from __future__ import annotations

import collections
import datetime as dt
import html
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
REPORT_DIR = ROOT / "reports"
PAPERS_PATH = DATA_DIR / "papers.json"
SUMMARIES_PATH = DATA_DIR / "summaries.json"
FULLTEXT_SUMMARIES_PATH = DATA_DIR / "fulltext_summaries.json"
HTML_PATH = REPORT_DIR / "literature_summary.html"
MD_PATH = REPORT_DIR / "literature_summary.md"


PERIODS = [
    (2010, 2013, "2010-2013"),
    (2014, 2017, "2014-2017"),
    (2018, 2021, "2018-2021"),
    (2022, 2026, "2022-2026"),
]

STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "this",
    "that",
    "are",
    "how",
    "what",
    "using",
    "public",
    "management",
    "journal",
    "review",
    "study",
    "studies",
    "evidence",
}

METHOD_MARKERS = [
    "survey",
    "experiment",
    "field experiment",
    "panel",
    "fixed effects",
    "difference-in-differences",
    "regression",
    "network",
    "case study",
    "interview",
    "ethnographic",
    "machine learning",
    "bayesian",
    "configurational",
    "simulation",
]


def read_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def escape(value) -> str:
    return html.escape(str(value or ""))


def clean_text(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", value).strip()


def is_research_candidate(paper: dict) -> bool:
    title = clean_text(paper.get("title", ""))
    low = title.lower()
    excluded_prefixes = (
        "about the authors",
        "book review",
        "commentary:",
        "correction",
        "corrigendum",
        "editorial",
        "editor's introduction",
        "editors' introduction",
        "erratum",
        "frontmatter",
        "index to volume",
        "in this issue",
        "notice to contributors",
        "par reviewers",
        "publications received",
        "reviewers",
    )
    if not title or low.startswith(excluded_prefixes):
        return False
    if " pp. " in f" {low} " and " by " in f" {low} ":
        return False
    return True


def terms_for(papers: list[dict], summaries: dict[str, dict], limit: int = 10) -> list[str]:
    counter = collections.Counter()
    for paper in papers:
        summary = summaries.get(paper["id"], {})
        text = " ".join(
            [
                paper.get("title", ""),
                paper.get("abstract", ""),
                " ".join(summary.get("keywords", []) or []),
                summary.get("methods_and_data", ""),
            ]
        ).lower()
        for token in re.findall(r"[a-z][a-z\-]{3,}", text):
            if token not in STOPWORDS:
                counter[token] += 1
    return [term for term, _ in counter.most_common(limit)]


def method_counts(papers: list[dict], summaries: dict[str, dict]) -> collections.Counter:
    counter = collections.Counter()
    for paper in papers:
        summary = summaries.get(paper["id"], {})
        text = " ".join(
            [
                paper.get("title", ""),
                paper.get("abstract", ""),
                summary.get("methods_and_data", ""),
                summary.get("methodological_distinctiveness", ""),
            ]
        ).lower()
        for marker in METHOD_MARKERS:
            if marker in text:
                counter[marker] += 1
    return counter


def paper_count_by_period(papers: list[dict]) -> list[tuple[str, int]]:
    out = []
    for start, end, label in PERIODS:
        out.append((label, sum(1 for paper in papers if start <= int(paper.get("year") or 0) <= end)))
    return out


def journal_narrative(journal: str, papers: list[dict], summaries: dict[str, dict]) -> str:
    top_terms = ", ".join(terms_for(papers, summaries, 8))
    methods = method_counts(papers, summaries)
    method_text = ", ".join(f"{name} {count}" for name, count in methods.most_common(5)) or "방법론 신호 부족"
    fulltext = sum(
        1
        for paper in papers
        if summaries.get(paper["id"], {}).get("summary_source", "").startswith("pdf_")
    )
    period_text = "; ".join(f"{label} {count}편" for label, count in paper_count_by_period(papers))

    if journal == "JPART":
        interpretation = (
            "공공조직의 정책재량, 행정부담, 협력거버넌스, 성과정보, 대표관료제와 형평성, "
            "AI 채용 및 디지털 행정처럼 시민-국가 접점과 행정절차의 미시적 효과를 강하게 다룹니다. "
            "특히 2024년 원문 기반 요약에서는 행정부담이 단순 비용이 아니라 시민의 감정, 신뢰, "
            "정책피드백, 서비스 접근성을 바꾸는 정치·관리 변수로 다루어지는 흐름이 뚜렷합니다."
        )
    elif journal == "Public Administration Review":
        interpretation = (
            "실천지향적 행정학 의제와 이론적 논쟁이 함께 나타납니다. 성과관리, 투명성, 책임성, "
            "공공가치, 재난과 위기관리, 사회적 형평성, 행동행정이 반복적으로 등장하며, "
            "정책 현장과 학문적 개념을 연결하는 논문과 에세이가 공존합니다."
        )
    elif journal == "Public Management Review":
        interpretation = (
            "공공서비스 성과, 협력과 네트워크, 공공조직 역량, 리더십, 혁신, 공동생산을 중심으로 "
            "관리도구와 제도적 맥락이 어떻게 성과로 이어지는지를 추적합니다. 최근으로 올수록 "
            "디지털 전환, 복잡한 거버넌스, 시민 참여와 서비스 경험이 더 두드러집니다."
        )
    elif journal in {"Organization Science", "Administrative Science Quarterly"}:
        interpretation = (
            "조직 정체성, 제도논리, 네트워크, 혁신, 경력과 불평등, 디지털 기술과 알고리즘 관리가 "
            "핵심 축입니다. 조직 내부의 미시 상호작용과 시장·제도 환경의 거시 압력이 어떻게 "
            "결합되는지를 설명하는 이론적 기여가 강합니다."
        )
    elif journal == "Management Science":
        interpretation = (
            "의사결정, 운영, 시장설계, 플랫폼, 금융, 혁신, 실험과 계량모형이 폭넓게 나타납니다. "
            "행정학 저널보다 방법론적으로 더 수리·계량 지향적이며, 실험·패널·최적화·모델링을 "
            "통해 관리 문제의 일반화 가능한 메커니즘을 찾는 경향이 큽니다."
        )
    else:
        interpretation = (
            "불평등, 계층·이동, 인종과 젠더, 가족, 이민, 노동시장, 제도와 문화가 중심입니다. "
            "행정학·관리학 논의와 만나는 지점은 국가역량, 정책피드백, 조직화된 불평등, "
            "공공서비스 접근성, 제도 변화의 사회적 결과입니다."
        )

    return (
        f"{journal}은(는) 연구논문 후보 {len(papers)}편이 수집되었고 원문 기반 요약은 {fulltext}편입니다. "
        f"시기별 분포는 {period_text}입니다. 핵심 주제어는 {top_terms}이며, 방법론 신호는 {method_text}입니다. "
        f"{interpretation}"
    )


def build_reports() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    papers_all = read_json(PAPERS_PATH, [])
    papers = [paper for paper in papers_all if is_research_candidate(paper)]
    summaries_list = read_json(SUMMARIES_PATH, [])
    fulltext_list = read_json(FULLTEXT_SUMMARIES_PATH, [])
    summaries = {summary["paper_id"]: summary for summary in summaries_list if summary.get("paper_id")}
    summaries.update({summary["paper_id"]: summary for summary in fulltext_list if summary.get("paper_id")})

    by_journal = collections.defaultdict(list)
    for paper in papers:
        by_journal[paper.get("journal_short_name") or paper.get("journal")].append(paper)

    by_year = collections.Counter(int(paper["year"]) for paper in papers if paper.get("year"))
    global_terms = ", ".join(terms_for(papers, summaries, 14))
    global_methods = method_counts(papers, summaries)
    global_method_text = ", ".join(f"{name} {count}" for name, count in global_methods.most_common(8))

    executive = [
        "수집 자료 전체를 보면 2010년대 초반의 핵심 축은 성과관리, 거버넌스, 제도, 조직역량, "
        "책임성입니다. 이후 연구는 시민과 일선관료의 판단, 행정부담, 협력 네트워크, "
        "형평성, 다양성, 디지털 기술과 AI, 위기 대응으로 확장됩니다.",
        "방법론적으로는 전통적인 회귀분석과 패널자료, 설문조사가 여전히 넓게 쓰이지만, "
        "실험, 현장실험, 네트워크 분석, 구성적 비교분석, 텍스트·머신러닝 기반 접근이 점차 "
        "더 중요한 위치를 차지합니다. 특히 JPART 2024 원문 자료에서는 행정부담, 협력거버넌스, "
        "성과정보, AI 채용, 정책재량처럼 공공행정의 제도적 설계를 시민 경험과 연결하는 "
        "연구가 두드러집니다.",
        "저널별로 보면 행정학 저널은 공공가치와 행정절차의 실천적 효과를, 조직·경영 저널은 "
        "제도·시장·조직 내부 메커니즘을, 사회학 저널은 불평등과 제도 변화의 사회적 결과를 "
        "각각 강조합니다. 최근 흐름은 세 영역이 분리되기보다, 디지털화와 불평등, 조직역량과 "
        "공공성, 시민 경험과 관리기법이 결합되는 방향으로 움직입니다.",
    ]

    journal_sections = []
    md_sections = []
    for journal, journal_papers in sorted(by_journal.items()):
        narrative = journal_narrative(journal, journal_papers, summaries)
        period_items = []
        for start, end, label in PERIODS:
            period_papers = [
                paper for paper in journal_papers if start <= int(paper.get("year") or 0) <= end
            ]
            period_terms = ", ".join(terms_for(period_papers, summaries, 7)) if period_papers else ""
            period_items.append(f"<li><strong>{label}</strong>: {len(period_papers)}편. {escape(period_terms)}</li>")
        journal_sections.append(
            f"""
            <section class="journal">
              <h2>{escape(journal)}</h2>
              <p>{escape(narrative)}</p>
              <ul>{''.join(period_items)}</ul>
            </section>
            """
        )
        md_sections.append(f"## {journal}\n\n{narrative}\n")

    generated_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    year_rows = "\n".join(
        f"<tr><td>{year}</td><td>{count}</td></tr>" for year, count in sorted(by_year.items())
    )

    html_doc = f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>수집 문헌 종합 요약</title>
  <style>
    body {{ margin: 0; font-family: Arial, "Malgun Gothic", sans-serif; color: #202124; line-height: 1.65; }}
    header {{ padding: 40px 5vw 24px; border-bottom: 1px solid #d7dde3; background: #eef6f7; }}
    main {{ padding: 28px 5vw 60px; }}
    h1 {{ margin: 0 0 10px; font-size: 34px; }}
    h2 {{ margin: 28px 0 10px; color: #166b7a; }}
    .meta {{ color: #5f6368; }}
    .panel {{ border: 1px solid #d7dde3; border-radius: 8px; padding: 18px; background: #f8fafb; margin: 16px 0; }}
    .journal {{ border-top: 1px solid #d7dde3; padding-top: 18px; margin-top: 18px; }}
    table {{ border-collapse: collapse; width: 100%; max-width: 520px; }}
    td, th {{ border-bottom: 1px solid #d7dde3; padding: 8px; text-align: left; }}
  </style>
</head>
<body>
  <header>
    <h1>수집 문헌 종합 요약</h1>
    <p class="meta">전체 수집 {len(papers_all)}건, 연구논문 후보 {len(papers)}건, 원문 기반 요약 {len(fulltext_list)}건. 생성 시각: {escape(generated_at)}</p>
  </header>
  <main>
    <section class="panel">
      <h2>핵심 요약</h2>
      {''.join(f'<p>{escape(paragraph)}</p>' for paragraph in executive)}
      <p><strong>전체 핵심 주제어:</strong> {escape(global_terms)}</p>
      <p><strong>전체 방법론 신호:</strong> {escape(global_method_text)}</p>
    </section>
    <section>
      <h2>저널별 요약</h2>
      {''.join(journal_sections)}
    </section>
    <section>
      <h2>연도별 연구논문 후보 수</h2>
      <table><thead><tr><th>연도</th><th>편수</th></tr></thead><tbody>{year_rows}</tbody></table>
    </section>
  </main>
</body>
</html>
"""
    HTML_PATH.write_text(html_doc, encoding="utf-8")

    md_doc = (
        "# 수집 문헌 종합 요약\n\n"
        + f"- 전체 수집: {len(papers_all)}건\n"
        + f"- 연구논문 후보: {len(papers)}건\n"
        + f"- 원문 기반 요약: {len(fulltext_list)}건\n\n"
        + "## 핵심 요약\n\n"
        + "\n\n".join(executive)
        + f"\n\n전체 핵심 주제어: {global_terms}\n\n"
        + f"전체 방법론 신호: {global_method_text}\n\n"
        + "\n".join(md_sections)
    )
    MD_PATH.write_text(md_doc, encoding="utf-8")
    print(f"Saved {HTML_PATH}")
    print(f"Saved {MD_PATH}")


if __name__ == "__main__":
    build_reports()

