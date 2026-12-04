import "server-only";
import { createHmac, timingSafeEqual } from "node:crypto";
import { cookies } from "next/headers";
import { isSessionId } from "./sessions";

/**
 * The gallery unlock. Model-labelled images stay hidden from anyone who could still vote, since a voter
 * who has seen a labelled image can recognise it in a blind matchup. Finishing a vote session (every
 * matchup, then the reveal) sets a signed, HttpOnly cookie that unlocks them; `ROUND_CLOSED=1` unlocks
 * them for everyone.
 *
 * Two signed cookies, both `<session id>.<expiry, unix seconds>.<base64url HMAC-SHA256>` keyed by
 * UNLOCK_SECRET, with the purpose in the signed text so neither can stand in for the other:
 * - owner (`astrobench_owner`): set when a browser starts a session. The reveal unlocks only for the
 *   browser holding the owner cookie of that session, so a shared reveal URL unlocks nobody else.
 * - unlock (`astrobench_unlock`): set by that reveal; opens the gallery.
 * Rotating the secret (e.g. for a new round) invalidates both.
 */

export const UNLOCK_COOKIE = "astrobench_unlock";
export const UNLOCK_MAX_AGE_S = 180 * 24 * 60 * 60;
export const OWNER_COOKIE = "astrobench_owner";
/** A session is voted on in one sitting; its owner cookie only needs to outlast that. */
export const OWNER_MAX_AGE_S = 24 * 60 * 60;
const MIN_SECRET_LENGTH = 32;
/** Only outside production, when UNLOCK_SECRET is unset: lets dev servers and tests unlock. */
const DEV_SECRET = "astrobench-development-unlock-secret-not-for-production";

type Purpose = "unlock" | "owner";

export interface Access {
  unlocked: boolean;
  /** The finished session the cookie was issued for, if any (to highlight the visitor's own picks). */
  sessionId: string | null;
}

/** The signing key, or null when there is none to trust (unset in production, or shorter than 32 chars). */
export function unlockSecret(): string | null {
  const secret = process.env.UNLOCK_SECRET;
  if (secret !== undefined && secret !== "") return secret.length >= MIN_SECRET_LENGTH ? secret : null;
  return process.env.NODE_ENV === "production" ? null : DEV_SECRET;
}

const mac = (secret: string, purpose: Purpose, sessionId: string, expires: string) =>
  createHmac("sha256", secret).update(`v1|${purpose}|${sessionId}|${expires}`).digest();

function sign(purpose: Purpose, sessionId: string, maxAgeS: number, now: number): string {
  const secret = unlockSecret();
  if (!secret) throw new Error(`UNLOCK_SECRET must be set to at least ${MIN_SECRET_LENGTH} characters`);
  if (!isSessionId(sessionId)) throw new Error("not a session id");
  const expires = String(Math.floor(now / 1000) + maxAgeS);
  return `${sessionId}.${expires}.${mac(secret, purpose, sessionId, expires).toString("base64url")}`;
}

function verify(purpose: Purpose, value: string, now: number): { sessionId: string } | null {
  const secret = unlockSecret();
  if (!secret) return null;
  const parts = value.split(".");
  if (parts.length !== 3) return null;
  const [sessionId, expires, signature] = parts;
  if (!isSessionId(sessionId) || !/^\d{1,12}$/.test(expires)) return null;
  if (Number(expires) * 1000 <= now) return null;
  const expected = mac(secret, purpose, sessionId, expires);
  const given = Buffer.from(signature, "base64url");
  // Buffer.from drops characters outside the alphabet, so compare the re-encoding as well as the bytes.
  if (given.length !== expected.length || given.toString("base64url") !== signature) return null;
  return timingSafeEqual(given, expected) ? { sessionId } : null;
}

/** A cookie value unlocking the gallery for `sessionId`. Throws without a usable UNLOCK_SECRET. */
export const signUnlock = (sessionId: string, now = Date.now()) => sign("unlock", sessionId, UNLOCK_MAX_AGE_S, now);

/** The session an unlock cookie was signed for, or null if it is forged, tampered with, expired or unsigned. */
export const verifyUnlock = (value: string, now = Date.now()) => verify("unlock", value, now);

/** A cookie value marking this browser as the one that started `sessionId`. Throws without a usable secret. */
export const signOwner = (sessionId: string, now = Date.now()) => sign("owner", sessionId, OWNER_MAX_AGE_S, now);

/** The session an owner cookie was signed for, or null. */
export const verifyOwner = (value: string, now = Date.now()) => verify("owner", value, now);

export const roundClosed = () => process.env.ROUND_CLOSED === "1";

/** Access for an unlock cookie value (or none). */
export function accessFrom(value: string | undefined, now = Date.now()): Access {
  const vote = value ? verifyUnlock(value, now) : null;
  return { unlocked: vote !== null || roundClosed(), sessionId: vote?.sessionId ?? null };
}

/** Access for the current request, in a Server Component. Reads cookies, so it renders per request. */
export async function getAccess(): Promise<Access> {
  return accessFrom((await cookies()).get(UNLOCK_COOKIE)?.value);
}

/** One cookie's value out of a `Cookie` request header. */
export function cookieValue(header: string | null, name: string): string | undefined {
  for (const part of header?.split(";") ?? []) {
    const eq = part.indexOf("=");
    if (eq > 0 && part.slice(0, eq).trim() === name) return part.slice(eq + 1).trim();
  }
  return undefined;
}

/** Access for a Route Handler's request. */
export const requestAccess = (req: Request) => accessFrom(cookieValue(req.headers.get("cookie"), UNLOCK_COOKIE));

/** Whether the request comes from the browser that started `sessionId`. */
export function requestOwns(req: Request, sessionId: string): boolean {
  const value = cookieValue(req.headers.get("cookie"), OWNER_COOKIE);
  return value !== undefined && verifyOwner(value)?.sessionId === sessionId;
}

function setCookie(name: string, value: string, path: string, maxAgeS: number): string {
  const secure = process.env.NODE_ENV === "production" ? "; Secure" : "";
  return `${name}=${value}; Path=${path}; Max-Age=${maxAgeS}; HttpOnly; SameSite=Lax${secure}`;
}

/** `Set-Cookie` header value for an unlock cookie. */
export const unlockCookie = (value: string) => setCookie(UNLOCK_COOKIE, value, "/", UNLOCK_MAX_AGE_S);

/** `Set-Cookie` header value for an owner cookie; only the session API reads it. */
export const ownerCookie = (value: string) => setCookie(OWNER_COOKIE, value, "/api/session", OWNER_MAX_AGE_S);
