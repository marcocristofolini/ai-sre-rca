import crypto from 'node:crypto';
import { cookies } from 'next/headers';

export const SESSION_COOKIE = 'tc_session';
export const OIDC_TX_COOKIE = 'tc_oidc_tx';

export type OidcMetadata = {
  authorization_endpoint: string;
  token_endpoint: string;
  end_session_endpoint?: string;
};

export type OidcTransaction = {
  state: string;
  codeVerifier: string;
  returnTo: string;
  createdAt: number;
};

export type SessionData = {
  accessToken: string;
  idToken?: string;
  expiresAt: number;
};

const metadataCache = new Map<string, { value: OidcMetadata; expiresAt: number }>();

export function isOidcLoginConfigured(): boolean {
  return Boolean(
    process.env.OIDC_ISSUER?.trim() &&
      process.env.OIDC_CLIENT_ID?.trim() &&
      process.env.AUTH_SESSION_SECRET?.trim()
  );
}

export function getSessionSecret(): string | null {
  const secret = process.env.AUTH_SESSION_SECRET?.trim();
  return secret || null;
}

function deriveAesKey(secret: string): Buffer {
  return crypto.createHash('sha256').update(secret, 'utf8').digest();
}

export function sealCookiePayload<T>(payload: T, secret: string): string {
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', deriveAesKey(secret), iv);
  const plaintext = Buffer.from(JSON.stringify(payload), 'utf8');
  const encrypted = Buffer.concat([cipher.update(plaintext), cipher.final()]);
  const tag = cipher.getAuthTag();
  return Buffer.concat([iv, tag, encrypted]).toString('base64url');
}

export function unsealCookiePayload<T>(token: string, secret: string): T | null {
  try {
    const raw = Buffer.from(token, 'base64url');
    if (raw.length < 29) return null;
    const iv = raw.subarray(0, 12);
    const tag = raw.subarray(12, 28);
    const ciphertext = raw.subarray(28);
    const decipher = crypto.createDecipheriv('aes-256-gcm', deriveAesKey(secret), iv);
    decipher.setAuthTag(tag);
    const decrypted = Buffer.concat([decipher.update(ciphertext), decipher.final()]);
    return JSON.parse(decrypted.toString('utf8')) as T;
  } catch {
    return null;
  }
}

export function generatePkcePair(): { codeVerifier: string; codeChallenge: string } {
  const codeVerifier = crypto.randomBytes(32).toString('base64url');
  const codeChallenge = crypto
    .createHash('sha256')
    .update(codeVerifier, 'ascii')
    .digest('base64url');
  return { codeVerifier, codeChallenge };
}

export function generateState(): string {
  return crypto.randomBytes(24).toString('base64url');
}

export function timingSafeEqualStr(a: string, b: string): boolean {
  const bufA = Buffer.from(a, 'utf8');
  const bufB = Buffer.from(b, 'utf8');
  if (bufA.length !== bufB.length) return false;
  return crypto.timingSafeEqual(bufA, bufB);
}

export function sanitizeReturnTo(raw: string | null | undefined): string {
  if (!raw) return '/incidents';
  const trimmed = raw.trim();
  if (!trimmed.startsWith('/') || trimmed.startsWith('//') || trimmed.includes('\\')) {
    return '/incidents';
  }
  return trimmed;
}

export async function discoverOidcMetadata(issuer: string): Promise<OidcMetadata> {
  const normalized = issuer.trim().replace(/\/+$/, '');
  const now = Date.now();
  const cached = metadataCache.get(normalized);
  if (cached && cached.expiresAt > now) {
    return cached.value;
  }

  const explicitAuth = process.env.OIDC_AUTHORIZATION_URL?.trim();
  const explicitToken = process.env.OIDC_TOKEN_URL?.trim();
  if (explicitAuth && explicitToken) {
    const value: OidcMetadata = {
      authorization_endpoint: explicitAuth,
      token_endpoint: explicitToken,
      end_session_endpoint: process.env.OIDC_END_SESSION_URL?.trim() || undefined,
    };
    metadataCache.set(normalized, { value, expiresAt: now + 3_600_000 });
    return value;
  }

  const res = await fetch(`${normalized}/.well-known/openid-configuration`, {
    cache: 'no-store',
    signal: AbortSignal.timeout(5_000),
  });
  if (!res.ok) {
    throw new Error(`OIDC discovery failed with status ${res.status}`);
  }
  const doc = (await res.json()) as Partial<OidcMetadata>;
  if (!doc.authorization_endpoint || !doc.token_endpoint) {
    throw new Error('OIDC discovery document missing authorization_endpoint or token_endpoint');
  }
  const value: OidcMetadata = {
    authorization_endpoint: doc.authorization_endpoint,
    token_endpoint: doc.token_endpoint,
    end_session_endpoint: doc.end_session_endpoint,
  };
  metadataCache.set(normalized, { value, expiresAt: now + 3_600_000 });
  return value;
}

export function resolveRedirectUri(requestUrl: string): string {
  const explicit = process.env.OIDC_REDIRECT_URI?.trim();
  if (explicit) return explicit;
  const origin = new URL(requestUrl).origin;
  return `${origin}/api/auth/callback`;
}

export function isSecureRequest(requestUrl: string): boolean {
  if (process.env.AUTH_COOKIE_SECURE === 'true') return true;
  if (process.env.AUTH_COOKIE_SECURE === 'false') return false;
  return new URL(requestUrl).protocol === 'https:';
}

export async function getSessionAccessToken(): Promise<string | null> {
  const secret = getSessionSecret();
  if (!secret) return null;
  try {
    const store = await cookies();
    const raw = store.get(SESSION_COOKIE)?.value;
    if (!raw) return null;
    const session = unsealCookiePayload<SessionData>(raw, secret);
    if (!session || !session.accessToken) return null;
    if (typeof session.expiresAt === 'number' && session.expiresAt <= Date.now()) {
      return null;
    }
    return session.accessToken;
  } catch {
    return null;
  }
}
