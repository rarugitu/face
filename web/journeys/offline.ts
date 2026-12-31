import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { test as base, expect } from "@playwright/test";
import { IAM } from "./iam";

/**
 * Use this `test` in every journey. It fails when a page tries to load anything from outside the
 * app and the stand-in for iam, and names it.
 *
 * All that is not for this computer goes to a proxy that refuses it. That also shows what never
 * becomes a request of the page, such as connecting early to a server for fonts. The requests of the
 * page show the full address, and other ports of this computer.
 */
export const test = base.extend<
  { nothingFromOutside: undefined },
  { outside: { proxy: string; attempts: Set<string> } }
>({
  outside: [
    // Playwright insists on a pattern here, also when nothing is needed.
    // eslint-disable-next-line no-empty-pattern
    async ({}, run) => {
      const attempts = new Set<string>();
      const server = createServer((request, response) => {
        attempts.add(request.url ?? "unknown");
        response.writeHead(403).end();
      });
      server.on("connect", (request, socket) => {
        attempts.add(request.url ?? "unknown");
        socket.end("HTTP/1.1 403 Forbidden\r\n\r\n");
      });
      await new Promise<void>((resolve) => {
        server.listen(0, "127.0.0.1", resolve);
      });
      const { port } = server.address() as AddressInfo;
      await run({ proxy: `http://127.0.0.1:${String(port)}`, attempts });
      server.closeAllConnections();
      server.close();
    },
    { scope: "worker" },
  ],

  proxy: async ({ outside }, run) => {
    await run({ server: outside.proxy, bypass: "127.0.0.1" });
  },

  nothingFromOutside: [
    async ({ outside: { attempts }, context, baseURL }, run) => {
      const own = [baseURL ?? "", IAM].map((address) => new URL(address).host);
      attempts.clear();
      const check = (address: string) => {
        const { protocol, host } = new URL(address);
        // The other kinds, such as data:, hold their content themselves.
        if (/^(http|ws)s?:$/.test(protocol) && !own.includes(host))
          attempts.add(address);
      };
      context.on("request", (request) => {
        check(request.url());
      });
      context.on("page", (page) => {
        page.on("websocket", (socket) => {
          check(socket.url());
        });
      });
      await run(undefined);
      // Neither sees a link that only makes the browser look up a name, and Chromium does not
      // connect early in tests. So the links themselves are checked too.
      for (const page of context.pages())
        for (const address of await page
          .locator("link[href]")
          .evaluateAll((links) =>
            links.map((link) => (link as HTMLLinkElement).href),
          ))
          check(address);
      expect([...attempts], "a page tried to reach something outside").toEqual(
        [],
      );
    },
    { auto: true },
  ],
});
