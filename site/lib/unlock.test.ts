import { createHmac } from "node:crypto";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  accessFrom,
  cookieValue,
  OWNER_COOKIE,
  ownerCookie,
  signOwner,
  signUnlock,
  UNLOCK_COOKIE,
  UNLOCK_MAX_AGE_S,
  unlockCookie,
  unlockSecret,
  verifyOwner,
  verifyUnlock,
} from "./unlock";

const SESSION = "0b6f3c1e-4d2a-4b7e-9c1d-2e3f4a5b6c7d";
const NOW = Date.UTC(2026, 11, 4, 12);
const SECRET = "a-real-deployment-secret-0123456789abcdef";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("unlockSecret", () => {
  it("uses UNLOCK_SECRET when it is at least 32 characters", () => {
    vi.stubEnv("UNLOCK_SECRET", SECRET);
    expect(unlockSecret()).toBe(SECRET);
  });

  it("refuses a short UNLOCK_SECRET, even in development", () => {
    vi.stubEnv("UNLOCK_SECRET", "x".repeat(31));
    expect(unlockSecret()).toBeNull();
    expect(() => signUnlock(SESSION, NOW)).toThrow(/UNLOCK_SECRET/);
  });

  it("falls back to a fixed secret outside production, and to none in production", () => {
    vi.stubEnv("UNLOCK_SECRET", undefined);
    vi.stubEnv("NODE_ENV", "test");
    expect(unlockSecret()?.length).toBeGreaterThanOrEqual(32);
    vi.stubEnv("NODE_ENV", "production");
    expect(unlockSecret()).toBeNull();
    expect(() => signUnlock(SESSION, NOW)).toThrow(/UNLOCK_SECRET/);
  });
});

describe("signUnlock / verifyUnlock", () => {
  it("round-trips the session id until the cookie expires", () => {
    vi.stubEnv("UNLOCK_SECRET", SECRET);
    const value = signUnlock(SESSION, NOW);
    expect(verifyUnlock(value, NOW)).toEqual({ sessionId: SESSION });
    expect(verifyUnlock(value, NOW + (UNLOCK_MAX_AGE_S - 1) * 1000)).toEqual({ sessionId: SESSION });
    expect(verifyUnlock(value, NOW + UNLOCK_MAX_AGE_S * 1000)).toBeNull();
  });

  it("rejects forged, tampered, unsigned and malformed values", () => {
    vi.stubEnv("UNLOCK_SECRET", SECRET);
    const value = signUnlock(SESSION, NOW);
    const [id, exp, sig] = value.split(".");
    const other = "11111111-2222-4333-8444-555555555555";
    const forged = createHmac("sha256", "not-the-secret-but-long-enough-0123456789")
      .update(`v1|unlock|${id}|${exp}`)
      .digest("base64url");

    for (const bad of [
      `${id}.${exp}.${forged}`, // signed with another key
      `${other}.${exp}.${sig}`, // someone else's session on this signature
      `${id}.${Number(exp) + 86_400}.${sig}`, // extended expiry
      `${id}.${exp}`, // unsigned
      `${id}.${exp}.`,
      `${id}.${exp}.${sig}x`,
      `${id}.${exp}.${sig.slice(1)}`,
      `not-a-uuid.${exp}.${sig}`,
      `${id}.soon.${sig}`,
      "",
      "true",
      "unlocked=1",
    ]) {
      expect(verifyUnlock(bad, NOW), bad).toBeNull();
    }
  });

  it("stops verifying once the secret is rotated or removed", () => {
    vi.stubEnv("UNLOCK_SECRET", SECRET);
    const value = signUnlock(SESSION, NOW);
    vi.stubEnv("UNLOCK_SECRET", `${SECRET}-rotated`);
    expect(verifyUnlock(value, NOW)).toBeNull();
    vi.stubEnv("UNLOCK_SECRET", undefined);
    vi.stubEnv("NODE_ENV", "production");
    expect(verifyUnlock(value, NOW)).toBeNull();
  });

  it("refuses to sign anything but a session id", () => {
    vi.stubEnv("UNLOCK_SECRET", SECRET);
    expect(() => signUnlock("../../etc", NOW)).toThrow();
  });
});

describe("accessFrom", () => {
  it("is locked without a valid cookie, unlocked with one", () => {
    vi.stubEnv("UNLOCK_SECRET", SECRET);
    vi.stubEnv("ROUND_CLOSED", undefined);
    expect(accessFrom(undefined, NOW)).toEqual({ unlocked: false, sessionId: null });
    expect(accessFrom("garbage", NOW)).toEqual({ unlocked: false, sessionId: null });
    expect(accessFrom(signUnlock(SESSION, NOW), NOW)).toEqual({ unlocked: true, sessionId: SESSION });
  });

  it("is unlocked for everyone once the round is closed", () => {
    vi.stubEnv("UNLOCK_SECRET", SECRET);
    vi.stubEnv("ROUND_CLOSED", "1");
    expect(accessFrom(undefined, NOW)).toEqual({ unlocked: true, sessionId: null });
    expect(accessFrom(signUnlock(SESSION, NOW), NOW)).toEqual({ unlocked: true, sessionId: SESSION });
    vi.stubEnv("ROUND_CLOSED", "0");
    expect(accessFrom(undefined, NOW).unlocked).toBe(false);
    vi.stubEnv("ROUND_CLOSED", "true");
    expect(accessFrom(undefined, NOW).unlocked).toBe(false);
  });
});

describe("cookies", () => {
  it("sets an HttpOnly, SameSite=Lax cookie for the whole site, Secure in production", () => {
    vi.stubEnv("NODE_ENV", "test");
    const header = unlockCookie("abc");
    expect(header).toBe(`${UNLOCK_COOKIE}=abc; Path=/; Max-Age=${UNLOCK_MAX_AGE_S}; HttpOnly; SameSite=Lax`);
    vi.stubEnv("NODE_ENV", "production");
    expect(unlockCookie("abc")).toMatch(/; HttpOnly; SameSite=Lax; Secure$/);
  });

  it("reads one cookie out of a Cookie header", () => {
    expect(cookieValue(null, UNLOCK_COOKIE)).toBeUndefined();
    expect(cookieValue(`a=1; ${UNLOCK_COOKIE}=x.y.z; b=2`, UNLOCK_COOKIE)).toBe("x.y.z");
    expect(cookieValue(`x${UNLOCK_COOKIE}=nope`, UNLOCK_COOKIE)).toBeUndefined();
  });
});

describe("session owner cookie", () => {
  it("round-trips the session id, and is never accepted as an unlock (or the reverse)", () => {
    vi.stubEnv("UNLOCK_SECRET", SECRET);
    const owner = signOwner(SESSION, NOW);
    expect(verifyOwner(owner, NOW)).toEqual({ sessionId: SESSION });
    expect(verifyUnlock(owner, NOW)).toBeNull();
    expect(accessFrom(owner, NOW).unlocked).toBe(false);
    expect(verifyOwner(signUnlock(SESSION, NOW), NOW)).toBeNull();
  });

  it("is HttpOnly, SameSite=Lax and scoped to the session API", () => {
    vi.stubEnv("NODE_ENV", "test");
    expect(ownerCookie("abc")).toMatch(
      new RegExp(`^${OWNER_COOKIE}=abc; Path=/api/session; Max-Age=\\d+; HttpOnly; SameSite=Lax$`),
    );
    vi.stubEnv("NODE_ENV", "production");
    expect(ownerCookie("abc")).toMatch(/; Secure$/);
  });
});
