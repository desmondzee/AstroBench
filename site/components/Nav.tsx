import Link from "next/link";
import { Suspense } from "react";
import { ActiveNavList, NavList } from "./NavLinks";
import styles from "./Nav.module.css";

export default function Nav() {
  return (
    <header className={styles.header}>
      <div className={styles.pill}>
        <Link href="/" className={styles.wordmark}>
          AstroBench
        </Link>
        <nav aria-label="Main" className={styles.nav}>
          {/* The current-page highlight needs the URL, which isn't known while prerendering. */}
          <Suspense fallback={<NavList />}>
            <ActiveNavList />
          </Suspense>
        </nav>
      </div>
    </header>
  );
}
