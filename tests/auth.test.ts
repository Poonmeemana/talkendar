import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { proxy } from "@/proxy";
import { safeNext } from "@/lib/auth";

const req = (path: string, cookie?: string) =>
  new NextRequest(`https://talkendar.test${path}`, { headers: cookie ? { cookie } : {} });

function stubCheck(status: number) {
  const fetchMock = vi.fn(async () => new Response(null, { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("proxy", () => {
  it("lets the login page through", async () => {
    const res = await proxy(req("/login"));
    expect(res.headers.get("location")).toBeNull();
  });

  it("redirects to /login with ?next when there is no cookie, without calling the API", async () => {
    const fetchMock = stubCheck(204);
    const res = await proxy(req("/calendar?month=12"));
    expect(res.status).toBe(307);
    const loc = new URL(res.headers.get("location")!);
    expect(loc.pathname).toBe("/login");
    expect(loc.searchParams.get("next")).toBe("/calendar?month=12");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("asks the API to check the cookie and allows the page when it is valid", async () => {
    const fetchMock = stubCheck(204);
    const res = await proxy(req("/", "other=1; tk_session=abc.123.sig"));
    expect(res.headers.get("location")).toBeNull();
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/api\/auth\/check$/);
    // only our cookie is forwarded
    expect((init.headers as Record<string, string>).cookie).toBe("tk_session=abc.123.sig");
  });

  it("calls /api/auth/check on the site's own origin", async () => {
    const fetchMock = stubCheck(204);
    await proxy(req("/", "tk_session=abc"));
    expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toBe("https://talkendar.test/api/auth/check");
  });

  it("redirects when the API rejects the cookie", async () => {
    stubCheck(401);
    const res = await proxy(req("/", "tk_session=old"));
    expect(new URL(res.headers.get("location")!).pathname).toBe("/login");
  });

  it("fails closed when the API is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("down"); }));
    const res = await proxy(req("/", "tk_session=abc"));
    expect(new URL(res.headers.get("location")!).pathname).toBe("/login");
  });
});

describe("safeNext", () => {
  it.each([
    ["/calendar?month=12", "/calendar?month=12"],
    ["/", "/"],
    [null, "/"],
    ["", "/"],
    ["https://evil.example", "/"],
    ["//evil.example", "/"],
    ["/\\evil.example", "/"],
    ["/login", "/"],
  ])("%s -> %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });
});
