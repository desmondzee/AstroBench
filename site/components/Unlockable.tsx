import type { ReactNode } from "react";
import { getAccess } from "@/lib/unlock";

/**
 * Renders `children` (model-labelled images) only for a visitor who has unlocked the gallery, `locked`
 * otherwise. It reads the unlock cookie, so put it inside a <Suspense> whose fallback shows no image:
 * the rest of the page stays a static shell.
 */
export default async function Unlockable({ children, locked }: { children: ReactNode; locked: ReactNode }) {
  return (await getAccess()).unlocked ? children : locked;
}
