import Database from "better-sqlite3";
import path from "path";

// Visitor tips live in their own file next to the address-book database: a data
// deploy replaces adresboek.sqlite, and that must not wipe the tips.
// deploy/meld-tips.sh counts the 'nieuw' rows.
export interface Tip {
  id: number;
  created_at: string;
  page: string;
  message: string;
  name: string;
  email: string;
  status: "nieuw" | "verwerkt";
}

export function feedbackDb() {
  const dbPath = process.env.DB_PATH ?? path.resolve(process.cwd(), "data", "adresboek.sqlite");
  const db = new Database(process.env.FEEDBACK_DB_PATH ?? path.join(path.dirname(dbPath), "feedback.sqlite"));
  db.exec(`CREATE TABLE IF NOT EXISTS tips (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    page TEXT NOT NULL,
    message TEXT NOT NULL,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'nieuw'
  )`);
  return db;
}
