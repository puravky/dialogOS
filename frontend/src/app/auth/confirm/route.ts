import { redirect } from "next/navigation";
import { authClient } from "@/lib/auth";

export async function GET(request: Request) {
  const token_hash = new URL(request.url).searchParams.get("token_hash");
  const client = await authClient(true);
  if (client && token_hash) {
    const { error } = await client.auth.verifyOtp({ token_hash, type: "email" });
    if (!error) redirect("/workspace");
  }
  redirect("/?error=confirmation");
}
