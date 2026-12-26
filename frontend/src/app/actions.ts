"use server";

import { redirect } from "next/navigation";
import { authClient } from "@/lib/auth";

export async function authenticate(_: string, form: FormData) {
  const client = await authClient(true);
  if (!client) return "Sign-in is unavailable until Supabase is configured.";

  const email = form.get("email");
  const password = form.get("password");
  if (typeof email !== "string" || typeof password !== "string" || !password) {
    return "Enter your email and password.";
  }

  const credentials = { email: email.trim(), password };
  if (form.get("mode") === "signup") {
    const { data, error } = await client.auth.signUp(credentials);
    if (error) return "Could not create an account. Check your details and try again.";
    if (!data.session) return "Check your email to confirm your account.";
  } else {
    const { error } = await client.auth.signInWithPassword(credentials);
    if (error) return "Check your email, password and account confirmation.";
  }
  redirect("/workspace");
}

export async function signOut() {
  const client = await authClient(true);
  if (client) {
    const { error } = await client.auth.signOut({ scope: "local" });
    if (error) redirect("/workspace?error=signout");
  }
  redirect("/");
}
