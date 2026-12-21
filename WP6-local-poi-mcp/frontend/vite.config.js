import { execFile, spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { defineConfig } from "vite";

const runFile = promisify(execFile);
const codebase = fileURLToPath(new URL("../codebase/", import.meta.url));
const bridge = fileURLToPath(new URL("./bridge.py", import.meta.url));
const routes = {
  "/api/state": { method: "GET", operation: "state" },
  "/api/ingest": { method: "POST", operation: "ingest", parameter: "fixture" },
  "/api/search": { method: "GET", operation: "search", parameter: "q" },
  "/api/table": { method: "GET", operation: "table", parameter: "name" },
};

function streamIngest(args, options, response, logger) {
  response.writeHead(200, {
    "Content-Type": "application/x-ndjson; charset=utf-8",
    "Cache-Control": "no-store",
  });
  response.flushHeaders();
  const { timeout, ...spawnOptions } = options;
  const child = spawn("uv", args, spawnOptions);
  // spawn does not honour execFile's timeout option.
  const timer = setTimeout(() => {
    logger.error("WP6 demo ingestion exceeded its time limit.");
    child.kill();
  }, timeout);
  child.stdout.pipe(response, { end: false });
  child.stderr.on("data", (chunk) => logger.error(chunk.toString()));
  child.on("error", (error) => logger.error(error.message));
  response.on("close", () => child.stdout.resume());
  child.on("close", (code) => {
    clearTimeout(timer);
    if (response.destroyed) return;
    const error = {
      stage: "error",
      message:
        "WP6 stopped streaming. Check the terminal and run the batch again to recover its receipt.",
    };
    response.end(code === 0 ? undefined : "\n" + JSON.stringify(error) + "\n");
  });
}

function demoApi() {
  function setup(server) {
    server.middlewares.use(async (request, response, next) => {
      const url = new URL(request.url, "http://localhost");
      const route = Object.hasOwn(routes, url.pathname)
        ? routes[url.pathname]
        : null;
      if (!route) return next();

      function send(status, payload) {
        response.writeHead(status, {
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "no-store",
        });
        response.end(JSON.stringify(payload));
      }

      if (request.method !== route.method) {
        response.setHeader("Allow", route.method);
        return send(405, { message: "Method not allowed." });
      }
      if (route.method === "POST" && request.headers["x-wp6-demo"] !== "1") {
        return send(403, {
          message: "Open the local demo to ingest a fixture.",
        });
      }

      const value = route.parameter
        ? (url.searchParams.get(route.parameter) ?? "")
        : "";
      if (value.length > 300 || value.includes("\0")) {
        return send(400, {
          message: "Use 300 characters or fewer for this input.",
        });
      }
      const args = [
        "run",
        "--no-sync",
        "python",
        bridge,
        route.operation,
        value,
      ];
      const options = { cwd: codebase, timeout: 30_000, windowsHide: true };
      if (route.operation === "ingest") {
        return streamIngest(args, options, response, server.config.logger);
      }
      try {
        const { stdout } = await runFile("uv", args, {
          ...options,
          maxBuffer: 2 * 1024 * 1024,
        });
        const payload = JSON.parse(stdout);
        send(payload.error ? 400 : 200, payload);
      } catch (error) {
        server.config.logger.error(error.stderr || error.message);
        send(500, {
          message:
            "WP6 could not complete the request. Check the terminal running the demo.",
        });
      }
    });
  }

  return {
    name: "wp6-demo-api",
    configureServer: setup,
    configurePreviewServer: setup,
  };
}

export default defineConfig({
  plugins: [demoApi()],
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
  preview: { host: "127.0.0.1", port: 4173, strictPort: true },
});
