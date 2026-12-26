import { Suspense } from "react";
import { redirect } from "next/navigation";
import { authClient } from "@/lib/auth";
import { AccountForm } from "./account-form";

async function Account({ searchParams }: PageProps<"/">) {
  const client = await authClient();
  if (client && (await client.auth.getUser()).data.user) redirect("/workspace");
  return <AccountForm configured={!!client} invalidLink={(await searchParams).error === "confirmation"} />;
}

export default function Home(props: PageProps<"/">) {
  return (
    <main className="entry">
      <section>
        <small>Research workspace</small>
        <h1>Follow the<br /> evidence<span>.</span></h1>
        <p>Keep your questions and findings together. Pick up each investigation where you left off.</p>
      </section>
      <Suspense fallback={<p>Checking your session…</p>}>
        <Account {...props} />
      </Suspense>
    </main>
  );
}
