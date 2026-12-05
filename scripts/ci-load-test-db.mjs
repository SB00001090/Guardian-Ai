/**
 * Load the SQL the chat tests need into the empty GitHub Actions MySQL service.
 * Drizzle breakpoint comments are not SQL.
 */
import fs from "node:fs";
import mysql from "mysql2/promise";

const files = ["drizzle/all_migrations.sql", "drizzle/0019_chat_db_integration.sql"];

const conn = await mysql.createConnection({
  host: "127.0.0.1",
  port: 3306,
  user: "root",
  password: process.env.MYSQL_PWD || "root",
  database: process.env.MYSQL_DATABASE || "monsterai",
  multipleStatements: true,
});

for (const file of files) {
  const sql = fs
    .readFileSync(file, "utf8")
    .split("\n")
    .filter((line) => !line.trim().startsWith("-->"))
    .join("\n");
  await conn.query(sql);
}

await conn.query(
  "INSERT INTO users (id, openId, role) VALUES (1, 'test-user-1', 'user')",
);
await conn.end();
console.log("test database schema loaded");
