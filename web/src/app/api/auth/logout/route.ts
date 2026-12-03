import { protectedRoute, json } from "@/lib/api";
import { COOKIE_NAME } from "@/lib/session";

export const dynamic = "force-dynamic";
export const POST = protectedRoute(() => {
  const res = json({ ok: true });
  res.cookies.set(COOKIE_NAME, "", { httpOnly: true, sameSite: "lax", path: "/", maxAge: 0 });
  return res;
}, { csrf: true });
