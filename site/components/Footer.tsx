import { CREDIT_URL, DATASET_URL, LICENSE_URL } from "@/lib/links";
import styles from "./Footer.module.css";

export default function Footer() {
  return (
    <footer className={`${styles.footer} label`}>
      <div className={styles.inner}>
        <p>
          Data: Liu Hao — <a href={CREDIT_URL}>{CREDIT_URL}</a>
        </p>
        <p>
          <a href={LICENSE_URL}>Code MIT</a> · <a href={DATASET_URL}>Data CC-BY-4.0</a>
        </p>
      </div>
    </footer>
  );
}
