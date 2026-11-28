const BASE = "/api";

async function 解错(r) {
  const t = await r.text();
  try {
    const j = JSON.parse(t);
    if (j && j.detail) {
      return typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    }
    return JSON.stringify(j);
  } catch {
    return t;
  }
}

export async function get(path) {
  const r = await fetch(BASE + path);
  if (!r.ok) throw new Error(await 解错(r));
  return r.json();
}

export async function post(path, body) {
  const r = await fetch(BASE + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw new Error(await 解错(r));
  return r.json();
}
