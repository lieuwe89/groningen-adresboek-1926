"use client";

import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTranslations } from "next-intl";

const field =
  "w-full border border-bp-amber/40 bg-transparent text-bp-ink-bright text-sm px-3 py-2 focus:outline-none focus:border-bp-amber";

export default function FeedbackButton() {
  const t = useTranslations("Feedback");
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<"idle" | "sending" | "sent" | "error" | "rate">("idle");

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = Object.fromEntries(new FormData(e.currentTarget));
    setState("sending");
    try {
      const res = await fetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // The address bar holds the page and the chosen entry, so the tip says what it is about.
        body: JSON.stringify({ ...form, page: window.location.pathname + window.location.search }),
      });
      setState(res.ok ? "sent" : res.status === 429 ? "rate" : "error");
    } catch {
      setState("error");
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setState("idle");
          setOpen(true);
        }}
        className="uppercase font-bold text-bp-amber transition-colors hover:bg-bp-amber/15 max-md:order-4 max-md:!py-[7px]"
        style={{
          fontSize: 9,
          letterSpacing: "0.18em",
          border: "1px solid color-mix(in srgb, var(--color-bp-ink-dim) 53%, transparent)",
          padding: "3px 9px",
        }}
      >
        {t("button")}
      </button>
      {open &&
        createPortal(
          <dialog
            ref={(el) => {
              dialog.current = el;
              if (el && !el.open) el.showModal();
            }}
            onClose={() => setOpen(false)}
            aria-labelledby="feedback-title"
            className="m-auto w-[min(92vw,30rem)] border border-bp-amber/40 bg-bp-blue text-bp-ink p-6 backdrop:bg-bp-blue/80"
          >
            <h2 id="feedback-title" className="text-bp-amber uppercase font-bold tracking-widest mb-3">
              {t("title")}
            </h2>
            {state === "sent" ? (
              <p className="text-sm mb-5">{t("thanks")}</p>
            ) : (
              <form onSubmit={submit} className="flex flex-col gap-3">
                <p className="text-sm">{t("intro")}</p>
                <textarea
                  name="message"
                  required
                  minLength={3}
                  maxLength={5000}
                  rows={5}
                  aria-label={t("message")}
                  placeholder={t("message")}
                  className={field}
                />
                <input name="name" maxLength={120} autoComplete="name" aria-label={t("name")} placeholder={t("name")} className={field} />
                <input name="email" type="email" maxLength={200} autoComplete="email" aria-label={t("email")} placeholder={t("email")} className={field} />
                <input name="website" tabIndex={-1} autoComplete="off" aria-hidden="true" className="hidden" />
                <p className="text-xs text-bp-ink-dim">{t("privacy")}</p>
                {(state === "error" || state === "rate") && (
                  <p role="alert" className="text-sm text-bp-err">{t(state)}</p>
                )}
                <button
                  type="submit"
                  disabled={state === "sending"}
                  className="bg-bp-amber text-bp-blue font-bold uppercase tracking-widest py-2 text-xs disabled:opacity-60"
                >
                  {t("send")}
                </button>
              </form>
            )}
            <button
              type="button"
              onClick={() => dialog.current?.close()}
              className="mt-3 w-full border border-bp-amber/40 text-bp-amber font-bold uppercase tracking-widest py-2 text-xs"
            >
              {t("close")}
            </button>
          </dialog>,
          document.body,
        )}
    </>
  );
}
