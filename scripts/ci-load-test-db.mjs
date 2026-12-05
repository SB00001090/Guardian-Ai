/**
 * Load the SQL the chat tests need into the empty GitHub Actions MySQL service.
 * drizzle/all_migrations.sql has no characters table, so the later ALTER that
 * adds characters.pythonId is not applied here. Chat inserts only need the
 * conversation columns from the current Drizzle schema.
 */
import fs from "node:fs";
import mysql from "mysql2/promise";

const conn = await mysql.createConnection({
  host: "127.0.0.1",
  port: 3306,
  user: "root",
  password: process.env.MYSQL_PWD || "root",
  database: process.env.MYSQL_DATABASE || "monsterai",
  multipleStatements: true,
});

const schema = fs
  .readFileSync("drizzle/all_migrations.sql", "utf8")
  .split("\n")
  .filter((line) => !line.trim().startsWith("-->"))
  .join("\n");
await conn.query(schema);

await conn.query("ALTER TABLE `conversations` ADD COLUMN `characterId` int NULL");
await conn.query(
  "ALTER TABLE `conversations` ADD COLUMN `pythonSessionId` varchar(255) NULL",
);
await conn.query(
  "INSERT INTO users (id, openId, role) VALUES (1, 'test-user-1', 'user')",
);
await conn.end();
console.log("test database schema loaded");
