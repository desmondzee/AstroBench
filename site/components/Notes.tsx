import Markdown, { type Components } from "react-markdown";

const ABSOLUTE = /^https?:\/\//i;

/**
 * How agent-written `notes.md` is rendered. It is untrusted text: raw HTML is skipped,
 * react-markdown's URL filter already blanks `javascript:` and similar, and on top of that:
 * - links keep their href only when absolute http(s) (relative ones point into the agent's
 *   unpublished workspace) and are marked as user content;
 * - images are dropped (workspace files, or remote images visitors would fetch);
 * - headings sit below the page's own `h2` section heading.
 */
const COMPONENTS: Components = {
  a: ({ href, children }) =>
    href && ABSOLUTE.test(href) ? (
      <a href={href} rel="nofollow ugc noopener noreferrer" target="_blank">
        {children}
      </a>
    ) : (
      <>{children}</>
    ),
  img: () => null,
  h1: ({ children }) => <h3>{children}</h3>,
  h2: ({ children }) => <h4>{children}</h4>,
  h3: ({ children }) => <h5>{children}</h5>,
  h4: ({ children }) => <h6>{children}</h6>,
  h5: ({ children }) => <h6>{children}</h6>,
};

export default function Notes({ markdown }: { markdown: string }) {
  return (
    <Markdown skipHtml components={COMPONENTS}>
      {markdown}
    </Markdown>
  );
}
