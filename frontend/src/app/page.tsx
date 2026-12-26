import { Brand } from "./brand";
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
      <section className="cover">
        <Brand />
        <div className="intro">
          <h1>Follow the<br /> <em>evidence</em><span>.</span></h1>
          <p>Compare PDFs with web sources, check citations, and turn your findings into a research brief.</p>
        </div>
      </section>
      <div className="access">
        <Suspense fallback={<p role="status">Checking your session…</p>}>
          <Account {...props} />
        </Suspense>
      </div>
    </main>
  );
}
