import Link from "next/link";

export default function NotFound() {
  return (
    <div className="container" style={{ paddingBlock: "calc(var(--spacing) * 16)" }}>
      <h1 className="h1">Nothing here.</h1>
      <p className="body secondary" style={{ marginBlock: "calc(var(--spacing) * 4) calc(var(--spacing) * 10)" }}>
        That page does not exist, or that run is not published.
      </p>
      <Link href="/targets" className="button button-quiet">
        See all targets
      </Link>
    </div>
  );
}
