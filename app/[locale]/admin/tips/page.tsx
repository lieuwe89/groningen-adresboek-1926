/**
 * Visitor tips (see lib/feedback.ts). Gated by `middleware.ts`; the server action
 * posts to this same URL, so it sits behind the same check.
 */
import { revalidatePath } from "next/cache";
import AdminBackLink from "@/components/AdminBackLink";
import { BOOK } from "@/lib/book";
import { feedbackDb, type Tip } from "@/lib/feedback";

export const dynamic = "force-dynamic";

async function setStatus(data: FormData) {
  "use server";
  const db = feedbackDb();
  try {
    db.prepare("UPDATE tips SET status = ? WHERE id = ?").run(
      data.get("status") === "verwerkt" ? "verwerkt" : "nieuw",
      Number(data.get("id")),
    );
  } finally {
    db.close();
  }
  revalidatePath("/[locale]/admin/tips", "page");
}

export default async function TipsPage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  const db = feedbackDb();
  let tips: Tip[];
  try {
    tips = db.prepare("SELECT * FROM tips ORDER BY status = 'verwerkt', id DESC").all() as Tip[];
  } finally {
    db.close();
  }

  return (
    <div className="h-full overflow-y-auto bg-bp-blue text-bp-ink p-6">
      <AdminBackLink href={`/${locale}/admin/page/${BOOK.adminStartStem}`} label="← Terug" />
      <h1 className="text-bp-amber uppercase font-bold tracking-widest my-4">
        Tips ({tips.filter((tip) => tip.status === "nieuw").length} nieuw)
      </h1>
      {tips.map((tip) => (
        <article
          key={tip.id}
          className={`max-w-2xl border border-bp-amber/30 p-4 mb-3 text-sm ${tip.status === "verwerkt" ? "opacity-50" : ""}`}
        >
          <p className="whitespace-pre-wrap text-bp-ink-bright">{tip.message}</p>
          <p className="text-bp-ink-dim text-xs mt-2 break-all">
            {tip.created_at} UTC · {tip.name || "anoniem"}
            {tip.email && <> · <a href={`mailto:${tip.email}`} className="underline">{tip.email}</a></>}
            {" · "}
            <a href={tip.page} className="text-bp-amber underline">{tip.page}</a>
          </p>
          <form action={setStatus} className="mt-2">
            <input type="hidden" name="id" value={tip.id} />
            <input type="hidden" name="status" value={tip.status === "nieuw" ? "verwerkt" : "nieuw"} />
            <button className="border border-bp-amber/40 text-bp-amber uppercase text-xs font-bold px-3 py-1">
              {tip.status === "nieuw" ? "Verwerkt" : "Terug naar nieuw"}
            </button>
          </form>
        </article>
      ))}
    </div>
  );
}
