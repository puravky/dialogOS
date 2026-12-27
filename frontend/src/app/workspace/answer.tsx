import type { Root } from "mdast";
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

export const Answer = memo(function Answer({ text }: { text: string }) {
  return (
    <div className="answer">
      <Markdown
        remarkPlugins={[remarkGfm, inlineBreaks]}
        skipHtml
        components={{
          table: ({ children }) => (
            <div className="comparison" role="region" aria-label="Table" tabIndex={0}>
              <table>{children}</table>
            </div>
          ),
          img: ({ alt }) => alt || null,
          a: ({ href, children }) => href ? (
            <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
          ) : children,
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
      <details className="citation" key={source.number}>
        <summary>[{source.number}] {label}</summary>
        <p>{source.excerpt}</p>
        {link && <a href={link.href} target="_blank" rel="noopener noreferrer">Open source ↗</a>}
      </details>
    );
  });
}
