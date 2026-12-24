"use client";

import Link from "next/link";
import type { ComponentPropsWithoutRef } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

/**
 * The assistant's replies as formatted text. Raw HTML in a reply is shown as text, never rendered:
 * replies quote web pages and client documents (ADR-0023). Links to Athena's own pages move the
 * current tab, client-side, so the assistant and the session stay put; links to the web (sources,
 * a client's site) open in a new tab.
 */
const LINK = "font-medium text-accent underline underline-offset-2 hover:no-underline";

/** The in-app path for an href that points at Athena itself, or null for anything else. */
export function inAppPath(href: string | undefined, origin?: string): string | null {
  if (!href) return null;
  if (href.startsWith("//")) return null;
  if (href.startsWith("/") || href.startsWith("?") || href.startsWith("#")) return href;
  const here = origin ?? (typeof window === "undefined" ? undefined : window.location.origin);
  if (!here) return null;
  try {
    const url = new URL(href);
    return url.origin === here ? `${url.pathname}${url.search}${url.hash}` : null;
  } catch {
    return null;
  }
}

const components: Components = {
  p: (p) => <p className="mb-2 last:mb-0" {...p} />,
  strong: (p) => <strong className="font-semibold text-fg" {...p} />,
  em: (p) => <em className="italic" {...p} />,
  a: ({ href, children }) => {
    const path = inAppPath(href);
    return path ? (
      <Link href={path} className={LINK}>
        {children}
      </Link>
    ) : (
      <a href={href} target="_blank" rel="noreferrer noopener" className={LINK}>
        {children}
      </a>
    );
  },
  ul: (p) => <ul className="mb-2 list-disc space-y-1 pl-5 last:mb-0 marker:text-muted" {...p} />,
  ol: (p) => <ol className="mb-2 list-decimal space-y-1 pl-5 last:mb-0 marker:text-muted" {...p} />,
  li: (p) => <li className="pl-0.5" {...p} />,
  h1: (p) => <h3 className="mb-1.5 mt-3 text-[14px] font-semibold text-fg first:mt-0" {...p} />,
  h2: (p) => <h3 className="mb-1.5 mt-3 text-[14px] font-semibold text-fg first:mt-0" {...p} />,
  h3: (p) => <h4 className="mb-1 mt-2.5 text-[13px] font-semibold text-fg first:mt-0" {...p} />,
  h4: (p) => <h4 className="mb-1 mt-2.5 text-[13px] font-semibold text-fg first:mt-0" {...p} />,
  blockquote: (p) => <blockquote className="mb-2 border-l-2 border-accent-line pl-3 text-muted last:mb-0" {...p} />,
  hr: () => <hr className="my-3 border-line" />,
  code: ({ className, children, ...rest }: ComponentPropsWithoutRef<"code">) =>
    className ? (
      <code className={`${className} font-mono text-[12px]`} {...rest}>
        {children}
      </code>
    ) : (
      <code className="rounded bg-sunken px-1 py-0.5 font-mono text-[12px] text-fg" {...rest}>
        {children}
      </code>
    ),
  pre: (p) => <pre className="mb-2 overflow-x-auto rounded-lg border border-line bg-sunken p-2.5 text-[12px] leading-relaxed last:mb-0" {...p} />,
  table: (p) => (
    <div className="mb-2 overflow-x-auto rounded-lg border border-line last:mb-0">
      <table className="w-full border-collapse text-left text-[12px]" {...p} />
    </div>
  ),
  thead: (p) => <thead className="bg-sunken" {...p} />,
  th: (p) => <th className="border-b border-line px-2 py-1.5 font-semibold text-fg" {...p} />,
  td: (p) => <td className="border-b border-line px-2 py-1.5 align-top" {...p} />,
};

export function Markdown({ text }: { text: string }) {
  return (
    <div className="break-words">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components} skipHtml>
        {text}
      </ReactMarkdown>
    </div>
  );
}
