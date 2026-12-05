import Link from "next/link";

export default function NotFound() {
  return (
    <div className="container" style={{ paddingBlock: "calc(var(--spacing) * 16)" }}>
      <h1 className="h1" style={{ marginBlockEnd: "calc(var(--spacing) * 10)" }}>
        Not found
      </h1>
      <Link href="/targets" className="button button-quiet">
        Targets
      </Link>
    </div>
  );
}
