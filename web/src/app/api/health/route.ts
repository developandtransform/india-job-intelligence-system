import { APP_VERSION } from "@/lib/env";
import { json } from "@/lib/api";

export const dynamic = "force-dynamic";
/** Public liveness probe: reveals nothing about configuration or data. */
export function GET() {
  return json({ status: "ok", version: APP_VERSION, time: new Date().toISOString() });
}
