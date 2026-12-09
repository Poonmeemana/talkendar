/**
 * Page guard. FastAPI is the source of truth: for every page request we ask /api/auth/check on the
 * site's own origin (Vercel routes /api/* to the FastAPI service; in dev next.config forwards it to
 * uvicorn). /api/* itself is not matched here because FastAPI checks every API request on its own.
 */
import { NextResponse, type NextRequest } from "next/server";
import { SESSION_COOKIE } from "@/lib/auth";

export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  if (pathname === "/login") return NextResponse.next();

  const session = request.cookies.get(SESSION_COOKIE)?.value;
  if (session && (await sessionValid(request.nextUrl.origin, session))) return NextResponse.next();

  const login = new URL("/login", request.url);
  login.searchParams.set("next", pathname + search);
  return NextResponse.redirect(login);
}

async function sessionValid(origin: string, session: string): Promise<boolean> {
  try {
    const res = await fetch(`${origin}/api/auth/check`, {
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
