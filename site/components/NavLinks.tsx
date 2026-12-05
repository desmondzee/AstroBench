"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import styles from "./Nav.module.css";

const NAV_ITEMS = [
  { href: "/vote", label: "Vote" },
  { href: "/leaderboard", label: "Leaderboard" },
  { href: "/gallery", label: "Gallery" },
  { href: "/about", label: "About" },
] as const;

function isCurrent(href: string, pathname: string | null): boolean {
  return pathname === href || (pathname?.startsWith(`${href}/`) ?? false);
}

export function NavList({ pathname = null }: { pathname?: string | null }) {
  return (
    <ul className={styles.list}>
      {NAV_ITEMS.map(({ href, label }) => (
        <li key={href}>
          <Link
            href={href}
            className={styles.link}
            aria-current={isCurrent(href, pathname) ? "page" : undefined}
          >
            {label}
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function ActiveNavList() {
  return <NavList pathname={usePathname()} />;
}
