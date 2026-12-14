// The console API client. Every request carries the token the server wrote into index.html; writes send JSON.
// Errors throw ApiError {status, code, message, details}; status 0 means the server did not answer.
const TOKEN = document.querySelector('meta[name="company-token"]')?.content || "";
export const BASE = document.querySelector('meta[name="company-base"]')?.content || "";

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export async function api(method, path, body) {
  const init = { method, cache: "no-store", headers: { "X-Company-Token": TOKEN, Accept: "application/json" } };
  if (method !== "GET") {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body === undefined ? {} : body);
  }
  let r;
  try {
    r = await fetch(`${BASE}/api/${path}`, init);
  } catch (e) {
    throw new ApiError(0, "offline", e.message);
  }
  let data = null;
  try { data = await r.json(); } catch { data = null; }
  if (!r.ok) {
    const e = (data && data.error) || {};
    throw new ApiError(r.status, e.code || `http_${r.status}`, e.message || r.statusText, e.details);
  }
  return data;
}

export const get = (path) => api("GET", path);
export const post = (path, body) => api("POST", path, body);
export const put = (path, body) => api("PUT", path, body);
export const del = (path) => api("DELETE", path);
