/**
 * Page guard. FastAPI is the source of truth: for every page request we ask /api/auth/check
 * (privately via the Vercel service binding API_URL; localhost:8000 in dev). /api/* itself is not
 * matched here because FastAPI checks every API request on its own.
 */
import { NextResponse, type NextRequest } from "next/server";
import { SESSION_COOKIE } from "@/lib/auth";

const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";

export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  if (pathname === "/login") return NextResponse.next();

  const session = request.cookies.get(SESSION_COOKIE)?.value;
  if (session && (await sessionValid(session))) return NextResponse.next();

  const login = new URL("/login", request.url);
  login.searchParams.set("next", pathname + search);
  return NextResponse.redirect(login);
}

async function sessionValid(session: string): Promise<boolean> {
  try {
    const res = await fetch(`${API_URL}/api/auth/check`, {
      headers: { cookie: `${SESSION_COOKIE}=${session}` },
      cache: "no-store",
    });
    return res.status === 204;
  } catch {
    return false; // fail closed
  }
}

export const config = {
  matcher: ["/((?!api/|_next/static|_next/image|favicon.ico).*)"],
};
