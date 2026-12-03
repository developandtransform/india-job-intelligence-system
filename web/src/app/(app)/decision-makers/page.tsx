import { Suspense } from "react";
import type { Metadata } from "next";
import { DecisionMakersView } from "./DecisionMakersView";

export const metadata: Metadata = { title: "Decision Makers" };
export default function Page() {
  return <Suspense><DecisionMakersView /></Suspense>;
}
