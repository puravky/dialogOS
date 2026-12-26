"use client";

import { useActionState, useState } from "react";
import { ArrowRight } from "lucide-react";
import { authenticate } from "./actions";

export function AccountForm({ configured, invalidLink }: {
  configured: boolean;
  invalidLink: boolean;
}) {
  const [signup, setSignup] = useState(false);
  const [message, submit, pending] = useActionState(authenticate, "");
  const [showMessage, setShowMessage] = useState(true);
  const title = signup ? "Create account" : "Sign in";

  return (
    <form className="account" action={submit} onSubmit={() => setShowMessage(true)}>
      <h2>{title}</h2>
      <input type="hidden" name="mode" value={signup ? "signup" : "login"} />
      <label>Email address<input name="email" type="email" autoComplete="email" required /></label>
      <label>Password<input name="password" type="password" required
        autoComplete={signup ? "new-password" : "current-password"} minLength={signup ? 8 : undefined} /></label>
      <button className="primary" disabled={!configured || pending}>
        {pending ? "Please wait…" : title} <ArrowRight size={18} />
      </button>
      {!configured && <p>Sign-in is unavailable. Supabase setup is incomplete.</p>}
      {showMessage && <p role="status">{message || (invalidLink && "This confirmation link is invalid or expired.")}</p>}
      <button type="button" disabled={pending} onClick={() => {
        setSignup(!signup);
        setShowMessage(false);
      }}>{signup ? "Already registered? Sign in" : "Create an account"}</button>
    </form>
  );
}
