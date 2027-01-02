# 0016 One container, behind one password

**The problem.** On 2026-12-30 the laptop lost power and nothing was checked for 46 hours. A strategy missed its exit in that time. Starting at login would only fix that one laptop. A persistent strategy belongs on a server.

**One container for page and worker.** They share a SQLite file and a lock, so they have to be on the same machine anyway. `se serve` runs the page and looks at the worker every five seconds. If the page dies, the container ends and the platform starts a new one.

**A password, not accounts.** The page used to accept only requests from the same computer. On a network that check is replaced by one shared password, which every browser can ask for by itself. Real accounts come with a store that knows users, and this project has neither.

**The health check looks at the worker only.** If it also failed when a venue is down, the platform would restart a healthy worker over and over, and each restart clears the recent prices.

**The same model path.** Codex reads `CODEX_API_KEY` by itself, so a server uses the code that the tests and the 324 phrases went through.

**Not tried.** CI has no API key, so no strategy has been written by the model inside the container yet. It hasn't run on a cloud machine for days either.
