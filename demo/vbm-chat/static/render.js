/**
 * Strict XSS-safe Markdown + LaTeX renderer and formatting helpers.
 *
 * Security invariants:
 * - Every untrusted character is HTML-escaped before any Markdown tag is created.
 * - Math spans ($...$, $$...$$, \(...\), \[...\]) are extracted before Markdown
 *   formatting and HTML-escaped inside text placeholders so KaTeX parses them
 *   safely from DOM text nodes without raw HTML injection.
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

  // Restore inline tokens (code + inline math)
  out = out.replace(/\u0000I(\d+)\u0000/g, (_, idx) => stash.inline[Number(idx)] ?? "");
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

  // 3. Extract display math blocks ($$...$$ and \[...\]) before escaping/markdown
  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_, math) =>
    putBlock(`<div class="math-block">$$${escapeHtml(math)}$$</div>`)
  );
  text = text.replace(/\\\[([\s\S]+?)\\\]/g, (_, math) =>
    putBlock(`<div class="math-block">\\[${escapeHtml(math)}\\]</div>`)
  );

  // 4. Extract inline math (\(...\) and balanced $...$)
  text = text.replace(/\\\((.+?)\\\)/g, (_, math) =>
    putInline(`<span class="math-inline">\\(${escapeHtml(math)}\\)</span>`)
  );
  text = text.replace(/(^|[^\\$])\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\$)/g, (match, prefix, math) => {
    // Avoid turning plain currency ranges like "$5 to $10" into math
    if (/^\d[\d.,]*$/.test(math.trim())) {
      return match;
    }
    return `${prefix}${putInline(`<span class="math-inline">$${escapeHtml(math)}$</span>`)}`;
  });

  // 5. Escape ALL remaining raw HTML
  text = escapeHtml(text);

  // 6. Block-level Markdown conversion
  const lines = text.split("\n");
  const htmlParts = [];
  let i = 0;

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
    if (/^[-*+]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*+]\s+/, ""));
        i += 1;
      }
      htmlParts.push(
        `<ul>${items.map((item) => `<li>${renderInlineMarkdown(item, stash)}</li>`).join("")}</ul>`
      );
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
        i += 1;
      }
      htmlParts.push(
        `<ol>${items.map((item) => `<li>${renderInlineMarkdown(item, stash)}</li>`).join("")}</ol>`
      );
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
 * Safely invoke KaTeX auto-render if loaded; gracefully no-ops when offline.
 */
export function typesetMath(element) {
  if (!element || typeof globalThis.renderMathInElement !== "function") {
    return;
  }
  try {
    globalThis.renderMathInElement(element, {
      delimiters: [
        { left: "$$", right: "$$", display: true },
        { left: "\\[", right: "\\]", display: true },
        { left: "$", right: "$", display: false },
        { left: "\\(", right: "\\)", display: false },
      ],
      throwOnError: false,
      strict: "ignore",
      ignoredTags: ["script", "noscript", "style", "textarea", "pre", "code"],
    });
  } catch {
    // Graceful fallback: plain escaped LaTeX remains visible
  }
}

export function renderRichContent(element, markdownText) {
  if (!element) return;
  element.innerHTML = renderMarkdownSafe(markdownText);
  typesetMath(element);
}
