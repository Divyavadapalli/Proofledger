import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { getApp, getApps, initializeApp } from "firebase/app";
import {
  createUserWithEmailAndPassword,
  getAuth,
  onIdTokenChanged,
  signInWithEmailAndPassword,
  signOut,
  type User,
} from "firebase/auth";

import {
  defaultApiClient,
  ProofLedgerApiError,
  setApiSessionContext,
  type OrganisationSummary,
} from "../api/client";

const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY as string | undefined,
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN as string | undefined,
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID as string | undefined,
  appId: import.meta.env.VITE_FIREBASE_APP_ID as string | undefined,
};

const authEnabled = Object.values(firebaseConfig).every((value) => Boolean(value?.trim()));

function firebaseAuth() {
  const app = getApps().length ? getApp() : initializeApp(firebaseConfig);
  return getAuth(app);
}

function errorText(error: unknown): string {
  return error instanceof ProofLedgerApiError || error instanceof Error
    ? error.message
    : "An unexpected error occurred.";
}

export function AuthWorkspace({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [authLoading, setAuthLoading] = useState(authEnabled);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!authEnabled) {
      setApiSessionContext({ idToken: null, organisationId: null, transactionId: null });
      return;
    }
    return onIdTokenChanged(firebaseAuth(), async (nextUser) => {
      setUser(nextUser);
      setError(null);
      if (nextUser) {
        setApiSessionContext({
          idToken: await nextUser.getIdToken(),
        });
      } else {
        setApiSessionContext({ idToken: null, organisationId: null, transactionId: null });
      }
      setAuthLoading(false);
    });
  }, []);

  if (!authEnabled) return <>{children}</>;
  if (authLoading) {
    return <CenteredState title="Checking sign-in" message="Verifying your Firebase session..." />;
  }
  if (!user) {
    return (
      <SignIn
        error={error}
        onError={setError}
        onAuthenticated={setUser}
      />
    );
  }
  return (
    <OrganisationWorkspace user={user} onSignedOut={() => void signOut(firebaseAuth())}>
      {children}
    </OrganisationWorkspace>
  );
}

function SignIn({
  error,
  onError,
  onAuthenticated,
}: {
  error: string | null;
  onError: (message: string | null) => void;
  onAuthenticated: (user: User) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    onError(null);
    try {
      const auth = firebaseAuth();
      const credential = creating
        ? await createUserWithEmailAndPassword(auth, email, password)
        : await signInWithEmailAndPassword(auth, email, password);
      onAuthenticated(credential.user);
    } catch (caught) {
      onError(errorText(caught));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-stone-50 px-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-xl border border-stone-200 bg-white p-6 shadow-sm">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">ProofLedger</p>
          <h1 className="mt-1 text-xl font-semibold text-slate-900">{creating ? "Create your account" : "Sign in"}</h1>
          <p className="mt-1 text-sm text-slate-600">Use your organisation account to access financial evidence.</p>
        </div>
        <label className="block text-sm font-medium text-slate-700">
          Email
          <input required type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2" />
        </label>
        <label className="block text-sm font-medium text-slate-700">
          Password
          <input required type="password" autoComplete={creating ? "new-password" : "current-password"} minLength={6} value={password} onChange={(event) => setPassword(event.target.value)} className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2" />
        </label>
        {error && <p role="alert" className="rounded-md bg-rose-50 p-2 text-sm text-rose-800">{error}</p>}
        <button disabled={busy} type="submit" className="w-full rounded-md bg-slate-900 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50">
          {busy ? "Please wait..." : creating ? "Create account" : "Sign in"}
        </button>
        <button type="button" onClick={() => { setCreating((value) => !value); onError(null); }} className="w-full text-sm text-slate-700 underline">
          {creating ? "Already registered? Sign in" : "Create an account"}
        </button>
      </form>
    </main>
  );
}

function OrganisationWorkspace({
  user,
  onSignedOut,
  children,
}: {
  user: User;
  onSignedOut: () => void;
  children: ReactNode;
}) {
  const [organisations, setOrganisations] = useState<OrganisationSummary[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [name, setName] = useState("");
  const [gstin, setGstin] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const selected = useMemo(
    () => organisations.find((organisation) => organisation.id === selectedId) ?? null,
    [organisations, selectedId],
  );

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const token = await user.getIdToken();
        setApiSessionContext({ idToken: token, organisationId: null, transactionId: null });
        const items = await defaultApiClient.listOrganisations?.();
        if (!active) return;
        const available = items ?? [];
        setOrganisations(available);
        const remembered = localStorage.getItem("proofledger.organisationId");
        const nextId = available.some((item) => item.id === remembered)
          ? remembered!
          : available[0]?.id ?? "";
        setSelectedId(nextId);
        setApiSessionContext({ organisationId: nextId || null });
      } catch (caught) {
        if (active) setError(errorText(caught));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => { active = false; };
  }, [user]);

  const selectOrganisation = (id: string) => {
    setSelectedId(id);
    localStorage.setItem("proofledger.organisationId", id);
    localStorage.removeItem("proofledger.transactionId");
    setApiSessionContext({ organisationId: id, transactionId: null });
  };

  const createOrganisation = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    setError(null);
    try {
      const created = await defaultApiClient.createOrganisation?.({
        name: name.trim(),
        ...(gstin.trim() ? { gstin: gstin.trim() } : {}),
      });
      if (!created) throw new Error("Organisation creation is not available.");
      setOrganisations((current) => [...current, created]);
      selectOrganisation(created.id);
      setName("");
      setGstin("");
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <CenteredState title="Loading organisations" message="Checking your workspace access..." />;
  if (error && organisations.length === 0) {
    return (
      <CenteredState
        title="Organisation access unavailable"
        message={error}
        action={<button onClick={onSignedOut} className="rounded-md border px-3 py-2 text-sm">Sign out</button>}
      />
    );
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-end gap-2 border-b border-stone-200 bg-white px-4 py-2 text-xs">
        {organisations.length > 0 && (
          <label className="flex items-center gap-2 text-slate-600">
            Organisation
            <select value={selectedId} onChange={(event) => selectOrganisation(event.target.value)} className="rounded border border-stone-300 bg-white px-2 py-1 text-slate-900">
              {organisations.map((organisation) => <option key={organisation.id} value={organisation.id}>{organisation.name} · {organisation.role}</option>)}
            </select>
          </label>
        )}
        <span className="text-slate-600">{user.email}</span>
        <button onClick={onSignedOut} className="rounded border border-stone-300 px-2 py-1 font-medium text-slate-700 hover:bg-stone-50">Sign out</button>
      </div>
      {selected ? <div key={selected.id}>{children}</div> : (
        <main className="flex min-h-[80vh] items-center justify-center bg-stone-50 px-4">
          <form onSubmit={createOrganisation} className="w-full max-w-md space-y-4 rounded-xl border border-stone-200 bg-white p-6 shadow-sm">
            <h1 className="text-xl font-semibold text-slate-900">Create an organisation</h1>
            <p className="text-sm text-slate-600">Create a private workspace before uploading financial documents.</p>
            <label className="block text-sm font-medium text-slate-700">Organisation name
              <input required value={name} onChange={(event) => setName(event.target.value)} className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2" />
            </label>
            <label className="block text-sm font-medium text-slate-700">GSTIN (optional)
              <input value={gstin} onChange={(event) => setGstin(event.target.value)} className="mt-1 w-full rounded-md border border-stone-300 px-3 py-2" />
            </label>
            {error && <p role="alert" className="rounded-md bg-rose-50 p-2 text-sm text-rose-800">{error}</p>}
            <button disabled={saving} className="rounded-md bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{saving ? "Creating..." : "Create organisation"}</button>
          </form>
        </main>
      )}
    </>
  );
}

function CenteredState({
  title,
  message,
  action,
}: {
  title: string;
  message: string;
  action?: ReactNode;
}) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-stone-50 px-4">
      <div className="max-w-md space-y-2 rounded-xl border border-stone-200 bg-white p-6 text-center shadow-sm">
        <h1 className="font-semibold text-slate-900">{title}</h1>
        <p role="status" className="text-sm text-slate-600">{message}</p>
        {action}
      </div>
    </main>
  );
}
