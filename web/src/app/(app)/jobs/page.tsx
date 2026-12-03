import { Suspense } from "react";
import type { Metadata } from "next";
import { JobsView } from "./JobsView";

export const metadata: Metadata = { title: "Jobs" };
export default function JobsPage() {
  return <Suspense><JobsView /></Suspense>;
}
