export function object(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown> : null;
}

export function response(status: number, body: object): Response {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
}

export async function readBody(request: Request, limit: number): Promise<unknown> {
  if (!request.body || Number(request.headers.get("Content-Length")) > limit) {
    throw new Error("Invalid body.");
  }
  const reader = request.body.getReader();
  const body = new Uint8Array(limit);
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (size + value.length > limit) {
        void reader.cancel().catch(() => {});
        throw new Error("Invalid body.");
      }
      body.set(value, size);
      size += value.length;
    }
  } finally {
    reader.releaseLock();
  }
  return JSON.parse(new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(body.subarray(0, size)));
}
