import type { NextApiRequest, NextApiResponse } from "next";

export const config = { api: { bodyParser: false, responseLimit: false } };

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  const base = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_API_URL ||
    (process.env.VERCEL ? "" : "http://127.0.0.1:8000");
  if (!base) {
    res.status(503).json({ detail: "The ordering service has not been configured." });
    return;
  }
  try {
    const incoming = new URL(req.url || "/", "http://localhost");
    const target = new URL(base);
    target.pathname = target.pathname.replace(/\/$/, "") + incoming.pathname;
    target.search = incoming.search;
    const headers: Record<string, string> = {};
    for (const name of ["authorization", "content-type", "accept"]) {
      const value = req.headers[name];
      if (typeof value === "string") headers[name] = value;
    }
    let body: string | undefined;
    if (req.method !== "GET" && req.method !== "HEAD") {
      const chunks: Buffer[] = [];
      let size = 0;
      for await (const chunk of req) {
        const part = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
        size += part.length;
        if (size > 1048576) {
          res.status(413).json({ detail: "Request is too large." });
          return;
        }
        chunks.push(part);
      }
      if (size) body = Buffer.concat(chunks).toString("utf8");
    }
    const upstream = await fetch(target, { method: req.method, headers, body, cache: "no-store" });
    res.status(upstream.status);
    for (const name of ["content-type", "cache-control"]) {
      const value = upstream.headers.get(name);
      if (value) res.setHeader(name, value);
    }
    if (upstream.body) {
      const reader = upstream.body.getReader();
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        res.write(Buffer.from(value));
      }
    }
    res.end();
  } catch {
    if (!res.headersSent) {
      res.status(503).json({ detail: "The ordering service is unavailable. Please try again shortly." });
    } else {
      res.end();
    }
  }
}
