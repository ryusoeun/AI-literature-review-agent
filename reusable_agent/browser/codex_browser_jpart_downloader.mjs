let state = {
  browser: null,
  nodeRepl: null,
  fs: null,
  path: null,
  tab: null,
  failed: new Set(),
};

export async function prepare({ browser, nodeRepl }) {
  state.browser = browser;
  state.nodeRepl = nodeRepl;
  state.fs = await import("node:fs/promises");
  state.path = await import("node:path");
  state.tab = state.tab || await browser.tabs.new();
  return true;
}

function safePdfName(doi, title) {
  return String(doi || title || "paper")
    .replace(/[^a-zA-Z0-9]+/g, "_")
    .replace(/^_|_$/g, "")
    .toLowerCase() + ".pdf";
}

async function loadTargets({ year, papersPath, journal = "JPART" }) {
  const raw = await state.fs.readFile(papersPath, "utf8");
  const papers = JSON.parse(raw);
  const tmpFiles = new Set(
    (await state.fs.readdir(state.nodeRepl.tmpDir)).filter((file) => file.endsWith(".pdf"))
  );
  return papers
    .filter((paper) => {
      const names = [paper.journal_short_name, paper.journal].filter(Boolean).map((value) => String(value).toLowerCase());
      return names.some((name) => name === String(journal).toLowerCase()) && paper.year === year && paper.pdf_url;
    })
    .map((paper) => ({
      year: paper.year,
      doi: paper.doi,
      title: paper.title,
      articleUrl: paper.url || `https://doi.org/${paper.doi}`,
      pdfUrl: paper.pdf_url,
      file: safePdfName(paper.doi, paper.title),
    }))
    .filter((target) => !tmpFiles.has(target.file) && !state.failed.has(target.file));
}

async function findPdfFromArticle(target) {
  await state.tab.goto(target.articleUrl);
  await state.tab.playwright.waitForLoadState({ state: "domcontentloaded", timeoutMs: 25000 }).catch(() => {});
  await state.tab.playwright.waitForTimeout(700);
  const links = await state.tab.playwright.evaluate(() =>
    Array.from(document.querySelectorAll("a"))
      .map((anchor) => ({
        text: (anchor.textContent || "").trim(),
        href: anchor.href,
      }))
      .filter((link) => /pdf/i.test(link.text + link.href))
      .slice(0, 8)
  );
  const pdf = links.find((link) => /article-pdf/.test(link.href)) || links[0];
  if (!pdf) {
    throw new Error("no PDF link found on article page");
  }
  return pdf.href;
}

async function savePdfFromUrl(target, url) {
  await state.tab.goto(url);
  await state.tab.playwright.waitForLoadState({ state: "domcontentloaded", timeoutMs: 15000 }).catch(() => {});
  const signedUrl = await state.tab.url();
  const response = await fetch(signedUrl, { headers: { "User-Agent": "Mozilla/5.0" } });
  const bytes = new Uint8Array(await response.arrayBuffer());
  const isPdf = bytes[0] === 0x25 && bytes[1] === 0x50 && bytes[2] === 0x44 && bytes[3] === 0x46;
  if (response.status === 200 && isPdf) {
    const out = state.path.join(state.nodeRepl.tmpDir, target.file);
    await state.fs.writeFile(out, bytes);
    return { status: response.status, size: bytes.length, isPdf, saved: out };
  }
  return { status: response.status, size: bytes.length, isPdf, saved: null };
}

export async function downloadYear({
  year,
  limit = 5,
  papersPath = "C:/Users/owner/Documents/Playground/literature/data/papers.json",
  journal = "JPART",
  preferArticlePage = true,
} = {}) {
  if (!state.browser || !state.nodeRepl) {
    throw new Error("Call prepare({ browser, nodeRepl }) first.");
  }
  const targets = (await loadTargets({ year, papersPath, journal })).slice(0, limit);
  const results = [];
  for (const target of targets) {
    try {
      const pdfUrl = preferArticlePage ? await findPdfFromArticle(target) : target.pdfUrl;
      const result = await savePdfFromUrl(target, pdfUrl);
      if (!result.isPdf) {
        state.failed.add(target.file);
      }
      results.push({ file: target.file, title: target.title, ...result });
    } catch (error) {
      state.failed.add(target.file);
      results.push({ file: target.file, title: target.title, error: String(error).slice(0, 220) });
    }
  }
  return {
    attempted: targets.length,
    ok: results.filter((result) => result.isPdf).length,
    failed: results.filter((result) => !result.isPdf).length,
    results,
  };
}

export async function resetFailures() {
  state.failed = new Set();
  return true;
}

