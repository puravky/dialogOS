"use client";

import { useActionState, useState } from "react";
import { ArrowRight, Eye, EyeOff, LoaderCircle } from "lucide-react";
import { authenticate } from "./actions";

export function AccountForm({ configured, invalidLink }: {
  configured: boolean;
  invalidLink: boolean;
}) {
  const [signup, setSignup] = useState(false);
  const [visible, setVisible] = useState(false);
  const [email, setEmail] = useState("");
  const [message, submit, pending] = useActionState(authenticate, "");
  const [showMessage, setShowMessage] = useState(true);
  const title = signup ? "Create account" : "Sign in";

  return (
    <form className="account" action={submit} onSubmit={() => setShowMessage(true)}>
      <div>
        <h2>{signup ? "Create your account" : "Welcome back"}</h2>
        <p>{signup ? "Start your first research session." : "Sign in to your research workspace."}</p>
      </div>
      <input type="hidden" name="mode" value={signup ? "signup" : "login"} />
      <label>Email address
        <input name="email" type="email" placeholder="you@example.com" autoComplete="email"
          value={email} onChange={e => setEmail(e.target.value)} required />
      </label>
      <div className="password">
        <label htmlFor="password">Password</label>
        <input key={title} id="password" name="password" type={visible ? "text" : "password"} required
          placeholder={signup ? "At least 8 characters" : "Enter your password"}
          autoComplete={signup ? "new-password" : "current-password"} minLength={signup ? 8 : undefined} />
        <button type="button" aria-label={visible ? "Hide password" : "Show password"}
          onClick={() => setVisible(!visible)}>{visible ? <EyeOff /> : <Eye />}</button>
      </div>
      {!configured && <p role="alert">Sign-in is temporarily unavailable.</p>}
      {showMessage && !pending && <p role="status">{message || (invalidLink && "This confirmation link is invalid or expired.")}</p>}
      <button className="primary" disabled={!configured || pending}>
        {pending ? <>Please wait… <LoaderCircle className="spin" /></> : <>{title} <ArrowRight /></>}
      </button>
      <p className="switch">{signup ? "Already have an account?" : "New to dialogOS?"}{" "}
        <button type="button" disabled={pending} onClick={() => {
          setSignup(!signup);
          setVisible(false);
          setShowMessage(false);
        }}>{signup ? "Sign in" : "Create an account"}</button>
      </p>
    </form>
  );
}
