import { NextResponse } from "next/server";
import { feedbackDb } from "@/lib/feedback";

export const runtime = "nodejs";

const HOUR = 3_600_000;
// Per process, so a restart resets it; enough against someone hammering the form.
const recent = new Map<string, number[]>();

export async function POST(req: Request) {
  const body = await req.json().catch(() => null);
  const field = (key: string) => (typeof body?.[key] === "string" ? body[key].trim() : "");
  // Honeypot: people never see this field. Answer as if it worked.
  if (field("website")) return NextResponse.json({ ok: true });

  const message = field("message");
  const name = field("name");
  const email = field("email");
  if (
    message.length < 3 ||
    message.length > 5000 ||
    name.length > 120 ||
    email.length > 200 ||
    (email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email))
  ) {
    return NextResponse.json({ error: "invalid" }, { status: 400 });
  }

  // Caddy appends the real client address last.
  const ip = req.headers.get("x-forwarded-for")?.split(",").pop()?.trim() ?? "local";
  const times = (recent.get(ip) ?? []).filter((t) => t > Date.now() - HOUR);
  if (times.length >= 5) return NextResponse.json({ error: "rate" }, { status: 429 });
  recent.set(ip, [...times, Date.now()]);

  // Only a path on this site: the admin page renders it as a link.
  const page = field("page").slice(0, 500);
  const db = feedbackDb();
  try {
    db.prepare("INSERT INTO tips (page, message, name, email) VALUES (?, ?, ?, ?)").run(
      /^\/(?![\/\\])/.test(page) ? page : "/",
      message,
      name,
      email,
    );
  } finally {
    db.close();
  }
  return NextResponse.json({ ok: true });
}
