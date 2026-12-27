import type { PhrasingContent, Root } from "mdast";
import { memo } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { visit } from "unist-util-visit";
import type { Citation } from "./stream";

// Models use inline HTML for breaks inside tables. Leave code examples intact.
function inlineBreaks() {
  return (tree: Root) => {
    visit(tree, "html", (node, index, parent) => {
      if (parent && index !== undefined && /^<br\s*\/?>$/i.test(node.value)) {
        parent.children[index] = { type: "break" };
      }
    });
  };
}

// Only rewrite prose. Preserve Markdown code, links and unknown references.
function inlineCitations() {
  return (tree: Root) => {
    visit(tree, "text", (node, index, parent) => {
      if (!parent || index === undefined || parent.type === "link" || parent.type === "linkReference") return;
      const parts: PhrasingContent[] = [];
      let start = 0;
      for (const match of node.value.matchAll(/\[(\d+)\]/g)) {
        parts.push({ type: "text", value: node.value.slice(start, match.index) });
        parts.push({ type: "link", url: "#source-" + match[1], children: [{ type: "text", value: match[0] }] });
        start = match.index + match[0].length;
      }
      if (!parts.length) return;
      parts.push({ type: "text", value: node.value.slice(start) });
      parent.children.splice(index, 1, ...parts);
      return index + parts.length;
    });
  };
}

export const Answer = memo(function Answer({ text, sources }: { text: string; sources?: Citation[] }) {
  return (
    <div className="answer">
      <Markdown
        remarkPlugins={sources?.length ? [remarkGfm, inlineBreaks, inlineCitations] : [remarkGfm, inlineBreaks]}
        skipHtml
        components={{
          table: ({ children }) => (
            <div className="comparison" role="region" aria-label="Table" tabIndex={0}>
              <table>{children}</table>
            </div>
          ),
          img: ({ alt }) => alt || null,
          a: ({ href, children }) => {
            const source = sources?.find(s => href === "#source-" + s.number);
            if (!source) return href && !href.startsWith("#source-")
              ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : children;
            if ("url" in source) {
              const link = sourceLink(source.url);
              if (link) return <a className="source-chip" href={link.href} title={source.title}
                target="_blank" rel="noopener noreferrer">
                {link.hostname.replace(/^www\./, "")}{source.published && " · " + source.published} ↗
              </a>;
            }
            return <button className="source-chip" onClick={event => {
              const scope = event.currentTarget.closest("article, .brief");
              const detail = scope?.querySelector<HTMLDetailsElement>('details[data-source="' + source.number + '"]');
              if (detail) {
                detail.open = true;
                detail.querySelector("summary")?.focus();
                detail.scrollIntoView({ block: "nearest" });
              }
            }}>{"url" in source ? source.title : source.filename + " · p. " + source.page_number}</button>;
          },
        }}
      >
        {text}
      </Markdown>
    </div>
  );
});

function sourceLink(value: string) {
  try {
    const url = new URL(value);
    if (url.username || url.password) return null;
    return url.protocol === "https:" || url.protocol === "http:" ? url : null;
  } catch {
    return null;
  }
}

export function Citations({ sources }: { sources: Citation[] }) {
  return sources.map(source => {
    const link = "url" in source ? sourceLink(source.url) : null;
    const label = "url" in source
      ? source.title + (link ? " · " + link.hostname : "")
      : source.filename + " · Page " + source.page_number + " · Passage " + (source.chunk_index + 1);

    return (
      <details className="citation" data-source={source.number} key={source.number}>
        <summary>[{source.number}] {label}{"url" in source && source.published && " · " + source.published}</summary>
        <p>{source.excerpt}</p>
        {link && <a href={link.href} target="_blank" rel="noopener noreferrer">Open source ↗</a>}
      </details>
    );
  });
}
