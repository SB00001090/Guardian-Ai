/** TLS for mysql2. Local CI MySQL has no trusted certificate. Remote hosts keep SSL. */
export function mysqlSslOption(hostname: string): Record<string, never> | undefined {
  const host = hostname.replace(/^\[|\]$/g, "").toLowerCase();
  if (host === "localhost" || host === "127.0.0.1" || host === "::1") {
    return undefined;
  }
  return {};
}
