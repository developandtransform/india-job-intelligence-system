import { Suspense } from "react";
import type { Metadata } from "next";
import { CompaniesView } from "./CompaniesView";

export const metadata: Metadata = { title: "Companies" };
export default function Page() {
  return <Suspense><CompaniesView /></Suspense>;
}
