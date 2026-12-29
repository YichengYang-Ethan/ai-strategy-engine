# 0009 A local web page over the same service

**Choice.** `se web` serves a small HTTP API and a React page from one process, on 127.0.0.1. Each route calls one `Service` method, the same ones the command line uses.

**Why.**

- [FastAPI](https://fastapi.tiangolo.com) writes an OpenAPI description from the Python types. The TypeScript types are generated from it, and a test fails when the saved copy is out of date.
- Each request opens its own store and closes it. The worker is still a separate process, so closing the page or the server doesn't stop a strategy.
- Activating names the version on screen. If a newer draft exists the server refuses, so nobody approves something they haven't read.
- The page asks for new data every 5 seconds, the same pace as the worker. A push channel would not show anything sooner.
- There is no login, so other sites must be kept out. The server checks the [`Host` header](https://www.starlette.io/middleware/#trustedhostmiddleware) and refuses changes where the browser reports another origin in [`Sec-Fetch-Site`](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Sec-Fetch-Site).

**Cost.** It is for one person on one computer. More users need a login, accounts in the database, and a server that isn't the user's laptop. Conversations are kept in the browser and don't follow the user to another one.

**Found by using it.** Two bugs passed the first tests and showed up only with real requests and a real browser: a SQLite connection closed on another thread, and a cleanup function that was really a promise. Both now have a test, and `make acceptance` runs the whole brief through the real server.
