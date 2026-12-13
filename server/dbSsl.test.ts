import { describe, expect, it } from "vitest";
import { mysqlSslOption } from "./dbSsl";

describe("mysqlSslOption", () => {
  it("skips TLS for the GitHub Actions MySQL service", () => {
    expect(mysqlSslOption("localhost")).toBeUndefined();
    expect(mysqlSslOption("127.0.0.1")).toBeUndefined();
    expect(mysqlSslOption("::1")).toBeUndefined();
  });

  it("keeps TLS for a remote host", () => {
    expect(mysqlSslOption("db.example.com")).toEqual({});
  });
});
