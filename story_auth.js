"use strict";

const TOKEN_RE = /^[A-Za-z0-9_-]{43}$/;

function hexToBytes(hex) {
  if (typeof hex !== "string" || hex.length % 2 !== 0 || !/^[0-9a-f]+$/i.test(hex)) {
    throw new Error("BAD_HEX");
  }
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return out;
}

function bytesToHex(bytes) {
  let out = "";
  for (const value of bytes) out += value.toString(16).padStart(2, "0");
  return out;
}

function concatBytes(...parts) {
  const total = parts.reduce((sum, part) => sum + part.length, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}

function bytesToBigInt(bytes) {
  return bytes.length ? BigInt("0x" + bytesToHex(bytes)) : 0n;
}

function bigIntToBytes(value, width) {
  let hex = value.toString(16);
  if (hex.length % 2) hex = "0" + hex;
  const bytes = hexToBytes(hex);
  if (bytes.length > width) throw new Error("INT_TOO_LARGE");
  if (bytes.length === width) return bytes;
  const out = new Uint8Array(width);
  out.set(bytes, width - bytes.length);
  return out;
}

function modPow(base, exponent, modulus) {
  let b = base % modulus;
  if (b < 0n) b += modulus;
  let result = 1n;
  let e = exponent;
  while (e > 0n) {
    if (e & 1n) result = (result * b) % modulus;
    e >>= 1n;
    b = (b * b) % modulus;
  }
  return result;
}

function bitLength(value) {
  return value > 0n ? value.toString(2).length : 0;
}

async function digest(algorithm, data) {
  if (!globalThis.crypto || !globalThis.crypto.subtle) throw new Error("WEBCRYPTO_UNAVAILABLE");
  return new Uint8Array(await globalThis.crypto.subtle.digest(algorithm, data));
}

async function pbkdf2Sha512(password, salt, iterations) {
  if (!globalThis.crypto || !globalThis.crypto.subtle) throw new Error("WEBCRYPTO_UNAVAILABLE");
  const key = await globalThis.crypto.subtle.importKey("raw", password, "PBKDF2", false, ["deriveBits"]);
  const bits = await globalThis.crypto.subtle.deriveBits(
    { name: "PBKDF2", hash: "SHA-512", salt, iterations },
    key,
    512
  );
  return new Uint8Array(bits);
}

async function sha256(...parts) {
  return digest("SHA-256", concatBytes(...parts));
}

function xorBytes(a, b) {
  if (a.length !== b.length) throw new Error("XOR_LENGTH");
  const out = new Uint8Array(a.length);
  for (let i = 0; i < a.length; i++) out[i] = a[i] ^ b[i];
  return out;
}

function validateParameters(params) {
  if (!params || typeof params !== "object") throw new Error("BAD_PARAMS");
  const pBytes = hexToBytes(params.p);
  if (pBytes.length !== 256) throw new Error("BAD_PRIME");
  const p = bytesToBigInt(pBytes);
  if (bitLength(p) !== 2048) throw new Error("BAD_PRIME");
  const g = Number(params.g);
  if (!Number.isInteger(g) || g < 2 || g > 7) throw new Error("BAD_GENERATOR");
  if (
    (g === 2 && p % 8n !== 7n) ||
    (g === 3 && p % 3n !== 2n) ||
    (g === 5 && p % 5n !== 1n && p % 5n !== 4n) ||
    (g === 6 && p % 24n !== 19n && p % 24n !== 23n) ||
    (g === 7 && p % 7n !== 3n && p % 7n !== 5n && p % 7n !== 6n)
  ) throw new Error("BAD_GENERATOR");
  const Bbytes = hexToBytes(params.B);
  if (Bbytes.length !== 256) throw new Error("BAD_SRP_B");
  const B = bytesToBigInt(Bbytes);
  if (B <= 0n || B >= p) throw new Error("BAD_SRP_B");
  const salt1 = hexToBytes(params.salt1);
  const salt2 = hexToBytes(params.salt2);
  if (!salt1.length || !salt2.length || salt1.length > 128 || salt2.length > 128) {
    throw new Error("BAD_SALT");
  }
  const srpId = String(params.srp_id ?? "");
  if (!/^-?[0-9]{1,20}$/.test(srpId)) throw new Error("BAD_SRP_ID");
  return { p, g, B, Bbytes, salt1, salt2, pBytes, srpId };
}

async function computeProof(params, password, randomSource) {
  const { p, g, B, Bbytes, salt1, salt2, pBytes, srpId } = validateParameters(params);
  if (typeof password !== "string" || !password.length || password.length > 256) {
    throw new Error("BAD_PASSWORD");
  }
  const passwordBytes = new TextEncoder().encode(password);
  const hash1 = await sha256(salt1, passwordBytes, salt1);
  const hash2 = await sha256(salt2, hash1, salt2);
  const hash3 = await pbkdf2Sha512(hash2, salt1, 100000);
  const xBytes = await sha256(salt2, hash3, salt2);
  const x = bytesToBigInt(xBytes);

  const g256 = bigIntToBytes(BigInt(g), 256);
  const pHash = await sha256(pBytes);
  const gHash = await sha256(g256);
  const k = bytesToBigInt(await sha256(pBytes, g256));
  const gx = modPow(BigInt(g), x, p);
  const kgx = (k * gx) % p;

  const random = randomSource || ((size) => {
    if (!globalThis.crypto || !globalThis.crypto.getRandomValues) throw new Error("RANDOM_UNAVAILABLE");
    return globalThis.crypto.getRandomValues(new Uint8Array(size));
  });

  let a, A, A256, u;
  for (let attempt = 0; attempt < 16; attempt++) {
    a = bytesToBigInt(random(256));
    if (a <= 0n || a >= p) continue;
    A = modPow(BigInt(g), a, p);
    if (!(A > 0n && A < p)) continue;
    if (bitLength(A) < 2048 - 64 || bitLength(p - A) < 2048 - 64) continue;
    A256 = bigIntToBytes(A, 256);
    u = bytesToBigInt(await sha256(A256, Bbytes));
    if (u > 0n) break;
    A = undefined;
  }
  if (!A) throw new Error("RANDOM_FAILED");

  let gb = (B - kgx) % p;
  if (gb < 0n) gb += p;
  if (gb <= 0n || gb >= p) throw new Error("BAD_SRP_B");
  if (bitLength(gb) < 2048 - 64 || bitLength(p - gb) < 2048 - 64) throw new Error("BAD_SRP_B");

  const S = modPow(gb, a + u * x, p);
  const K = await sha256(bigIntToBytes(S, 256));
  const M1 = await sha256(
    xorBytes(pHash, gHash),
    await sha256(salt1),
    await sha256(salt2),
    A256,
    Bbytes,
    K
  );
  return {
    srp_id: srpId,
    A: bytesToHex(A256),
    M1: bytesToHex(M1),
  };
}

async function api(path, payload, signal) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    credentials: "omit",
    cache: "no-store",
    redirect: "error",
    referrerPolicy: "no-referrer",
    signal,
  });
  let data = null;
  try { data = await response.json(); } catch (_error) { data = null; }
  if (!response.ok || !data || typeof data !== "object") {
    const code = data && typeof data.code === "string" ? data.code : "http_error";
    const error = new Error(code);
    error.code = code;
    error.status = response.status;
    error.data = data;
    throw error;
  }
  return data;
}

const ERROR_TEXT = {
  invalid_password: "Пароль не подошёл. Проверьте раскладку и попробуйте снова.",
  too_many_attempts: "Слишком много неверных попыток. Запрос закрыт. Вернитесь в чат Journal и повторите /login.",
  expired: "Срок подтверждения истёк. Вернитесь в чат Journal и повторите /login.",
  cancelled: "Запрос отменён. Вернитесь в чат Journal и при необходимости повторите /login.",
  wrong_account: "Подтверждение выполнено для другого аккаунта Telegram. Вход отклонён. Проверьте раздел «Устройства» в Telegram.",
  challenge_expired: "Проверка устарела. Получаем новые параметры…",
  network: "Нет связи с сервером Journal. Проверьте подключение и попробуйте снова.",
  rate_limited: "Слишком много запросов. Подождите и повторите.",
  unavailable: "Подтверждение временно недоступно. Повторите позже.",
};

function setState(name) {
  for (const id of ["loading", "form", "working", "success", "error"]) {
    document.getElementById(id).hidden = id !== name;
  }
}

function showError(code, details) {
  const message = ERROR_TEXT[code] || ERROR_TEXT.unavailable;
  document.getElementById("error-text").textContent = message;
  if (code === "invalid_password" && details && Number.isInteger(details.attempts_left)) {
    document.getElementById("error-hint").textContent =
      "Осталось попыток: " + String(details.attempts_left) + ".";
    document.getElementById("error-hint").hidden = false;
  } else {
    document.getElementById("error-hint").hidden = true;
  }
  setState("error");
}

function friendlyHttpError(error) {
  if (error && error.code && ERROR_TEXT[error.code]) return error.code;
  if (error && error.status === 429) return "rate_limited";
  if (error && error.name === "AbortError") return "network";
  return "network";
}

async function start() {
  const rawToken = (location.hash || "").slice(1);
  if (!TOKEN_RE.test(rawToken)) {
    showError("expired");
    return;
  }
  try { history.replaceState(null, "", location.pathname + location.search); } catch (_error) {}
  const token = rawToken;
  const form = document.getElementById("form");
  const input = document.getElementById("password");
  const submit = document.getElementById("submit");
  const retry = document.getElementById("retry");
  let challenge = null;

  async function loadChallenge() {
    setState("loading");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 20000);
    try {
      const data = await api("/story-auth/api/challenge", { token }, controller.signal);
      challenge = data;
      const hint = document.getElementById("hint");
      if (typeof data.hint === "string" && data.hint.trim()) {
        hint.textContent = "Подсказка Telegram: " + data.hint.trim().slice(0, 200);
        hint.hidden = false;
      } else {
        hint.hidden = true;
      }
      input.value = "";
      submit.disabled = false;
      setState("form");
      setTimeout(() => { try { input.focus(); } catch (_error) {} }, 0);
    } catch (error) {
      challenge = null;
      showError(friendlyHttpError(error));
    } finally {
      clearTimeout(timer);
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!challenge || submit.disabled) return;
    const password = input.value;
    if (!password) {
      showError("invalid_password", { attempts_left: null });
      return;
    }
    submit.disabled = true;
    input.value = "";
    setState("working");
    try {
      const proof = await computeProof(challenge.srp, password);
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 30000);
      try {
        await api("/story-auth/api/verify", {
          token,
          challenge: challenge.challenge,
          srp_id: proof.srp_id,
          A: proof.A,
          M1: proof.M1,
        }, controller.signal);
      } finally {
        clearTimeout(timer);
      }
      challenge = null;
      setState("success");
    } catch (error) {
      const code = error && error.code && ERROR_TEXT[error.code] ? error.code : null;
      if (code === "invalid_password") {
        const attempts = error.data && error.data.attempts_left;
        if (Number.isInteger(attempts) && attempts <= 0) {
          showError("too_many_attempts");
          return;
        }
        await loadChallenge();
        const hint = document.getElementById("hint");
        if (Number.isInteger(attempts)) {
          hint.textContent = "Пароль не подошёл. Осталось попыток: " + String(attempts) + ".";
          hint.hidden = false;
        }
        return;
      }
      if (code === "challenge_expired") {
        await loadChallenge();
        return;
      }
      showError(code || (error && error.message === "BAD_PASSWORD" ? "invalid_password" : "unavailable"));
    }
  });

  retry.addEventListener("click", async () => {
    if (challenge) {
      setState("form");
      input.value = "";
      input.focus();
    } else {
      await loadChallenge();
    }
  });

  await loadChallenge();
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { computeProof, validateParameters, hexToBytes, bytesToHex, modPow };
}
if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
}
