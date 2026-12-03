import { Suspense } from "react";
import type { Metadata } from "next";
import { RunsView } from "./RunsView";

export const metadata: Metadata = { title: "Automation" };
export default function Page() {
  return <Suspense><RunsView /></Suspense>;
}
