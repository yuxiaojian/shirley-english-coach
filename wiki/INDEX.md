# Wiki index

Read this first. One line per page: what it covers and when to open it. Add new pages here.

| Page | What it covers | Open it when |
| --- | --- | --- |
| [plan.md](plan.md) | Goal (two profiles since 2026-11-29), requirements evaluated, phases with gates, next steps, open questions | Deciding what to work on next |
| [design.md](design.md) | Product and UX: the two buttons, the card, Say it, Review, Settings, the coach's behavior | Changing anything the learner sees or hears |
| [implementation.md](implementation.md) | POC architecture, endpoints, prompts, the Realtime event flow, logging, testing, models and shutdown dates | Changing code |
| [device.md](device.md) | Pixel 8a choice and purchase, arrival checks, USB testing, kiosk-mode setup for Phase 2, alternatives | Working with the phone |
| [android.md](android.md) | The native kiosk shell (`android/`): WebView, bridge, build, device-owner setup, kiosk exit, removal, return checklist | Working on the Android app, provisioning, or returning the phone |
| [../register/README.md](../register/README.md) | Register practice (laptop): an AI customer orders, the learner rings it up on an on-screen register, the page checks it. Requirements in `register/requirements.md` | Working on the register page or its `register` session kind |
| [hosting.md](hosting.md) | The Heroku backend (`<your-app>`): config vars, device token, deploy, what's kept on the server | Deploying, or changing anything that runs hosted |
| [decisions.md](decisions.md) | Dated decision log: what was chosen, why, what was rejected | Before revisiting a choice; after making one |

## Conventions

- One topic per page. Prefer updating a page to adding a new one.
- Dates are absolute (2026-11-24), not "last week".
- Facts from outside sources (prices, model dates) carry their date, because they go stale.
