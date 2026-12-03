import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import Notes from "./Notes";

const render = (markdown: string) => renderToStaticMarkup(createElement(Notes, { markdown }));

describe("agent notes markdown", () => {
  it("drops script tags and other raw HTML", () => {
    const html = render('Before\n\n<script>alert(1)</script>\n\n<div onclick="x()">raw</div> <b>bold</b>\n\nAfter');
    expect(html).not.toMatch(/<script|<div|<b>|onclick|alert\(1\)/);
    expect(html).toContain("Before");
    expect(html).toContain("After");
  });

  it("drops javascript: links but keeps their text", () => {
    const html = render("[click me](javascript:alert(1)) and [data](data:text/html;base64,PHNjcmlwdD4=)");
    expect(html).not.toContain("javascript:");
    expect(html).not.toContain("data:text");
    expect(html).not.toContain("<a");
    expect(html).toContain("click me");
  });

  it("renders relative links as text only", () => {
    const html = render("See [the stack](intermediates/stack.png), [notes](./notes.md) and [root](/etc/passwd).");
    expect(html).not.toContain("<a");
    expect(html).not.toContain("href");
    expect(html).toContain("the stack");
  });

  it("marks absolute links as user content opening in a new tab", () => {
    const html = render("See [astroalign](https://astroalign.quatrope.org).");
    expect(html).toContain('href="https://astroalign.quatrope.org"');
    expect(html).toContain('rel="nofollow ugc noopener noreferrer"');
    expect(html).toContain('target="_blank"');
  });

  it("drops images, which point at unpublished workspace files", () => {
    expect(render("![stack](intermediates/a.png) ![remote](https://example.com/x.png)")).not.toMatch(/<img|example\.com/);
  });

  it("keeps notes headings below the page's own", () => {
    const html = render("# Title\n\n## Section\n\n### Sub");
    expect(html).toContain("<h3>Title</h3>");
    expect(html).toContain("<h4>Section</h4>");
    expect(html).toContain("<h5>Sub</h5>");
    expect(html).not.toMatch(/<h[12]/);
  });
});
