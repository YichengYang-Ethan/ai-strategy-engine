# Run it on a server

On a laptop the worker stops with the laptop. On a server it runs all day, comes back after a crash, and is open to more than one computer.

## Start

Needs Docker with Compose. Choose a long password. The model needs an OpenAI API key on a server, because nobody is there to sign in to Codex.

```bash
export SE_PASSWORD="$(openssl rand -hex 16)"
```

```bash
export CODEX_API_KEY="$(cat path/to/your-key-file)"
```

```bash
docker compose up --build --detach
```

Open http://127.0.0.1:8321 on that machine. Any user name works with the password. `echo $SE_PASSWORD` shows it.

On a platform that runs an image for you, set the same two variables, mount a disk at `/data`, run **one copy**, and use `/healthz` as the health check. It listens on `PORT` if the platform sets one.

## What happens when something breaks

| What breaks | What happens |
|---|---|
| The worker dies | It is started again within about five seconds and reads its positions back |
| The page dies | The whole container starts again, worker included |
| The machine restarts | Docker starts the container again. Strategies are on the `/data` disk |
| A venue doesn't answer | One log line. The worker keeps trying, and the health check stays green, because a restart wouldn't help |
| No API key, or the model is down | Chat says so. Strategies that are already running don't use the model and carry on |
| A new version is deployed | The worker finishes its pass, then stops. Prices from the last minutes are lost, so a momentum rule waits for its window to fill |

`make check-image` builds the image and tries the first, the third and the clean stop. CI runs it on every push.

## Before you open it to others

- **Use HTTPS.** The password is sent with every request. Compose only listens on the machine itself, so put a proxy or the platform's HTTPS address in front.
- **Everyone with the password shares one account.** They see and can change the same strategies. Separate users need a store with a user on each row.
- **There is no limit on wrong passwords.** That is why it has to be at least 16 characters. A proxy can add a limit.
- **Paper and demo only.** `se serve` refuses the live account.
- **One copy.** SQLite and the worker's lock work on one machine. Two copies need another store behind `StrategyStore` in `ports.py`.

## Watch it

```bash
curl http://127.0.0.1:8321/healthz
```

`worker` says whether the process is alive. Send an alert if `seconds_since_last_pass` stays above 300, the same limit after which the log tells the user that nothing was checked.

```bash
docker compose logs --follow
```
