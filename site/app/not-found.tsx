import Link from "next/link";

export default function NotFound() {
  return (
    <div className="container" style={{ paddingBlock: "calc(var(--spacing) * 16)" }}>
      <h1 className="h1" style={{ marginBlockEnd: "calc(var(--spacing) * 10)" }}>
        Not found
      </h1>
      <Link href="/gallery" className="button button-quiet">
        Gallery
      </Link>
    </div>
  );
}
