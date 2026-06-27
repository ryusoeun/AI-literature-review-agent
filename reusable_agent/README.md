# Literature Review Agent Reusable Toolkit

이 폴더는 공동연구자가 다른 연도 또는 다른 저널의 자료를 수집하고 요약할 때 재사용할 수 있도록 핵심 코드를 모아둔 배포용 폴더입니다.

## 폴더 구성

```text
reusable_agent/
  README.md
  src/
    literature_agent.py          # 메타데이터 수집, PDF 다운로드, 텍스트 추출, 요약, 보고서 생성
    build_summary_report.py      # 수집 자료 기반 종합 요약 보고서 생성
  config/
    journals.json                # 대상 저널 목록과 ISSN 설정
  prompts/
    paper_summary_ko.md          # 초록/메타데이터 기반 요약 프롬프트
    fulltext_summary_ko.md       # PDF 원문 기반 요약 프롬프트
  scripts/
    run_metadata_update.ps1
    run_fulltext_pipeline.ps1
    run_report_build.ps1
    run_orgsci_deep_pipeline.ps1 # Organization Science 원문 기반 심화 요약
  browser/
    codex_browser_jpart_downloader.mjs
```

## 기본 사용 흐름

PowerShell에서 프로젝트 루트로 이동합니다.

```powershell
cd C:\Users\owner\Documents\Playground\literature\reusable_agent
```

### 1. 메타데이터 수집

예: JPART를 포함한 설정 저널 전체에서 2022년 이후 논문 메타데이터 수집

```powershell
.\scripts\run_metadata_update.ps1 -SinceYear 2022
```

특정 연도만 수집하려면:

```powershell
python .\src\literature_agent.py update --since-year 2022 --until-year 2022
```

### 2. PDF 확보

PDF 확보 방식은 두 가지입니다.

1. `download-pdfs` 명령으로 Crossref/OUP 메타데이터의 PDF URL을 직접 시도합니다.
2. 서울대 접근권 또는 출판사 로그인 세션이 필요한 경우, Codex 인앱 브라우저에서 `browser/codex_browser_jpart_downloader.mjs`를 사용합니다.

명령줄 직접 시도:

```powershell
python .\src\literature_agent.py download-pdfs --journal JPART --year 2022 --only-research
```

직접 다운로드가 실패하면 브라우저 세션 방식으로 전환합니다. 자세한 방법은 아래 “브라우저 기반 PDF 다운로드”를 보세요.

### 3. PDF 텍스트 추출

```powershell
.\scripts\run_fulltext_pipeline.ps1 -Journal JPART -Year 2022
```

이 스크립트는 다음 두 단계를 실행합니다.

```powershell
python .\src\literature_agent.py extract-pdfs --journal JPART --year 2022 --only-research --overwrite
python .\src\literature_agent.py summarize-fulltext --journal JPART --year 2022 --only-research --only-missing
```

### 4. 보고서 생성

```powershell
.\scripts\run_report_build.ps1
```

생성물은 `reports/` 폴더에 저장됩니다.


## Organization Science 담당자용 심화 요약 흐름

교수님이 공유한 `literature_trends.html` 같은 전체 저널 요약은 넓은 비교용이고, Organization Science를 맡은 경우에는 아래처럼 저널을 하나로 고정해 원문 기반 심화 요약까지 생성합니다.

```powershell
.\scripts\run_orgsci_deep_pipeline.ps1 -SinceYear 2016 -UntilYear 2026 -UseOpenAI
```

이 스크립트는 Organization Science 논문 메타데이터를 수집하고, 가능한 PDF를 다운로드한 뒤, PDF 텍스트 추출과 원문 기반 요약을 수행하고 마지막에 `reports/organization_science_YYYY-YYYY_deep_summary.html`을 생성합니다.

수동으로 단계별 실행하려면 다음 순서를 사용합니다.

```powershell
python .\src\literature_agent.py update --since-year 2016 --until-year 2026
python .\src\literature_agent.py download-pdfs --journal "Organization Science" --since-year 2016 --until-year 2026 --only-research
python .\src\literature_agent.py extract-pdfs --journal "Organization Science" --since-year 2016 --until-year 2026 --only-research --overwrite
python .\src\literature_agent.py summarize-fulltext --journal "Organization Science" --since-year 2016 --until-year 2026 --only-research --only-missing --use-openai
python .\src\literature_agent.py build-deep-report --journal "Organization Science" --since-year 2016 --until-year 2026
```

`build-deep-report` 결과 HTML은 초록 요약이 아니라 `fulltext_summaries.json`에 있는 PDF 원문 기반 요약을 우선 사용해 이론적 흐름, 연구대상/현상, 방법론/데이터, 기여와 공백을 분리합니다.

브라우저 세션으로 PDF를 받아야 하는 경우 기존 JPART 헬퍼도 `journal` 옵션을 받을 수 있습니다.

```javascript
await helper.downloadYear({ journal: "Organization Science", year: 2024, limit: 10 });
```

## 브라우저 기반 PDF 다운로드

OUP/JPART 또는 일부 출판사 PDF는 종종 `advance-article-pdf` 링크가 오래되거나, Cloudflare/기관접근/서울대 로그인 세션이 필요합니다. 이 경우 Codex 인앱 브라우저에서 다음 흐름을 사용합니다.

1. 인앱 브라우저에서 OUP 페이지에 접속합니다.
2. Cloudflare 확인 또는 서울대/기관 로그인을 직접 완료합니다.
3. Node REPL에서 브라우저 런타임을 준비합니다.
4. `browser/codex_browser_jpart_downloader.mjs`를 import해서 연도별 PDF를 임시 폴더에 저장합니다.
5. 임시 폴더의 PDF를 `data/pdfs/`로 복사합니다.
6. `run_fulltext_pipeline.ps1`을 실행합니다.

Codex Node REPL 예시:

```javascript
const { setupBrowserRuntime } = await import("C:/Users/owner/.codex/plugins/cache/openai-bundled/browser/26.608.12217/scripts/browser-client.mjs");
await setupBrowserRuntime({ globals: globalThis });
globalThis.browser = await agent.browsers.get("iab");

const helper = await import("file:///C:/Users/owner/Documents/Playground/literature/reusable_agent/browser/codex_browser_jpart_downloader.mjs");
await helper.prepare({ browser, nodeRepl });
await helper.downloadYear({ journal: "JPART", year: 2022, limit: 10 });
```

다운로드된 PDF는 보통 `nodeRepl.tmpDir`에 저장됩니다. 이후 PowerShell에서 복사합니다.

```powershell
.\scripts\copy_temp_jpart_pdfs.ps1
```

## OpenAI API를 쓰는 고품질 요약

환경변수 `OPENAI_API_KEY`가 있으면 원문 기반 요약 품질이 훨씬 좋아집니다.

```powershell
$env:OPENAI_API_KEY="..."
python .\src\literature_agent.py summarize-fulltext --journal JPART --year 2022 --only-research --only-missing --use-openai
```

API 키가 없으면 휴리스틱 요약이 생성됩니다. 휴리스틱 요약은 빠르지만 연구질문, 이론적 공백, 기여점 분리가 부정확할 수 있습니다.

## 산출물

기본적으로 이 툴킷을 `literature/reusable_agent` 안에서 실행하면 다음 경로가 생깁니다.

```text
data/
  papers.json
  summaries.json
  fulltext/
  fulltext_summaries.json
  pdfs/
reports/
  literature_trends.html
  literature_summary.html
```

기존 프로젝트의 `literature/data`와 `literature/reports`를 그대로 쓰고 싶다면, 원본 `literature/agent/literature_agent.py`를 실행해도 됩니다.

## 주의

- 이 코드는 출판사 접근통제를 우회하지 않습니다.
- 서울대/기관 접근권이 있는 경우에도 로그인, Cloudflare 확인, CAPTCHA는 연구자가 직접 완료해야 합니다.
- 대량 PDF 다운로드는 기관 라이선스와 출판사 이용약관을 준수해야 합니다.
- 공동연구자에게 공유할 때 PDF 원문 자체를 공유해도 되는지는 별도로 확인해야 합니다.
