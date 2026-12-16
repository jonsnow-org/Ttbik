# Lightning free Studio: backup host for the models

Owner 2026-12-15: everything stays free, and Lightning is a **hosting backup** for our projects (no training notebooks here; training is on Kaggle).

## Why a terminal, not CI
Lightning's lockdown refuses every command sent to a Studio through the CLI or SDK (`Studio command access refused`, 403), and Jobs need credits the free organisation has used up.
The Studio itself starts on a free CPU (4 vCPU / 16 GB) and its **web terminal** works, so the install is pasted there.

## Install (once)
1. Open the Studio in the Lightning site and press Start (free CPU), then open its terminal.
2. Ask the assistant for a one-time code (it is created in the database, valid 20 minutes, single use) and paste:

```bash
HOST_CODE=<code> HOST_MODELS=shampro bash <(curl -fsSL https://raw.githubusercontent.com/jonsnow-org/ttbik/claude/free-services-marketplace-h6rwk2/hosting/lightning-one-studio/install.sh)
```

`HOST_MODELS` may list several (`shampro,media`); the 4B Sham Pro body needs about 6 GB of the 16.

## What it does
`install.sh` calls `hosting/oracle/run.sh install` (same code as Oracle and the GitHub runners): builds the environment, redeems the code for the host's own bearer token, starts the model, and registers its address in the `model-endpoints` branch. The site picks the freshest live host by itself, so Oracle, a GitHub runner and this Studio back each other up with no switch.

## Limits (read before relying on it)
- Not verified end to end yet: the install has never run in a Studio; the first run is the test.
- A free Studio sleeps when idle; keeping it awake is Lightning's rule, not ours.
- Stop: `~/models/ttbik/hosting/oracle/run.sh stop`.
