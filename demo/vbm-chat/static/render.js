/**
 * Strict XSS-safe Markdown + LaTeX renderer and formatting helpers.
 *
 * Security invariants:
 * - Every untrusted character is HTML-escaped before any Markdown tag is created.
 * - Math spans ($...$, $$...$$, \(...\), \[...\], and bare LaTeX math
 *   environments) are extracted before Markdown formatting and rendered with
 *   KaTeX (`trust: false`, fresh shallow copy of safe macros) or safely escaped
 *   as plain text fallbacks when KaTeX is unavailable.
 * - Links must begin with https:// or http:// and always carry
 *   rel="noopener noreferrer" target="_blank".
 */

const HTML_ESCAPE_MAP = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

const MAX_KATEX_CACHE = 400;
const _katexCache = new Map();

const KATEX_MACROS = Object.freeze({
  "\\R": "\\mathbb{R}",
  "\\N": "\\mathbb{N}",
  "\\Z": "\\mathbb{Z}",
  "\\Q": "\\mathbb{Q}",
  "\\C": "\\mathbb{C}",
  "\\F": "\\mathbb{F}",
  "\\E": "\\mathbb{E}",
  "\\eps": "\\varepsilon",
  "\\dd": "\\mathrm{d}",
  "\\dv": "\\frac{\\mathrm{d}#1}{\\mathrm{d}#2}",
  "\\pdv": "\\frac{\\partial #1}{\\partial #2}",
  "\\abs": "\\left|#1\\right|",
  "\\norm": "\\left\\|#1\\right\\|",
  "\\bra": "\\langle #1 |",
  "\\ket": "| #1 \\rangle",
  "\\braket": "\\langle #1 | #2 \\rangle",
  "\\Tr": "\\operatorname{Tr}",
  "\\tr": "\\operatorname{tr}",
  "\\sgn": "\\operatorname{sgn}",
  "\\rank": "\\operatorname{rank}",
  "\\diag": "\\operatorname{diag}",
  "\\argmax": "\\operatorname*{arg\\,max}",
  "\\argmin": "\\operatorname*{arg\\,min}",
});

const BARE_ENV_RE =
  /\\begin\{(equation\*?|align\*?|aligned|gather\*?|multline\*?|flalign\*?|alignat\*?|cases|dcases|rcases|split|pmatrix|bmatrix|Bmatrix|vmatrix|Vmatrix|matrix|array|CD)\}([\s\S]*?)\\end\{\1\}/g;

export function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str).replace(/[&<>"']/g, (ch) => HTML_ESCAPE_MAP[ch]);
}

export function safeUrl(raw) {
  if (!raw || typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (/^https?:\/\/[^\s"'<>]+$/i.test(trimmed)) {
    return trimmed;
  }
  return null;
}

export function formatCompactNumber(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return "0";
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(n >= 1e4 ? 0 : 1)}k`;
  return String(Math.round(n));
}

export function formatNumber(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "0";
  return n.toLocaleString("en-US");
}

export function formatMs(ms) {
  if (ms === null || ms === undefined || !Number.isFinite(Number(ms))) return "";
  const val = Number(ms);
  if (val < 1000) return `${Math.round(val)} ms`;
  return `${(val / 1000).toFixed(2)} s`;
}

export function trustMeta(trustLevel) {
  switch (trustLevel) {
    case "T0_KERNEL":
      return { label: "T0 Kernel Verified", badgeClass: "badge--emerald" };
    case "T0_CACHED":
      return { label: "T0 Cached", badgeClass: "badge--cyan" };
    case "T3_STATIC":
      return { label: "T3 Static Scan", badgeClass: "badge--amber" };
    case "T5_GIGALEAN":
      return { label: "T5 GigaLean Cited", badgeClass: "badge--sky" };
    case "WITHDRAWN":
      return { label: "Withdrawn", badgeClass: "badge--red" };
    case "UNVERIFIED":
    default:
      return { label: "Unverified", badgeClass: "badge--neutral" };
  }
}

export function tierBadgeClass(tier) {
  const norm = String(tier || "").toLowerCase();
  if (norm === "verified_core") return "badge--emerald";
  if (norm === "curated") return "badge--sky";
  return "badge--neutral";
}

function renderInlineMarkdown(escapedLine, stash) {
  let out = escapedLine;

  // Links: [label](url) — note `escapedLine` has already escaped HTML chars
  out = out.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (match, label, rawUrl) => {
    // Unescape &amp; in query strings for validation, then re-escape href attribute
    const candidate = rawUrl.replace(/&amp;/g, "&");
    const valid = safeUrl(candidate);
    if (!valid) {
      return `${label} (${rawUrl})`;
    }
    return `<a href="${escapeHtml(valid)}" rel="noopener noreferrer" target="_blank">${label}</a>`;
  });

  // Bold + italic
  out = out.replace(/\*\*\*([^*\n]+?)\*\*\*/g, "<strong><em>$1</em></strong>");
  // Bold
  out = out.replace(/\*\*([^*\n]+?)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/__([^_\n]+?)__/g, "<strong>$1</strong>");
  // Italic (avoid matching inside identifiers with underscores)
  out = out.replace(/(^|[^\w])\*([^*\n]+?)\*(?!\w)/g, "$1<em>$2</em>");
  // Strikethrough
  out = out.replace(/~~([^~\n]+?)~~/g, "<del>$1</del>");

  // Restore inline tokens (code + inline math) and any nested block tokens
  out = out.replace(/\u0000([BI])(\d+)\u0000/g, (_, kind, idx) => {
    const arr = kind === "B" ? stash.blocks : stash.inline;
    return arr[Number(idx)] ?? "";
  });
  return out;
}

function renderTexToHtml(rawTex, displayMode, streaming = false) {
  const tex = String(rawTex ?? "");
  const katexLib = globalThis.katex;
  if (!katexLib || typeof katexLib.renderToString !== "function") {
    return `<span class="math-fallback" data-math-pending="1" data-math-display="${
      displayMode ? "1" : "0"
    }" data-latex="${escapeHtml(tex)}">${escapeHtml(tex)}</span>`;
  }
  const cacheKey = `${displayMode ? "D" : "I"}:${tex}`;
  if (!streaming && _katexCache.has(cacheKey)) {
    const cached = _katexCache.get(cacheKey);
    _katexCache.delete(cacheKey);
    _katexCache.set(cacheKey, cached);
    return cached;
  }
  let html;
  try {
    html = katexLib.renderToString(tex, {
      displayMode,
      throwOnError: streaming,
      strict: "ignore",
      trust: false,
      output: "htmlAndMathml",
      errorColor: "#f43f5e",
      macros: { ...KATEX_MACROS },
    });
  } catch {
    return `<span class="math-fallback" data-latex="${escapeHtml(tex)}">${escapeHtml(tex)}</span>`;
  }
  if (!streaming) {
    if (_katexCache.size >= MAX_KATEX_CACHE) {
      const oldest = _katexCache.keys().next().value;
      if (oldest !== undefined) _katexCache.delete(oldest);
    }
    _katexCache.set(cacheKey, html);
  }
  return html;
}

function wrapDisplayMath(rawTex, streaming = false) {
  const tex = String(rawTex ?? "").replace(/^\s*\n|\n\s*$/g, "").trim();
  if (streaming) {
    return `<div class="math-block math-block--streaming" data-latex="${escapeHtml(tex)}"><div class="math-block-scroll">${renderTexToHtml(tex, true, true)}</div></div>`;
  }
  return `<div class="math-block" data-latex="${escapeHtml(tex)}"><div class="math-block-scroll">${renderTexToHtml(tex, true)}</div><button type="button" class="math-copy-btn" title="Copy LaTeX source" aria-label="Copy LaTeX source">TeX</button></div>`;
}

function wrapInlineMath(rawTex) {
  const tex = String(rawTex ?? "");
  return `<span class="math-inline" data-latex="${escapeHtml(tex)}">${renderTexToHtml(tex, false)}</span>`;
}

function isInsideInlineMathOnLine(full, offset) {
  const lineStart = full.lastIndexOf("\n", offset - 1) + 1;
  const before = full.slice(lineStart, offset);
  let dollarCount = 0;
  let openParen = 0;
  for (let i = 0; i < before.length; i += 1) {
    if (before[i] === "\\" && i + 1 < before.length) {
      const next = before[i + 1];
      if (next === "(") openParen += 1;
      else if (next === ")" && openParen > 0) openParen -= 1;
      i += 1;
      continue;
    }
    if (before[i] === "$") {
      if (before[i + 1] === "$") {
        i += 1;
        continue;
      }
      dollarCount += 1;
    }
  }
  return dollarCount % 2 === 1 || openParen > 0;
}

function extractInlineDollarMath(text, putInline, putEscapedDollar) {
  let out = "";
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (ch === "\\" && i + 1 < text.length) {
      const next = text[i + 1];
      if (next === "\\") {
        out += "\\\\";
        i += 2;
        continue;
      }
      if (next === "$") {
        out += putEscapedDollar();
        i += 2;
        continue;
      }
      out += ch;
      i += 1;
      continue;
    }
    if (ch === "$") {
      if (text[i + 1] === "$") {
        out += "$$";
        i += 2;
        continue;
      }
      if (i + 1 < text.length && !/\s/.test(text[i + 1])) {
        let j = i + 1;
        let matched = false;
        while (j < text.length && text[j] !== "\n") {
          if (text[j] === "\\" && j + 1 < text.length) {
            j += 2;
            continue;
          }
          if (text[j] === "$") {
            const prevChar = text[j - 1];
            const nextChar = j + 1 < text.length ? text[j + 1] : "";
            const validClose =
              j > i + 1 &&
              !/\s/.test(prevChar) &&
              nextChar !== "$" &&
              (!nextChar || !/[0-9]/.test(nextChar));
            if (validClose) {
              const math = text.slice(i + 1, j);
              out += putInline(wrapInlineMath(math));
              i = j + 1;
              matched = true;
            }
            break;
          }
          j += 1;
        }
        if (matched) continue;
      }
    }
    out += ch;
    i += 1;
  }
  return out;
}

function isTableSeparator(line) {
  const trimmed = line.trim();
  if (!trimmed.includes("|")) return false;
  const cells = trimmed.replace(/^\|/, "").replace(/\|$/, "").split("|");
  return cells.length >= 2 && cells.every((c) => /^\s*:?-{3,}:?\s*$/.test(c));
}

function splitTableRow(line) {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

/**
 * Convert untrusted Markdown + LaTeX text into sanitized HTML.
 */
export function renderMarkdownSafe(source) {
  if (!source) return "";

  const stash = {
    blocks: [],
    inline: [],
  };

  const putBlock = (html) => {
    const idx = stash.blocks.length;
    stash.blocks.push(html);
    return `\n\u0000B${idx}\u0000\n`;
  };

  const putInline = (html) => {
    const idx = stash.inline.length;
    stash.inline.push(html);
    return `\u0000I${idx}\u0000`;
  };

  const putEscapedDollar = () => putInline("$");

  let text = String(source).replace(/\r\n?/g, "\n");

  // 1. Extract fenced code blocks first (```lang ... ```)
  text = text.replace(/```([A-Za-z0-9_+-]*)[ \t]*\n([\s\S]*?)```/g, (_, lang, code) => {
    const safeLang = lang ? ` class="language-${escapeHtml(lang.toLowerCase())}"` : "";
    const trimmed = code.replace(/\n$/, "");
    return putBlock(`<pre><code${safeLang}>${escapeHtml(trimmed)}</code></pre>`);
  });

  // Handle unclosed trailing fence cleanly while streaming
  text = text.replace(/```([A-Za-z0-9_+-]*)[ \t]*\n([\s\S]*)$/g, (_, lang, code) => {
    const safeLang = lang ? ` class="language-${escapeHtml(lang.toLowerCase())}"` : "";
    return putBlock(`<pre><code${safeLang}>${escapeHtml(code)}</code></pre>`);
  });

  // 2. Extract inline code spans (`...`)
  text = text.replace(/`([^`\n]+?)`/g, (_, code) => putInline(`<code>${escapeHtml(code)}</code>`));

  // 3. Extract display math blocks ($$...$$, \[...\], and bare environments) before escaping/markdown
  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_, math) => putBlock(wrapDisplayMath(math)));
  text = text.replace(/\\\[([\s\S]+?)\\\]/g, (_, math) => putBlock(wrapDisplayMath(math)));
  text = text.replace(BARE_ENV_RE, (fullMatch, _env, _inner, offset, full) => {
    if (isInsideInlineMathOnLine(full, offset)) return fullMatch;
    return putBlock(wrapDisplayMath(fullMatch));
  });

  // Unclosed trailing display math while streaming
  text = text.replace(/(^|[^\\])(?:\$\$|\\\[)\s*\n?([\s\S]+)$/, (fullMatch, prefix, math) => {
    if (!math.trim()) return fullMatch;
    return `${prefix}${putBlock(wrapDisplayMath(math, true))}`;
  });

  // 4. Extract inline math (\(...\) and Pandoc-style balanced $...$)
  text = text.replace(/\\\(([^\n][\s\S]*?)\\\)/g, (fullMatch, math) => {
    if (math.includes("\n\n")) return fullMatch;
    return putInline(wrapInlineMath(math));
  });
  text = extractInlineDollarMath(text, putInline, putEscapedDollar);

  // 5. Escape ALL remaining raw HTML
  text = escapeHtml(text);

  // 6. Block-level Markdown conversion
  const lines = text.split("\n");
  const htmlParts = [];
  let i = 0;

  const isMathBlockToken = (line) => {
    const m = line.trim().match(/^\u0000B(\d+)\u0000$/);
    if (!m) return false;
    const html = stash.blocks[Number(m[1])] || "";
    return html.startsWith('<div class="math-block');
  };

  const isBlockBoundary = (line) => {
    const t = line.trim();
    if (!t) return true;
    if (/^\u0000B\d+\u0000$/.test(t)) return true;
    if (/^#{1,6}\s+/.test(t)) return true;
    if (/^(&gt;)\s?/.test(t)) return true;
    if (/^[-*+]\s+/.test(t)) return true;
    if (/^\d+\.\s+/.test(t)) return true;
    if (/^([-*_])\1{2,}$/.test(t)) return true;
    return false;
  };

  const collectList = (itemRe) => {
    const items = [];
    while (i < lines.length) {
      const m = lines[i].trim().match(itemRe);
      if (!m) break;
      let itemHtml = renderInlineMarkdown(m[2], stash);
      i += 1;
      while (i < lines.length) {
        let peek = i;
        while (peek < lines.length && !lines[peek].trim()) {
          peek += 1;
        }
        if (peek < lines.length && isMathBlockToken(lines[peek])) {
          const bMatch = lines[peek].trim().match(/^\u0000B(\d+)\u0000$/);
          itemHtml += stash.blocks[Number(bMatch[1])] ?? "";
          i = peek + 1;
          continue;
        }
        if (peek > i && peek < lines.length && itemRe.test(lines[peek].trim())) {
          i = peek;
        }
        break;
      }
      items.push(`<li>${itemHtml}</li>`);
    }
    return items;
  };

  while (i < lines.length) {
    const rawLine = lines[i];
    const trimmed = rawLine.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Block placeholder (fenced code or display math)
    const blockMatch = trimmed.match(/^\u0000B(\d+)\u0000$/);
    if (blockMatch) {
      htmlParts.push(stash.blocks[Number(blockMatch[1])] ?? "");
      i += 1;
      continue;
    }

    // Horizontal rule
    if (/^([-*_])\1{2,}$/.test(trimmed)) {
      htmlParts.push("<hr>");
      i += 1;
      continue;
    }

    // Headings
    const headingMatch = trimmed.match(/^(#{1,6})\s+(.*)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      htmlParts.push(`<h${level}>${renderInlineMarkdown(headingMatch[2], stash)}</h${level}>`);
      i += 1;
      continue;
    }

    // Tables (header + separator)
    if (trimmed.includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableRow(rawLine);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      const thead = `<thead><tr>${headers
        .map((h) => `<th>${renderInlineMarkdown(h, stash)}</th>`)
        .join("")}</tr></thead>`;
      const tbody = rows.length
        ? `<tbody>${rows
            .map(
              (r) =>
                `<tr>${headers
                  .map((_, idx) => `<td>${renderInlineMarkdown(r[idx] ?? "", stash)}</td>`)
                  .join("")}</tr>`
            )
            .join("")}</tbody>`
        : "";
      htmlParts.push(`<table>${thead}${tbody}</table>`);
      continue;
    }

    // Blockquotes (escaped `>` is `&gt;`)
    if (/^&gt;\s?/.test(trimmed)) {
      const quoteLines = [];
      while (i < lines.length && /^&gt;\s?/.test(lines[i].trim())) {
        quoteLines.push(lines[i].trim().replace(/^&gt;\s?/, ""));
        i += 1;
      }
      htmlParts.push(
        `<blockquote>${quoteLines
          .map((l) => renderInlineMarkdown(l, stash))
          .join("<br>")}</blockquote>`
      );
      continue;
    }

    // Unordered list
    if (/^([-*+])\s+/.test(trimmed)) {
      const items = collectList(/^([-*+])\s+(.*)$/);
      htmlParts.push(`<ul>${items.join("")}</ul>`);
      continue;
    }

    // Ordered list
    const olStartMatch = trimmed.match(/^(\d+)\.\s+/);
    if (olStartMatch) {
      const startNum = Number(olStartMatch[1]);
      const openTag = startNum > 1 ? `<ol start="${startNum}">` : "<ol>";
      const items = collectList(/^(\d+)\.\s+(.*)$/);
      htmlParts.push(`${openTag}${items.join("")}</ol>`);
      continue;
    }

    // Paragraph (join consecutive non-boundary lines)
    const paraLines = [];
    while (i < lines.length) {
      if (paraLines.length > 0 && isBlockBoundary(lines[i])) {
        break;
      }
      if (
        paraLines.length > 0 &&
        lines[i].includes("|") &&
        i + 1 < lines.length &&
        isTableSeparator(lines[i + 1])
      ) {
        break;
      }
      paraLines.push(lines[i]);
      i += 1;
    }
    htmlParts.push(
      `<p>${paraLines.map((l) => renderInlineMarkdown(l, stash)).join("<br>")}</p>`
    );
  }

  return htmlParts.join("\n");
}

/**
 * Render inline-only Markdown + LaTeX safely (no block wrappers).
 */
export function renderInlineRichSafe(source) {
  if (!source) return "";
  const stash = { blocks: [], inline: [] };
  const putInline = (html) => {
    const idx = stash.inline.length;
    stash.inline.push(html);
    return `\u0000I${idx}\u0000`;
  };
  const putEscapedDollar = () => putInline("$");
  let text = String(source).replace(/\r\n?/g, " ").replace(/\n+/g, " ");
  text = text.replace(/`([^`]+?)`/g, (_, code) => putInline(`<code>${escapeHtml(code)}</code>`));
  text = text.replace(/\\\(([^\n]+?)\\\)/g, (_, math) => putInline(wrapInlineMath(math)));
  text = extractInlineDollarMath(text, putInline, putEscapedDollar);
  text = escapeHtml(text);
  return renderInlineMarkdown(text, stash);
}

/**
 * Upgrade any pending fallback math spans if KaTeX loaded after initial render.
 */
export function typesetMath(element) {
  if (!element) return;
  const katexLib = globalThis.katex;
  if (!katexLib || typeof katexLib.renderToString !== "function") {
    return;
  }
  const pending = element.querySelectorAll
    ? element.querySelectorAll('[data-math-pending="1"]')
    : [];
  for (const node of pending) {
    const rawTex = node.getAttribute("data-latex") ?? node.textContent ?? "";
    const displayMode = node.getAttribute("data-math-display") === "1";
    const wrapper = node.parentElement;
    if (wrapper) {
      wrapper.innerHTML = renderTexToHtml(rawTex, displayMode);
    }
  }
}

export function renderRichContent(element, markdownText) {
  if (!element) return;
  element.innerHTML = renderMarkdownSafe(markdownText);
  typesetMath(element);
}
