/* eslint-disable @next/next/no-img-element -- hero derivatives are pre-sized WebP from the media route */
import Link from "next/link";
import type { HeroProps } from "@/lib/content";
import styles from "./HomeHero.module.css";

/**
 * The home page's full-bleed hero. It is never labelled with its model, and its image comes only
 * from the model-neutral `h/` copy: the home page should not prime votes. Without one it shows a
 * plain dark field behind the line and the action.
 */
export default function HomeHero({ src, alt, caption, width, height }: HeroProps) {
  return (
    <section className={`${styles.hero} ${src ? "" : styles.plain}`}>
      {src && (
        <img
          className={styles.image}
          src={src}
          alt={alt}
          width={width}
          height={height}
          fetchPriority="high"
          decoding="async"
        />
      )}
      <div className={`${styles.content} container`}>
        <h1 className={`${styles.headline} display`}>
          <span>Same raw telescope data.</span> <span>Different AI agents.</span> <span>You judge.</span>
        </h1>
        <div className={styles.foot}>
          <Link href="/vote" className="button">
            Start voting
          </Link>
          {src && caption && <p className={`${styles.caption} label`}>{caption}</p>}
        </div>
      </div>
    </section>
  );
}
