import { useState } from "react";
import { Navigate } from "react-router-dom";

import { DemoSessionBanner } from "../components/DemoSessionBanner";
import { useAuth } from "../context/AuthContext";

/** Placeholder landing page; the preloaded sample audits arrive with the audit features. */
export function WorkspacePage() {
  const { session, signOut } = useAuth();
  const [signingOut, setSigningOut] = useState(false);

  if (session === null) {
    return <Navigate to="/" replace />;
  }

  const idleLabel = session.user.is_demo ? "End demo session" : "Sign out";
  const busyLabel = session.user.is_demo ? "Ending demo session…" : "Signing out…";

  function handleSignOut() {
    if (signingOut) {
      return;
    }
    // No reset afterwards: signing out always ends the session, which leaves this page.
    setSigningOut(true);
    void signOut();
  }

  return (
    <>
      {session.user.is_demo && <DemoSessionBanner startedAt={session.user.created_at} />}
      <main className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
        <div className="flex items-baseline justify-between gap-4">
          <p className="font-display text-xl font-semibold">Quantis Cloud</p>
          <button
            type="button"
            onClick={handleSignOut}
            // aria-disabled instead of `disabled` keeps keyboard focus on the button.
            aria-disabled={signingOut}
            aria-busy={signingOut}
            className="text-sm underline underline-offset-4 hover:text-pen focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-pen aria-disabled:cursor-wait aria-disabled:opacity-70"
          >
            {signingOut ? busyLabel : idleLabel}
          </button>
        </div>
        <h1 className="mt-12 font-display text-3xl font-semibold">
          {session.user.is_demo ? "Sample audit workspace" : "Your workspace"}
        </h1>
        <p className="mt-4 max-w-[60ch] leading-relaxed">
          Signed in as <span className="font-medium break-all">{session.user.email}</span>.{" "}
          {session.user.is_demo
            ? "The preloaded sample audits will open here once audit jobs are available."
            : "Your audits will appear here once audit jobs are available."}
        </p>
      </main>
    </>
  );
}
