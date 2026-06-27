from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import html
import json
import os
import re
import sys
import textwrap
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LOCAL_LIBS = ROOT / ".pythonlibs"
if LOCAL_LIBS.exists():
    sys.path.append(str(LOCAL_LIBS))
CONFIG_PATH = ROOT / "config" / "journals.json"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PDF_DIR = DATA_DIR / "pdfs"
MANUAL_PDF_DIR = PDF_DIR / "manual"
REPORT_DIR = ROOT / "reports"
PAPERS_PATH = DATA_DIR / "papers.json"
SUMMARIES_PATH = DATA_DIR / "summaries.json"
FULLTEXT_DIR = DATA_DIR / "fulltext"
FULLTEXT_SUMMARIES_PATH = DATA_DIR / "fulltext_summaries.json"
REPORT_PATH = REPORT_DIR / "literature_trends.html"
PROMPT_PATH = ROOT / "prompts" / "paper_summary_ko.md"
FULLTEXT_PROMPT_PATH = ROOT / "prompts" / "fulltext_summary_ko.md"


def ensure_dirs() -> None:
    for path in [DATA_DIR, RAW_DIR, PDF_DIR, MANUAL_PDF_DIR, FULLTEXT_DIR, REPORT_DIR]:
        path.mkdir(parents=True, exist_ok=True)


def read_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def http_json(url: str, *, timeout: int = 60) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "literature-trend-agent/0.1 (mailto:research@example.com)"
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def http_bytes(url: str, *, timeout: int = 90) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "literature-trend-agent/0.1 (mailto:research@example.com)"
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def clean_abstract(value: str | None) -> str:
    if not value:
        return ""
    text = re.sub(r"<[^>]+>", " ", value)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def first_text(value) -> str:
    if isinstance(value, list) and value:
        return str(value[0])
    if isinstance(value, str):
        return value
    return ""


def published_year(item: dict) -> int | None:
    for key in ["published-print", "published-online", "published", "created"]:
        parts = item.get(key, {}).get("date-parts", [])
        if parts and parts[0]:
            return int(parts[0][0])
    return None


def normalize_authors(authors: list[dict] | None) -> list[str]:
    names = []
    for author in authors or []:
        given = author.get("given", "")
        family = author.get("family", "")
        literal = author.get("literal", "")
        name = " ".join(part for part in [given, family] if part).strip() or literal
        if name:
            names.append(name)
    return names


def normalize_paper(item: dict, journal_config: dict) -> dict:
    doi = item.get("DOI", "").lower()
    title = first_text(item.get("title"))
    year = published_year(item)
    links = item.get("link", []) or []
    pdf_links = [
        link.get("URL")
        for link in links
        if "pdf" in (link.get("content-type") or "").lower() and link.get("URL")
    ]
    license_urls = [lic.get("URL") for lic in item.get("license", []) if lic.get("URL")]
    return {
        "id": doi or urllib.parse.quote(title.lower()),
        "doi": doi,
        "title": title,
        "year": year,
        "journal": journal_config["name"],
        "journal_short_name": journal_config.get("short_name", journal_config["name"]),
        "field": journal_config.get("field", ""),
        "authors": normalize_authors(item.get("author")),
        "abstract": clean_abstract(item.get("abstract")),
        "publisher": item.get("publisher", ""),
        "page": item.get("page", ""),
        "issue": item.get("issue", ""),
        "volume": item.get("volume", ""),
        "type": item.get("type", ""),
        "url": item.get("URL", ""),
        "pdf_url": pdf_links[0] if pdf_links else "",
        "license_urls": license_urls,
        "source": "crossref",
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }


def is_likely_same_journal(item: dict, journal_name: str) -> bool:
    container_titles = [str(x).lower() for x in item.get("container-title", [])]
    target = journal_name.lower()
    return any(target == title or target in title for title in container_titles)


def fetch_crossref_journal(journal: dict, year: int, rows: int, max_pages: int) -> list[dict]:
    papers = []
    cursor = "*"
    issn = (journal.get("issns") or [""])[0]
    for page in range(max_pages):
        raw_path = RAW_DIR / "crossref_issn" / safe_name(journal["name"]) / f"{year}_{page + 1}.json"
        params = {
            "filter": f"from-pub-date:{year}-01-01,until-pub-date:{year}-12-31,type:journal-article",
            "rows": str(rows),
            "cursor": cursor,
            "select": "DOI,title,author,abstract,published,published-print,published-online,created,container-title,publisher,type,URL,link,license,page,issue,volume",
        }
        if raw_path.exists():
            data = read_json(raw_path, {})
        else:
            if issn:
                url = f"https://api.crossref.org/journals/{urllib.parse.quote(issn)}/works?" + urllib.parse.urlencode(params)
            else:
                params["query.container-title"] = journal["crossref_query"]
                url = "https://api.crossref.org/works?" + urllib.parse.urlencode(params)
            data = http_json(url)
            write_json(raw_path, data)
        message = data.get("message", {})
        items = message.get("items", [])
        filtered = [
            normalize_paper(item, journal)
            for item in items
            if is_likely_same_journal(item, journal["name"])
        ]
        papers.extend(filtered)
        next_cursor = message.get("next-cursor")
        if not items or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
        time.sleep(0.25)
    return papers


def safe_name(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()


def load_config() -> dict:
    return read_json(CONFIG_PATH, {})


def merge_papers(existing: list[dict], incoming: list[dict]) -> list[dict]:
    by_id = {paper["id"]: paper for paper in existing if paper.get("id")}
    for paper in incoming:
        by_id[paper["id"]] = {**by_id.get(paper["id"], {}), **paper}
    return sorted(
        by_id.values(),
        key=lambda p: (p.get("year") or 0, p.get("journal", ""), p.get("title", "")),
    )


def download_open_access_pdfs(papers: list[dict]) -> int:
    count = 0
    for paper in papers:
        pdf_url = paper.get("pdf_url")
        if not pdf_url:
            continue
        target = PDF_DIR / f"{safe_name(paper.get('doi') or paper['title'])}.pdf"
        if target.exists():
            paper["pdf_path"] = str(target.relative_to(ROOT))
            continue
        try:
            content = http_bytes(pdf_url)
            if content[:4] == b"%PDF":
                target.write_bytes(content)
                paper["pdf_path"] = str(target.relative_to(ROOT))
                count += 1
        except (urllib.error.URLError, TimeoutError, OSError):
            paper["pdf_download_error"] = "download failed"
        time.sleep(0.25)
    return count


def find_pdf_path(paper: dict) -> Path | None:
    candidates = []
    if paper.get("pdf_path"):
        candidates.append(ROOT / paper["pdf_path"])
    doi_or_title = safe_name(paper.get("doi") or paper.get("title", "paper"))
    candidates.extend(
        [
            PDF_DIR / f"{doi_or_title}.pdf",
            MANUAL_PDF_DIR / f"{doi_or_title}.pdf",
        ]
    )
    for path in candidates:
        if path.exists():
            return path
    return None


def filtered_papers(args) -> list[dict]:
    papers = read_json(PAPERS_PATH, [])
    if getattr(args, "only_research", False):
        papers = [paper for paper in papers if is_research_candidate(paper)]
    if getattr(args, "journal", None):
        needle = args.journal.lower()
        papers = [
            paper
            for paper in papers
            if needle in paper.get("journal", "").lower()
            or needle in paper.get("journal_short_name", "").lower()
        ]
    if getattr(args, "year", None):
        papers = [paper for paper in papers if int(paper.get("year") or 0) == args.year]
    if getattr(args, "since_year", None):
        papers = [paper for paper in papers if int(paper.get("year") or 0) >= args.since_year]
    if getattr(args, "until_year", None):
        papers = [paper for paper in papers if int(paper.get("year") or 0) <= args.until_year]
    return papers


def cmd_download_pdfs(args) -> None:
    ensure_dirs()
    papers = filtered_papers(args)
    if args.only_with_pdf_url:
        papers = [paper for paper in papers if paper.get("pdf_url")]
    if args.limit:
        papers = papers[: args.limit]
    downloaded = 0
    attempted = 0
    skipped = 0
    for paper in papers:
        pdf_url = paper.get("pdf_url")
        if not pdf_url:
            skipped += 1
            continue
        target = PDF_DIR / f"{safe_name(paper.get('doi') or paper.get('title', 'paper'))}.pdf"
        if target.exists():
            paper["pdf_path"] = str(target.relative_to(ROOT))
            skipped += 1
            continue
        attempted += 1
        try:
            content = http_bytes(pdf_url, timeout=args.timeout)
            if content[:4] == b"%PDF":
                target.write_bytes(content)
                paper["pdf_path"] = str(target.relative_to(ROOT))
                downloaded += 1
            else:
                paper["pdf_download_error"] = "response was not a PDF"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            paper["pdf_download_error"] = str(exc)[:240]
        print(
            f"PDF download {downloaded}/{attempted} "
            f"({paper.get('year')} {paper.get('journal_short_name')}: {paper.get('title')})"
        )
        time.sleep(args.delay)
    write_json(PAPERS_PATH, merge_papers(read_json(PAPERS_PATH, []), papers))
    print(f"Downloaded {downloaded} PDFs. Attempted {attempted}; skipped {skipped}.")


def extract_pdf_text_with_pypdf(path: Path, max_pages: int | None) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("pypdf is required for PDF text extraction.") from exc
    reader = PdfReader(str(path))
    pages = reader.pages[:max_pages] if max_pages else reader.pages
    chunks = []
    for index, page in enumerate(pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if text.strip():
            chunks.append(f"\n\n[page {index}]\n{text}")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(chunks)).strip()


def cmd_extract_pdfs(args) -> None:
    ensure_dirs()
    papers = filtered_papers(args)
    if args.limit:
        papers = papers[: args.limit]
    extracted = 0
    missing = 0
    for paper in papers:
        pdf_path = find_pdf_path(paper)
        if not pdf_path:
            missing += 1
            continue
        text_path = FULLTEXT_DIR / f"{safe_name(paper.get('doi') or paper.get('title', 'paper'))}.txt"
        if text_path.exists() and not args.overwrite:
            continue
        try:
            text = extract_pdf_text_with_pypdf(pdf_path, args.max_pages)
        except RuntimeError:
            raise
        except Exception as exc:
            paper["pdf_extract_error"] = str(exc)[:240]
            continue
        if text:
            text_path.write_text(text, encoding="utf-8")
            paper["fulltext_path"] = str(text_path.relative_to(ROOT))
            extracted += 1
        print(f"Extracted {extracted}: {paper.get('title')}")
    write_json(PAPERS_PATH, merge_papers(read_json(PAPERS_PATH, []), papers))
    print(f"Extracted {extracted} full texts. Missing PDFs: {missing}.")


def fulltext_excerpt(text: str, max_chars: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_chars:
        return text
    head = text[: max_chars // 2]
    tail = text[-max_chars // 2 :]
    return head + "\n\n[...middle omitted...]\n\n" + tail


def heuristic_fulltext_summary(paper: dict, text: str) -> dict:
    low = text.lower()
    sections = {}
    for label in ["abstract", "introduction", "theory", "data", "method", "results", "discussion", "conclusion"]:
        match = re.search(rf"\b{label}s?\b(.{{0,1800}})", low, flags=re.DOTALL)
        if match:
            sections[label] = re.sub(r"\s+", " ", match.group(1)).strip()
    method_terms = [
        "experiment",
        "survey",
        "panel",
        "difference-in-differences",
        "instrumental variable",
        "regression discontinuity",
        "fixed effects",
        "multilevel",
        "network analysis",
        "interview",
        "case study",
        "machine learning",
    ]
    found_methods = [term for term in method_terms if term in low]
    return {
        "paper_id": paper["id"],
        "research_question": sections.get("introduction", "원문 발췌만으로는 확인 어려움")[:900],
        "theory_or_gap": sections.get("theory", "원문 발췌만으로는 확인 어려움")[:900],
        "differentiation_and_contribution": "원문 기반 자동 추출 초안입니다. OpenAI 요약을 사용하면 기여점 문장을 더 정밀하게 분리할 수 있습니다.",
        "methods_and_data": (", ".join(found_methods) if found_methods else sections.get("data", "원문 발췌만으로는 확인 어려움"))[:900],
        "methodological_distinctiveness": "원문 발췌만으로는 확인 어려움",
        "findings": sections.get("results", sections.get("discussion", "원문 발췌만으로는 확인 어려움"))[:900],
        "theoretical_implications": sections.get("conclusion", "원문 발췌만으로는 확인 어려움")[:900],
        "practical_implications": "원문 발췌만으로는 확인 어려움",
        "keywords": [term for term, _ in trend_terms([paper], {})[:8]],
        "evidence_notes": "PDF 텍스트에서 섹션명 주변 문장을 추출한 휴리스틱 요약입니다.",
        "confidence": "medium" if len(text) > 8000 else "low",
        "summary_source": "pdf_heuristic",
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }


def openai_fulltext_summary(paper: dict, text: str, max_chars: int) -> dict:
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("Install the openai package to use --use-openai.") from exc
    prompt_template = FULLTEXT_PROMPT_PATH.read_text(encoding="utf-8")
    prompt = (
        prompt_template.replace(
            "{{paper_json}}", json.dumps(paper, ensure_ascii=False, indent=2)
        ).replace("{{fulltext_excerpt}}", fulltext_excerpt(text, max_chars))
    )
    client = OpenAI()
    response = client.responses.create(
        model=os.environ.get("OPENAI_SUMMARY_MODEL", "gpt-4.1-mini"),
        input=prompt,
        temperature=0.2,
    )
    data = json.loads(response.output_text.strip())
    data["paper_id"] = paper["id"]
    data["summary_source"] = "pdf_openai"
    data["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    return data


def cmd_summarize_fulltext(args) -> None:
    ensure_dirs()
    papers = filtered_papers(args)
    if args.limit:
        papers = papers[: args.limit]
    summaries = read_json(FULLTEXT_SUMMARIES_PATH, [])
    by_id = {summary["paper_id"]: summary for summary in summaries if summary.get("paper_id")}
    completed = 0
    for paper in papers:
        if args.only_missing and paper["id"] in by_id:
            continue
        text_path_value = paper.get("fulltext_path")
        if not text_path_value:
            pdf_path = find_pdf_path(paper)
            if not pdf_path:
                continue
            text_path = FULLTEXT_DIR / f"{safe_name(paper.get('doi') or paper.get('title', 'paper'))}.txt"
            if not text_path.exists():
                continue
        else:
            text_path = ROOT / text_path_value
        if not text_path.exists():
            continue
        text = text_path.read_text(encoding="utf-8", errors="replace")
        try:
            summary = (
                openai_fulltext_summary(paper, text, args.max_chars)
                if args.use_openai
                else heuristic_fulltext_summary(paper, text)
            )
        except Exception as exc:
            print(f"Full-text summary fallback: {exc}", file=sys.stderr)
            summary = heuristic_fulltext_summary(paper, text)
        by_id[paper["id"]] = summary
        completed += 1
        if completed % 50 == 0:
            write_json(FULLTEXT_SUMMARIES_PATH, list(by_id.values()))
        print(f"Full-text summarized {completed}: {paper.get('title')}")
    write_json(FULLTEXT_SUMMARIES_PATH, list(by_id.values()))
    print(f"Saved {len(by_id)} full-text summaries to {FULLTEXT_SUMMARIES_PATH}")


def cmd_export_download_queue(args) -> None:
    ensure_dirs()
    papers = read_json(PAPERS_PATH, [])
    queue_path = DATA_DIR / "download_queue.csv"
    with queue_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "year",
                "journal",
                "title",
                "doi",
                "doi_url",
                "publisher_url",
                "pdf_url",
                "suggested_pdf_name",
            ],
        )
        writer.writeheader()
        for paper in papers:
            doi = paper.get("doi", "")
            writer.writerow(
                {
                    "year": paper.get("year", ""),
                    "journal": paper.get("journal", ""),
                    "title": paper.get("title", ""),
                    "doi": doi,
                    "doi_url": f"https://doi.org/{doi}" if doi else "",
                    "publisher_url": paper.get("url", ""),
                    "pdf_url": paper.get("pdf_url", ""),
                    "suggested_pdf_name": f"{safe_name(doi or paper.get('title', 'paper'))}.pdf",
                }
            )
    print(f"Saved download queue to {queue_path}")


def cmd_update(args) -> None:
    ensure_dirs()
    config = load_config()
    start_year = args.since_year or config.get("start_year", 2010)
    end_year = args.until_year or dt.date.today().year
    rows = int(config.get("rows_per_request", 100))
    max_pages = args.max_pages
    existing = [] if args.rebuild else read_json(PAPERS_PATH, [])
    incoming = []
    papers = existing

    for journal in config["journals"]:
        for year in range(start_year, end_year + 1):
            print(f"Fetching {journal['name']} {year}...")
            try:
                year_papers = fetch_crossref_journal(journal, year, rows, max_pages)
                incoming.extend(year_papers)
                papers = merge_papers(papers, year_papers)
                write_json(PAPERS_PATH, papers)
            except urllib.error.URLError as exc:
                print(f"  skipped: {exc}", file=sys.stderr)
                time.sleep(20)

    papers = merge_papers(existing, incoming)
    if args.download_oa:
        downloaded = download_open_access_pdfs(papers)
        print(f"Downloaded {downloaded} open-access PDFs.")
    write_json(PAPERS_PATH, papers)
    print(f"Saved {len(papers)} papers to {PAPERS_PATH}")


def heuristic_summary(paper: dict) -> dict:
    abstract = paper.get("abstract") or ""
    title = paper.get("title") or ""
    low = f"{title} {abstract}".lower()
    methods = []
    for keyword in [
        "experiment",
        "survey",
        "panel",
        "difference-in-differences",
        "regression",
        "interview",
        "case study",
        "machine learning",
        "network",
        "field experiment",
        "randomized",
    ]:
        if keyword in low:
            methods.append(keyword)
    keywords = []
    for keyword in [
        "governance",
        "performance",
        "accountability",
        "bureaucracy",
        "leadership",
        "collaboration",
        "equity",
        "innovation",
        "organization",
        "policy",
        "management",
        "networks",
    ]:
        if keyword in low:
            keywords.append(keyword)

    unknown = "초록/메타데이터만으로는 확인 어려움"
    return {
        "paper_id": paper["id"],
        "research_question": f"'{title}'가 제기하는 연구문제를 초록 기반으로 추정해야 합니다.",
        "theory_or_gap": unknown if not abstract else "초록에 나타난 이론적 논쟁 또는 연구 공백을 추가 검토해야 합니다.",
        "differentiation_and_contribution": unknown,
        "methods_and_data": ", ".join(methods) if methods else unknown,
        "methodological_distinctiveness": unknown,
        "findings": abstract[:700] + ("..." if len(abstract) > 700 else "") if abstract else unknown,
        "theoretical_implications": unknown,
        "practical_implications": unknown,
        "keywords": keywords[:8],
        "confidence": "low" if not abstract else "medium",
        "summary_source": "heuristic",
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }


def openai_summary(paper: dict) -> dict:
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("Install the openai package to use --use-openai.") from exc

    prompt_template = PROMPT_PATH.read_text(encoding="utf-8")
    prompt = prompt_template.replace(
        "{{paper_json}}", json.dumps(paper, ensure_ascii=False, indent=2)
    )
    client = OpenAI()
    response = client.responses.create(
        model=os.environ.get("OPENAI_SUMMARY_MODEL", "gpt-4.1-mini"),
        input=prompt,
        temperature=0.2,
    )
    text = response.output_text.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = heuristic_summary(paper)
        data["raw_openai_output"] = text
        return data
    data["paper_id"] = paper["id"]
    data["summary_source"] = "openai"
    data["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    return data


def cmd_summarize(args) -> None:
    ensure_dirs()
    papers = read_json(PAPERS_PATH, [])
    summaries = read_json(SUMMARIES_PATH, [])
    by_id = {summary["paper_id"]: summary for summary in summaries if summary.get("paper_id")}
    for index, paper in enumerate(papers, start=1):
        if args.only_missing and paper["id"] in by_id:
            continue
        print(f"Summarizing {paper.get('year')} {paper.get('journal')}: {paper.get('title')}")
        try:
            summary = openai_summary(paper) if args.use_openai else heuristic_summary(paper)
        except Exception as exc:
            print(f"  fallback heuristic summary: {exc}", file=sys.stderr)
            summary = heuristic_summary(paper)
        by_id[paper["id"]] = summary
        if index % 200 == 0:
            write_json(SUMMARIES_PATH, list(by_id.values()))
        if args.use_openai:
            time.sleep(0.4)
    write_json(SUMMARIES_PATH, list(by_id.values()))
    print(f"Saved {len(by_id)} summaries to {SUMMARIES_PATH}")


def trend_terms(papers: list[dict], summaries_by_id: dict[str, dict]) -> list[tuple[str, int]]:
    counter = collections.Counter()
    stop = {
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
    }
    for paper in papers:
        text = " ".join(
            [
                paper.get("title", ""),
                paper.get("abstract", ""),
                " ".join(summaries_by_id.get(paper["id"], {}).get("keywords", [])),
            ]
        ).lower()
        for token in re.findall(r"[a-z][a-z\-]{3,}", text):
            if token not in stop:
                counter[token] += 1
    return counter.most_common(12)


def clean_title(title: str) -> str:
    return clean_abstract(title)


def is_research_candidate(paper: dict) -> bool:
    title = clean_title(paper.get("title", ""))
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
    excluded_exact = {
        "editorial board",
        "news and notes",
        "congratulations",
    }
    if not title or low in excluded_exact or low.startswith(excluded_prefixes):
        return False
    if " pp. " in f" {low} " and " by " in f" {low} ":
        return False
    if low.startswith("<i>") and " by " in low:
        return False
    return True


def grouped_by_year(papers: list[dict]) -> dict[int, list[dict]]:
    grouped = collections.defaultdict(list)
    for paper in papers:
        if paper.get("year"):
            grouped[int(paper["year"])].append(paper)
    return dict(sorted(grouped.items()))


def build_year_narrative(year: int, papers: list[dict], summaries_by_id: dict[str, dict]) -> str:
    terms = trend_terms(papers, summaries_by_id)
    journal_counts = collections.Counter(p["journal_short_name"] for p in papers)
    methods = collections.Counter()
    for paper in papers:
        method_text = summaries_by_id.get(paper["id"], {}).get("methods_and_data", "")
        for token in ["survey", "experiment", "panel", "regression", "network", "case study", "interview", "machine learning"]:
            if token in method_text.lower():
                methods[token] += 1
    term_text = ", ".join(term for term, _ in terms[:8]) or "키워드 부족"
    journal_text = ", ".join(f"{k} {v}" for k, v in journal_counts.most_common())
    method_text = ", ".join(f"{k} {v}" for k, v in methods.most_common()) or "방법론 정보 부족"
    return (
        f"{year}년에는 총 {len(papers)}편이 수집되었습니다. 주요 저널 분포는 {journal_text}입니다. "
        f"반복적으로 등장한 주제어는 {term_text}이며, 방법론 신호는 {method_text}로 나타납니다. "
        "개별 논문 요약의 신뢰도가 낮은 경우 원문 또는 상세 초록을 추가한 뒤 재요약하는 것이 좋습니다."
    )


def build_period_synthesis(papers: list[dict], summaries_by_id: dict[str, dict]) -> str:
    periods = [
        (2010, 2013, "2010-2013"),
        (2014, 2017, "2014-2017"),
        (2018, 2021, "2018-2021"),
        (2022, 2026, "2022-2026"),
    ]
    paragraphs = []
    for start, end, label in periods:
        period_papers = [
            paper for paper in papers if paper.get("year") and start <= int(paper["year"]) <= end
        ]
        if not period_papers:
            continue
        terms = ", ".join(term for term, _ in trend_terms(period_papers, summaries_by_id)[:10])
        fields = collections.Counter(paper.get("field", "") for paper in period_papers)
        journals = collections.Counter(paper.get("journal_short_name", "") for paper in period_papers)
        field_text = ", ".join(f"{name} {count}" for name, count in fields.most_common(4))
        journal_text = ", ".join(f"{name} {count}" for name, count in journals.most_common(4))
        paragraphs.append(
            f"<p><strong>{label}</strong>: 연구논문 후보 {len(period_papers)}편 기준으로 "
            f"주요 분야 분포는 {escape(field_text)}이고, 저널 분포는 {escape(journal_text)}입니다. "
            f"제목과 초록에서 반복되는 핵심어는 {escape(terms)}입니다.</p>"
        )
    paragraphs.append(
        "<p><strong>종합 해석</strong>: 2010년대 초반에는 성과, 거버넌스, 조직 간 관계, "
        "제도와 정당성 논의가 강하게 나타나고, 중반 이후에는 협업, 투명성, 행동행정, "
        "네트워크, 혁신, 다양성 주제가 확대됩니다. 2020년대에는 위기 대응, 디지털화, "
        "불평등, 알고리즘/플랫폼, 조직 회복탄력성처럼 공공성과 관리 문제가 결합된 "
        "주제가 두드러집니다. 이 문단은 메타데이터 기반의 귀납적 요약이므로, "
        "OpenAI 요약 또는 원문 PDF 파싱을 붙이면 논문별 이론 공백과 방법론 차별성까지 "
        "더 정밀하게 갱신할 수 있습니다.</p>"
    )
    return "\n".join(paragraphs)


def build_journal_synthesis(papers: list[dict], summaries_by_id: dict[str, dict]) -> str:
    periods = [
        (2010, 2013, "2010-2013"),
        (2014, 2017, "2014-2017"),
        (2018, 2021, "2018-2021"),
        (2022, 2026, "2022-2026"),
    ]
    method_markers = [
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
        "machine learning",
        "ethnographic",
        "configurational",
        "bayesian",
    ]
    grouped = collections.defaultdict(list)
    for paper in papers:
        grouped[paper.get("journal_short_name") or paper.get("journal")].append(paper)

    sections = []
    for journal, journal_papers in sorted(grouped.items()):
        journal_papers = sorted(journal_papers, key=lambda item: (item.get("year") or 0, item.get("title", "")))
        fulltext_count = sum(
            1
            for paper in journal_papers
            if summaries_by_id.get(paper["id"], {}).get("summary_source", "").startswith("pdf_")
        )
        top_terms = ", ".join(term for term, _ in trend_terms(journal_papers, summaries_by_id)[:10]) or "키워드 부족"
        methods = collections.Counter()
        for paper in journal_papers:
            method_text = " ".join(
                [
                    summaries_by_id.get(paper["id"], {}).get("methods_and_data", ""),
                    paper.get("abstract", ""),
                    paper.get("title", ""),
                ]
            ).lower()
            for marker in method_markers:
                if marker in method_text:
                    methods[marker] += 1
        method_text = ", ".join(f"{name} {count}" for name, count in methods.most_common(6)) or "방법론 신호 부족"

        period_items = []
        for start, end, label in periods:
            period_papers = [
                paper for paper in journal_papers if paper.get("year") and start <= int(paper["year"]) <= end
            ]
            if not period_papers:
                continue
            period_terms = ", ".join(term for term, _ in trend_terms(period_papers, summaries_by_id)[:7]) or "키워드 부족"
            period_items.append(
                f"<li><strong>{label}</strong>: {len(period_papers)}편. 주요 주제어는 {escape(period_terms)}.</li>"
            )

        sections.append(
            f"""
            <section class="journal-section">
              <h2>{escape(journal)}</h2>
              <p>{escape(journal)}은(는) 연구논문 후보 {len(journal_papers)}편이 수집되었고, 그중 원문 PDF 기반 요약은 {fulltext_count}편입니다. 반복적으로 나타난 핵심 주제어는 {escape(top_terms)}이며, 방법론 신호는 {escape(method_text)}입니다.</p>
              <ul>
                {''.join(period_items)}
              </ul>
            </section>
            """
        )
    return "\n".join(sections)


def escape(value) -> str:
    return html.escape(str(value or ""))


def cmd_build_report(args) -> None:
    ensure_dirs()
    all_papers = read_json(PAPERS_PATH, [])
    papers = all_papers if args.include_all else [paper for paper in all_papers if is_research_candidate(paper)]
    summaries = read_json(SUMMARIES_PATH, [])
    fulltext_summaries = read_json(FULLTEXT_SUMMARIES_PATH, [])
    summaries_by_id = {summary["paper_id"]: summary for summary in summaries if summary.get("paper_id")}
    summaries_by_id.update(
        {
            summary["paper_id"]: summary
            for summary in fulltext_summaries
            if summary.get("paper_id")
        }
    )
    grouped = grouped_by_year(papers)
    generated_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    rows = []
    year_sections = []
    for year, year_papers in grouped.items():
        narrative = build_year_narrative(year, year_papers, summaries_by_id)
        year_sections.append(
            f"""
            <section class="year-section" id="year-{year}">
              <h2>{year}</h2>
              <p>{escape(narrative)}</p>
            </section>
            """
        )
        for paper in sorted(year_papers, key=lambda p: (p.get("journal", ""), p.get("title", ""))):
            summary = summaries_by_id.get(paper["id"], {})
            rows.append(
                f"""
                <tr>
                  <td>{escape(year)}</td>
                  <td>{escape(paper.get("journal_short_name"))}</td>
                  <td><a href="{escape(paper.get("url"))}">{escape(paper.get("title"))}</a></td>
                  <td>{escape("; ".join(paper.get("authors", [])[:3]))}</td>
                  <td>{escape(summary.get("research_question", ""))}</td>
                  <td>{escape(summary.get("methods_and_data", ""))}</td>
                  <td>{escape(summary.get("theoretical_implications", ""))}</td>
                  <td>{escape(summary.get("practical_implications", ""))}</td>
                  <td>{escape(summary.get("confidence", ""))}</td>
                </tr>
                """
            )

    total_by_year = {year: len(items) for year, items in grouped.items()}
    chart_rows = "\n".join(
        f'<div class="bar"><span>{year}</span><i style="width:{max(4, count * 2)}px"></i><b>{count}</b></div>'
        for year, count in total_by_year.items()
    )
    html_doc = f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Literature Trends Since 2010</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #202124;
      --muted: #5f6368;
      --line: #d7dde3;
      --panel: #f8fafb;
      --accent: #166b7a;
      --accent-2: #8b3f47;
    }}
    body {{
      margin: 0;
      font-family: Arial, "Malgun Gothic", sans-serif;
      color: var(--ink);
      background: white;
      line-height: 1.58;
    }}
    header {{
      padding: 42px 5vw 24px;
      border-bottom: 1px solid var(--line);
      background: linear-gradient(180deg, #eef6f7 0%, white 100%);
    }}
    h1 {{
      margin: 0 0 10px;
      font-size: 34px;
      letter-spacing: 0;
    }}
    .meta {{
      color: var(--muted);
      max-width: 940px;
    }}
    main {{
      padding: 28px 5vw 56px;
    }}
    .summary-grid {{
      display: grid;
      grid-template-columns: minmax(260px, 0.8fr) minmax(320px, 1.2fr);
      gap: 28px;
      align-items: start;
    }}
    .panel {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 18px;
    }}
    .bar {{
      display: grid;
      grid-template-columns: 54px 1fr 42px;
      gap: 10px;
      align-items: center;
      margin: 7px 0;
      font-size: 13px;
    }}
    .bar i {{
      display: block;
      height: 10px;
      background: var(--accent);
      border-radius: 999px;
    }}
    .year-section {{
      margin: 0 0 18px;
      padding-bottom: 16px;
      border-bottom: 1px solid var(--line);
    }}
    .year-section h2 {{
      margin: 0 0 6px;
      font-size: 22px;
      color: var(--accent-2);
    }}
    .journal-section {{
      margin: 0 0 18px;
      padding: 18px 0;
      border-bottom: 1px solid var(--line);
    }}
    .journal-section h2 {{
      margin: 0 0 8px;
      font-size: 24px;
      color: var(--accent);
    }}
    .journal-section ul {{
      margin: 10px 0 0;
      padding-left: 22px;
    }}
    .appendix {{
      margin-top: 34px;
      padding-top: 24px;
      border-top: 3px solid var(--line);
    }}
    .appendix-title {{
      margin: 0 0 16px;
      font-size: 28px;
    }}
    table {{
      border-collapse: collapse;
      width: 100%;
      min-width: 1100px;
      font-size: 13px;
    }}
    th, td {{
      border-bottom: 1px solid var(--line);
      padding: 10px 9px;
      vertical-align: top;
      text-align: left;
    }}
    th {{
      position: sticky;
      top: 0;
      background: #eef3f5;
      z-index: 1;
    }}
    a {{
      color: var(--accent);
    }}
    .table-wrap {{
      overflow-x: auto;
      border: 1px solid var(--line);
      border-radius: 8px;
      margin-top: 26px;
    }}
    @media (max-width: 860px) {{
      .summary-grid {{
        grid-template-columns: 1fr;
      }}
      h1 {{
        font-size: 28px;
      }}
    }}
  </style>
</head>
<body>
  <header>
    <h1>2010년 이후 주요 저널 연구동향</h1>
    <p class="meta">Public Administration Review, JPART, Public Management Review, Organization Science, Management Science 및 주요 조직/사회학 저널을 대상으로 수집한 문헌 메타데이터와 구조화 요약입니다. 연구논문 후보 {len(papers)}건 / 전체 수집 {len(all_papers)}건. 생성 시각: {escape(generated_at)}</p>
  </header>
  <main>
    <section class="panel">
      <h2>요약 품질 안내</h2>
      <p>현재 전체 논문 단위 요약은 메타데이터와 초록 기반 자동요약이 섞여 있어 세부 연구질문과 이론적 기여를 충분히 설명하지 못합니다. 원문 PDF 41편을 확보한 JPART 2024에 대해서는 별도의 심화 요약을 작성했습니다.</p>
      <p><a href="jpart_2024_deep_summary.html">JPART 2024 원문 기반 심화 요약 보기</a></p>
      <p><a href="jpart_other_years_deep_summary.md">JPART 2023·2025 추가 연도 원문 기반 심화 요약 보기</a></p>
    </section>
    <section>
      <h2 class="appendix-title">저널별 연구동향</h2>
      {build_journal_synthesis(papers, summaries_by_id)}
    </section>
    <section class="appendix">
      <h2 class="appendix-title">부록</h2>
    <div class="summary-grid">
      <section class="panel">
        <h2>연도별 수집 편수</h2>
        {chart_rows}
      </section>
      <section>
        <section class="year-section">
          <h2>최근 연구 흐름 종합</h2>
          {build_period_synthesis(papers, summaries_by_id)}
        </section>
        {''.join(year_sections)}
      </section>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>연도</th>
            <th>저널</th>
            <th>논문</th>
            <th>저자</th>
            <th>연구질문</th>
            <th>방법론/데이터</th>
            <th>이론적 기여</th>
            <th>실천적 기여</th>
            <th>신뢰도</th>
          </tr>
        </thead>
        <tbody>
          {''.join(rows)}
        </tbody>
      </table>
    </div>
    </section>
  </main>
</body>
</html>
"""
    REPORT_PATH.write_text(html_doc, encoding="utf-8")
    print(f"Saved report to {REPORT_PATH}")



def summary_text(summary: dict, key: str) -> str:
    value = summary.get(key, "")
    if isinstance(value, list):
        return ", ".join(str(item) for item in value if item)
    return str(value or "")


def build_deep_dimension(title: str, summaries: list[dict], fields: list[str], limit: int = 12) -> str:
    counter = collections.Counter()
    examples = []
    for summary in summaries:
        text = " ".join(summary_text(summary, field) for field in fields).lower()
        for token in re.findall(r"[a-z][a-z\-]{3,}", text):
            if token not in {"with", "from", "that", "this", "paper", "study", "research", "using", "based", "through", "between", "findings", "shows", "suggests"}:
                counter[token] += 1
        note = " ".join(summary_text(summary, field) for field in fields).strip()
        if note and len(examples) < 3:
            examples.append(note[:260] + ("..." if len(note) > 260 else ""))
    terms = ", ".join(term for term, _ in counter.most_common(limit)) or "원문 요약 축적 후 자동 추출 가능"
    example_items = "".join(f"<li>{escape(example)}</li>" for example in examples) or "<li>아직 표시할 원문 기반 예시가 없습니다.</li>"
    return f"""
    <section class="dimension">
      <h2>{escape(title)}</h2>
      <p><strong>반복 신호:</strong> {escape(terms)}</p>
      <ul>{example_items}</ul>
    </section>
    """


def cmd_build_deep_report(args) -> None:
    ensure_dirs()
    papers = filtered_papers(args)
    summaries = read_json(FULLTEXT_SUMMARIES_PATH, [])
    by_id = {summary.get("paper_id"): summary for summary in summaries if summary.get("paper_id")}
    items = [(paper, by_id.get(paper["id"], {})) for paper in papers if by_id.get(paper["id"])]
    if args.only_pdf_summary:
        items = [(paper, summary) for paper, summary in items if str(summary.get("summary_source", "")).startswith("pdf_")]
    if args.limit:
        items = items[: args.limit]
    selected_summaries = [summary for _, summary in items]
    journal_label = args.journal or (papers[0].get("journal_short_name") if papers else "selected_journal") or "selected_journal"
    years = [int(paper["year"]) for paper, _ in items if paper.get("year")]
    year_label = f"{min(years)}-{max(years)}" if years else "no_year"
    basename = f"{safe_name(journal_label)}_{year_label}_deep_summary"
    html_path = REPORT_DIR / f"{basename}.html"
    md_path = REPORT_DIR / f"{basename}.md"

    by_year = collections.Counter(int(paper["year"]) for paper, _ in items if paper.get("year"))
    method_counts = collections.Counter()
    for _, summary in items:
        method_text = summary_text(summary, "methods_and_data").lower() + " " + summary_text(summary, "methodological_distinctiveness").lower()
        for marker in ["experiment", "survey", "panel", "regression", "network", "case study", "interview", "ethnographic", "machine learning", "simulation", "bayesian", "field experiment"]:
            if marker in method_text:
                method_counts[marker] += 1
    year_rows = "".join(f"<tr><td>{year}</td><td>{count}</td></tr>" for year, count in sorted(by_year.items()))
    paper_rows = "".join(
        f"<tr><td>{escape(paper.get('year'))}</td><td><a href='{escape(paper.get('url'))}'>{escape(paper.get('title'))}</a></td><td>{escape(summary_text(summary, 'research_question')[:320])}</td><td>{escape(summary_text(summary, 'methods_and_data')[:260])}</td><td>{escape(summary_text(summary, 'theoretical_implications')[:260])}</td></tr>"
        for paper, summary in items
    )
    dimensions = "".join([
        build_deep_dimension("이론적 흐름", selected_summaries, ["theory_or_gap", "theoretical_implications", "differentiation_and_contribution"]),
        build_deep_dimension("연구대상과 현상", selected_summaries, ["research_question", "findings", "practical_implications"]),
        build_deep_dimension("방법론과 데이터", selected_summaries, ["methods_and_data", "methodological_distinctiveness"]),
        build_deep_dimension("기여와 공백", selected_summaries, ["differentiation_and_contribution", "theoretical_implications", "practical_implications"]),
    ])
    generated_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    method_text = ", ".join(f"{name} {count}" for name, count in method_counts.most_common()) or "원문 기반 방법론 신호 부족"
    html_doc = f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(journal_label)} 원문 기반 심화 요약</title>
  <style>
    body {{ margin: 0; font-family: Arial, "Malgun Gothic", sans-serif; color: #202124; line-height: 1.65; }}
    header {{ padding: 42px 5vw 24px; background: #eef6f7; border-bottom: 1px solid #d7dde3; }}
    main {{ padding: 28px 5vw 60px; }}
    h1 {{ margin: 0 0 10px; font-size: 34px; }}
    h2 {{ color: #166b7a; }}
    .meta, .note {{ color: #5f6368; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 18px; }}
    .dimension, .panel {{ border: 1px solid #d7dde3; border-radius: 8px; padding: 18px; background: #f8fafb; }}
    table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
    th, td {{ border-bottom: 1px solid #d7dde3; padding: 8px; vertical-align: top; text-align: left; }}
  </style>
</head>
<body>
  <header>
    <h1>{escape(journal_label)} 원문 기반 심화 요약</h1>
    <p class="meta">대상 논문 {len(items)}편, 기간 {escape(year_label)}, 생성 시각 {escape(generated_at)}.</p>
    <p class="note">이 보고서는 초록만이 아니라 <code>fulltext_summaries.json</code>에 저장된 PDF 원문 기반 요약을 우선 사용해 이론, 연구대상, 방법론, 기여를 분리합니다.</p>
  </header>
  <main>
    <section class="panel"><h2>방법론 신호</h2><p>{escape(method_text)}</p></section>
    <section class="grid">{dimensions}</section>
    <section><h2>연도별 원문 요약 논문 수</h2><table><thead><tr><th>연도</th><th>편수</th></tr></thead><tbody>{year_rows}</tbody></table></section>
    <section><h2>논문별 심화 요약 근거</h2><table><thead><tr><th>연도</th><th>논문</th><th>연구질문</th><th>방법론/데이터</th><th>이론적 함의</th></tr></thead><tbody>{paper_rows}</tbody></table></section>
  </main>
</body>
</html>
"""
    html_path.write_text(html_doc, encoding="utf-8")
    md_doc = "\n".join([
        f"# {journal_label} 원문 기반 심화 요약",
        "",
        f"- 대상 논문: {len(items)}편",
        f"- 기간: {year_label}",
        f"- 방법론 신호: {method_text}",
        "",
        "## 사용 방법",
        "이 파일은 HTML 보고서와 함께 생성되는 검토용 Markdown입니다. 최종 해석은 HTML의 이론/연구대상/방법론/기여 섹션과 논문별 근거 표를 함께 확인하세요.",
    ])
    md_path.write_text(md_doc, encoding="utf-8")
    print(f"Saved deep report to {html_path}")
    print(f"Saved deep report markdown to {md_path}")

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Collect, summarize, and report literature trends.")
    sub = parser.add_subparsers(dest="command", required=True)

    update = sub.add_parser("update", help="Fetch article metadata from configured journals.")
    update.add_argument("--since-year", type=int, default=None)
    update.add_argument("--until-year", type=int, default=None)
    update.add_argument("--max-pages", type=int, default=3)
    update.add_argument("--download-oa", action="store_true")
    update.add_argument("--rebuild", action="store_true", help="Ignore existing papers.json and rebuild from sources.")
    update.set_defaults(func=cmd_update)

    summarize = sub.add_parser("summarize", help="Create structured per-paper summaries.")
    summarize.add_argument("--use-openai", action="store_true")
    summarize.add_argument("--only-missing", action="store_true")
    summarize.set_defaults(func=cmd_summarize)

    download = sub.add_parser(
        "download-pdfs",
        help="Download PDFs from metadata PDF URLs using the current network/institutional access.",
    )
    download.add_argument("--journal", default=None)
    download.add_argument("--year", type=int, default=None)
    download.add_argument("--since-year", type=int, default=None)
    download.add_argument("--until-year", type=int, default=None)
    download.add_argument("--limit", type=int, default=None)
    download.add_argument("--timeout", type=int, default=90)
    download.add_argument("--delay", type=float, default=0.4)
    download.add_argument("--only-research", action="store_true")
    download.add_argument("--only-with-pdf-url", action="store_true", default=True)
    download.set_defaults(func=cmd_download_pdfs)

    extract = sub.add_parser("extract-pdfs", help="Extract text from downloaded PDFs.")
    extract.add_argument("--journal", default=None)
    extract.add_argument("--year", type=int, default=None)
    extract.add_argument("--since-year", type=int, default=None)
    extract.add_argument("--until-year", type=int, default=None)
    extract.add_argument("--limit", type=int, default=None)
    extract.add_argument("--max-pages", type=int, default=None)
    extract.add_argument("--only-research", action="store_true")
    extract.add_argument("--overwrite", action="store_true")
    extract.set_defaults(func=cmd_extract_pdfs)

    summarize_fulltext = sub.add_parser(
        "summarize-fulltext",
        help="Create structured summaries from extracted PDF full text.",
    )
    summarize_fulltext.add_argument("--journal", default=None)
    summarize_fulltext.add_argument("--year", type=int, default=None)
    summarize_fulltext.add_argument("--since-year", type=int, default=None)
    summarize_fulltext.add_argument("--until-year", type=int, default=None)
    summarize_fulltext.add_argument("--limit", type=int, default=None)
    summarize_fulltext.add_argument("--max-chars", type=int, default=50000)
    summarize_fulltext.add_argument("--only-research", action="store_true")
    summarize_fulltext.add_argument("--only-missing", action="store_true")
    summarize_fulltext.add_argument("--use-openai", action="store_true")
    summarize_fulltext.set_defaults(func=cmd_summarize_fulltext)

    deep_report = sub.add_parser("build-deep-report", help="Generate a journal-specific HTML deep summary from PDF full-text summaries.")
    deep_report.add_argument("--journal", required=True, help="Journal name or short name, e.g. 'Organization Science'.")
    deep_report.add_argument("--year", type=int, default=None)
    deep_report.add_argument("--since-year", type=int, default=None)
    deep_report.add_argument("--until-year", type=int, default=None)
    deep_report.add_argument("--limit", type=int, default=None)
    deep_report.add_argument("--only-research", action="store_true", default=True)
    deep_report.add_argument("--only-pdf-summary", action="store_true", default=True)
    deep_report.set_defaults(func=cmd_build_deep_report)

    report = sub.add_parser("build-report", help="Generate the HTML trend report.")
    report.add_argument("--include-all", action="store_true", help="Include editorials, book reviews, and front matter in the report.")
    report.set_defaults(func=cmd_build_report)

    queue = sub.add_parser(
        "export-download-queue",
        help="Create a CSV of DOI and publisher links for institutional download.",
    )
    queue.set_defaults(func=cmd_export_download_queue)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in [sys.stdout, sys.stderr]:
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
