import styles from "./Footer.module.css";

const CREDIT_URL = "https://starlightnights.netlify.app";
const DATASET_URL = "https://huggingface.co/datasets/akoniti/astrobench";
const LICENSE_URL = "https://github.com/desmondzee/AstroBench/blob/main/LICENSE";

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
