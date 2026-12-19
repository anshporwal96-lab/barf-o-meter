# ❄️ Barf-o-Meter

[![tests](https://github.com/anshporwal96-lab/barf-o-meter/actions/workflows/tests.yml/badge.svg)](https://github.com/anshporwal96-lab/barf-o-meter/actions/workflows/tests.yml) [![MIT licence](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

*"Barf" is Hindi for snow (बर्फ).*

**Save your trip once. We'll watch the road.** Barf-o-Meter keeps checking snow, ice and closures on *your* road through the Indian Himalayas, and tells you only when your plan needs to change.

> Built for **Winter Hacks** (WeMakeDevs × AWS Builder Center, Bharat Builds Tour).
>
> **🌐 Try it live: https://main.d29asnbav94r7h.amplifyapp.com** (runs on AWS Lambda, API Gateway, DynamoDB, EventBridge and Amplify in Mumbai)
>
> **Team:** [anshporwal96-lab](https://github.com/anshporwal96-lab) and [srishtivma](https://github.com/srishtivma).

### 60-second tour for judges
1. Open the **[live site](https://main.d29asnbav94r7h.amplifyapp.com)** and tap **Manali → Keylong** under *Replay a real storm*. You get the real weather of 5 Dec 2026, when the Atal Tunnel road shut, and the answer *Don't go*, with the red stretches on the map and safer places nearby.
2. Tap **Back to the live forecast**, pick any two of 152 towns (type to search) and a vehicle, and tap **Check it once** for today's answer from three weather models.
3. Tap **Watch this trip**. A timer on AWS re-checks it every 30 minutes and messages you only when the plan should change.
4. Scroll to **Storm night demo** to see a night of forecasts and headlines turn into four messages.
5. Read **How accurate is it?** below for the three-winter check, and **Known limitations** for what it can't do yet.

![Barf-o-Meter replaying the real snowstorm that shut the Jammu–Srinagar highway on 23 January 2026: "Don't go", where to wait, the other road and the red stretches on the map](docs/screenshots/2-storm-verdict.jpg)

**No snow today?** Open the live site and tap **Replay a real storm** at the top: Manali → Keylong on 5 Dec 2026 (Atal Tunnel shut, 800 vehicles rescued) or Jammu → Srinagar on 23 Jan 2026 (highway shut, 3,000 vehicles stranded). It checks that day's real weather and shows what Barf-o-Meter would have told you.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/1-plan-a-trip.jpg" alt="Planning a trip: from, to, time and vehicle, with the two real-storm buttons"><br><sub><b>Plan a trip</b> between any of 152 towns, pick your vehicle, or replay a real storm.</sub></td>
<td width="50%"><img src="docs/screenshots/3-when-and-what.jpg" alt="When to leave strip, warnings with times and places, and the road's height profile"><br><sub><b>When to leave and what to watch for:</b> every warning says where and at what time you'd meet it.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/4-alerts-while-you-sleep.jpg" alt="Storm demo: a night of forecasts and headlines turning into four phone messages"><br><sub><b>Messages while you sleep:</b> 20 checks overnight, 4 messages, and you never open the app.</sub></td>
<td width="50%"><img src="docs/screenshots/5-on-a-phone.jpg" alt="On a phone: the verdict and the Safer options card"><br><sub><b>On a phone:</b> the verdict, where to wait and safer places to go instead.</sub></td>
</tr>
</table>

---

## The problem

Every winter, snow shuts mountain roads across North India (Himachal, Jammu & Kashmir, Ladakh, Uttarakhand) and fog blinds the highways that lead to them, and people get trapped:

- Snowfall has closed [over 1,250 roads in Himachal](https://curlytales.com/india/trending/heavy-snowfall-shuts-roads-in-himachal-pradesh-flight-services-disrupted-in-kashmir/amp/) at once.
- [Over 1,000 vehicles were stuck near Manali](https://www.tribuneindia.com/news/himachal/over-1000-vehicles-stuck-amid-heavy-snowfall-in-himachals-manali) and around 700 tourists had to be rescued. Most were in cars not equipped for snow.
- Police [turned back 250 vehicles at Atal Tunnel](https://www.tribuneindia.com/news/himachal/250-tourist-vehicles-sent-back-from-atal-tunnel-after-snow-192950), allowing only 4×4s with permission.
- About [6,000 tourists were evacuated overnight](https://newsonair.gov.in/snowfall-disrupts-normal-life-in-lahaul-spiti-himachal-pradesh) near Atal Tunnel.

Information exists, but it's scattered: weather forecasts, police and PWD notices, news, and word of mouth. Alert apps work at district level. And conditions change overnight: a road that looked fine when you planned the trip is closed by morning. **Nobody keeps answering the traveller's actual question:**

> *"Is my route still safe, for my vehicle, at the time I'm leaving? And if not, when should I leave instead?"*

A search engine or a chatbot can answer that once, when you ask. Barf-o-Meter keeps asking for you.

That matters most for people who **have to** travel: a Lahaul resident taking a parent to hospital in Kullu, a student going down for exams, a supply driver, a family heading home.

## What Barf-o-Meter does

1. **Save your trip once:** from and to (152 towns on 32 winter roads across North India: Delhi, Punjab and Haryana, Himachal, Jammu & Kashmir, Ladakh and Uttarakhand), departure time (up to 5 days ahead), and one of 8 vehicle types.
   Trips can run in either direction and join roads, e.g. Delhi → Manali, Chandigarh → Kaza or Delhi → Auli. Plains highways are timed at highway speed, mountain roads at winter mountain speed.
2. **We keep checking, every 30 minutes.** The route is split into ~3 km stretches, and for each one, *at the hour you'll reach it*, we check:
   - ❄️ **Fresh snow on the road:** forecast snowfall plus freezing level vs road altitude, with thresholds that depend on your vehicle
   - 🧊 **Black ice:** a wet road (melt, rain or near-saturated air) followed by a freeze, worse on shaded stretches
   - 🌫️ **Fog, visibility and whiteout:** fog when at least two of the three models show calm, nearly saturated air between evening and late morning (GFS alone forecasts visibility, and its dew point runs too dry over the plains, so averaging would hide the fog); low visibility; snow with strong gusts
   - 🏔️ **Avalanche-favourable conditions:** heavy fresh snow or rain on snow, *only on stretches we mark as avalanche-prone* (our own estimate for now, and the app says so on screen)
   - 🥶 **Severe cold:** wind chill, in case you get stuck
   - 💨 **Strong crosswinds:** for tall vans, buses, trucks and two-wheelers
   - 📢 **Official advisories:** closures and "4×4 only" orders, which **override the forecast**. Only the team can add or remove them (an admin key, on the page at `#admin`), so nobody can "close" a road for everyone
   - 📰 **Road news, automatically:** recent headlines about each road are read and placed on the route (closed / 4×4 only / reopened / caution); the newest wins and they expire after 24 hours
   - 🚗 **Traveller reports:** fade with age (half-life 3 hours), used when you leave within 6 hours. One "blocked" report only warns; the stretch turns red when a second browser reports the same place within 3 hours. Each browser can send 3 reports an hour, and DynamoDB deletes reports after 12 hours

   - 🚫 **Passes shut every winter:** Zojila, Baralacha La and Tanglang La (Manali-Leh), Pir Ki Gali (Mughal Road) and the road to Badrinath are treated as closed in their usual winter months. A recent headline that the pass has reopened beats the usual dates, and a closure in the news counts even outside them
   - 🌙 **Overnight stops:** a trip of more than 14 hours of driving is split into days of at most 11 hours, with a night at the last town (or summer tent camp) in reach. Every stretch after it is checked for the next day, when you'd really be there

   We also look at every departure time from 12 hours before to 24 hours after yours, so we always know the nearest safe time.

   **Safer options, your choice.** When the road is blocked or risky, the page offers four kinds of help, and you pick which ones you want to see:
   - 🛣️ **Other roads to the same place**, each checked like a normal trip: NH-44 shut → Mughal Road (or why it's shut too); Jalori Pass snowed in → via Mandi
   - ⏰ **Safer times** to leave on your road
   - 🏔️ **Nearby places that are safer today**: Sonamarg snowed in → Gulmarg
   - 🏨 **Where to wait**: the last town with hotels, food and fuel before the first red stretch
3. **You hear from us only when the answer changes.** Each check is compared with what you were last *told*:

| Message | When |
|---|---|
| ⛔ **Road closed** | A closure (or "4×4 only", if you don't have one) is newly reported on your road. Five articles about one closure are one message. |
| 🔴 **Don't leave at 07:00** | Your time was fine and now it isn't. Comes with the new safe time. |
| ⏰ **Safe time moved** | The safe time we gave you no longer works. Here's the next one. |
| ⏰ **Leave by 11:00** | Your time still works, but the safe window is closing soon after it. |
| 🟢 **07:00 is safe again** / **Safe to leave from 13:00** | Things improved, *and stayed improved for an hour*. |
| 🔔 **Final check** | About an hour before you leave: still safe, and what to take care with. |
| 🚗 **Ahead of you** | You're on the road and something new and dangerous is in front of you. |
| 👁️ **We can't check your road** | Checks have failed for 3 hours. Silence must never look like "safe". |

Rules that keep it trustworthy:
- **Bad news is sent at once; good news only after it has held for an hour**, so a forecast wobbling around a threshold doesn't send you back and forth.
- **A closure can't "disappear" because the news service is down.** And if no one has reported a closure for 24 hours, we say exactly that ("call 112 to confirm"), never "reopened".
- **Hours with no forecast are not called safe.**
- A **new official notice makes every watched trip due at once**, so nobody waits half an hour to hear about a closure.

Every trip card shows the current answer, the road as a coloured strip, when it was last checked, and every message, with a one-tap **Switch to 13:00**.

### Replay a real storm
Two buttons at the top of the planner replay days when roads really closed, with that day's real weather (Open-Meteo archive) and no news, so the verdict comes from the forecast alone: **Manali → Keylong, 5 Dec 2026** gives *Don't go* (fresh snow and avalanche-prone slopes before the Atal Tunnel) and offers Solang Nala instead; **Jammu → Srinagar, 23 Jan 2026** gives *Don't go* (whiteout, road likely closed) and says to wait at Udhampur.

### Try the storm demo
No storm in the forecast today? The page also has a **storm demo**: you save Manali → Keylong for 10:00 and go to bed, and in under a minute you watch a night of changing forecasts and headlines arrive as messages on a phone. The weather and headlines are made up and labelled so; the alert logic is exactly the code that runs for real trips. It takes 20 checks and sends 4 messages: *Leave by 11:00 → Don't leave at 10:00 → Road closed → Safe to leave from 13:00*.

### Vehicle types
The same road means different risks for different vehicles. Each type has its own fresh-snow and crosswind limits, mountain speed (which changes *when* you reach each stretch), and rules:

| Vehicle | Main differences |
|---|---|
| 🏍️ Motorbike / scooter | Any snow or ice is dangerous; cold is felt at riding speed; crosswinds |
| 🚗 Hatchback · 🚘 Sedan | Low clearance, 2WD: low fresh-snow limits; stopped by "4×4 only" orders |
| 🚙 SUV (2WD) | More clearance, still 2WD on ice and still stopped by "4×4 only" orders |
| 🛻 4×4 / AWD | Higher snow limits, allowed through "4×4 only" (police may still ask for chains); brakes no better on ice |
| ⛓️ 4×4 with chains | Highest limits; chains ease black ice |
| 🚐 Tempo Traveller · 🚌 Bus / truck | Tall: crosswinds; heavy vehicles: ice always dangerous on gradients |

### The hard part
Deciding **which warnings actually apply to your route and time**, when:
- official advisories are free text ("closed beyond Solang Nala") and must become real road stretches,
- updates lag by hours and traveller reports contradict each other,
- the answer depends on your vehicle,
- and a message that cries wolf gets ignored, while one that comes too late is useless.

Our approach: advisories and news headlines are converted to km ranges on every road they mention (by a keyword reader, or Amazon Bedrock when it is switched on), so they land in the right place on any trip in either direction. Official notices always win, news is newest-wins and expires after a day, traveller reports lose weight over time, and every hazard says *why* it was raised. On top of that, each watched trip remembers what you were told, so we can tell a real change from noise.

### What we never claim
- ❌ "Predicts avalanches" → ✅ flags **avalanche-favourable conditions** and tells you to follow official warnings.
- ❌ "Guaranteed safe" → ✅ **risk levels**, with the data source shown on every result.
- We don't forecast weather ourselves. We apply well-known physical rules to professional model forecasts ([Open-Meteo](https://open-meteo.com/)).

## Architecture

```mermaid
flowchart LR
  U[Traveller's browser<br/>Amplify Hosting] -->|HTTPS, rate-limited| G[API Gateway<br/>HTTP API]
  G --> L[AWS Lambda<br/>API, risk engine,<br/>safer options]
  E[EventBridge<br/>every 5 min] --> C[AWS Lambda<br/>trip checker]
  L & C -->|3-model hourly forecast| W[(Open-Meteo)]
  L & C -->|road headlines| N[(Google News RSS)]
  L -.->|optional: read notices| B[Amazon Bedrock]
  L & C <--> D[(DynamoDB<br/>trips, advisories, reports,<br/>shared forecast cache)]
  C -->|alerts| T[Telegram Bot API]
  T -->|/start, /stop| C
```

| AWS service | Job |
|---|---|
| **Lambda** (API) | Saves trips, splits routes, applies the hazard rules, finds the best departure time |
| **Lambda** (checker) + **EventBridge** | Every 5 minutes, re-checks each trip that is due (every 30 minutes, or at once after a new official notice), records any message and sends it to Telegram |
| **API Gateway (HTTP API)** | Public API for the web app, rate-limited (10 requests a second in all, 2 a second for route checks) so bots can't run up the bill |
| **DynamoDB** | Watched trips with their messages, official advisories and traveller reports, plus a forecast cache every Lambda server shares, so a rush of visitors fetches each forecast once. Items delete themselves (TTL): forecasts after 6 hours, reports after 12, notices a day after they end |
| **Amazon Bedrock** *(optional, off in the live demo)* | Turns free-text official notices into structured closures on the route. Set `BedrockModelId` to switch it on; until then a keyword reader does the job, and it is also the fallback if Bedrock fails. Our new AWS account isn't cleared for Bedrock yet, so the live demo uses the keyword reader. |
| **Amplify Hosting** | Hosts the web app |

Planned: **SMS (SNS)** for people without Telegram, plus **Location Service** for routes beyond the built-in ones.

Each browser gets a random id (sent as the `x-watcher` header) so people only see and change their own trips. It isn't an account and isn't linked to who you are.

## One-off checks and weather data

Not ready to save a trip? **Check it once** gives the same stretch-by-stretch answer without watching.

| Mode | What it uses | When to use |
|---|---|---|
| **Live forecast** | Average of three models (ECMWF, GFS, ICON) via Open-Meteo, including the last 3 days for look-back rules | Watched trips and one-off checks |
| **Past day** | Open-Meteo historical archive | Backtesting: replay a day when roads really closed (e.g. 23 Dec 2024, Solang–Atal Tunnel) |
| **Storm demo** | A **synthetic** storm built into the code, clearly labelled in the UI | Offline demos and tests |

All weather for a route is fetched in **one request**, and trips on the same road share it for 50 minutes (forecast models update about hourly), to stay within Open-Meteo's free daily limits. Each stretch sends its **road elevation**, so the forecast is for the road, not for the model's average terrain around it.

**Why three models?** In Dec 2026 we compared live results with minimum temperatures that IMD measured (as reported in the news). Open-Meteo's single default model ran 3–8 °C too cold in these valleys (Srinagar −8.4 °C forecast vs about 0 °C measured); the average of ECMWF, GFS and ICON was within about 2 °C. Every weather warning is also checked against each model on its own: a red that only one model supports is shown as a caution and marked **"models disagree"**, instead of a firm red.

## How accurate is it? (checked over three winters)

We replayed the app over winters 2024-25, 2025-26 and December 2026 (all three models are archived from 2024):
archived forecasts from Open-Meteo, IMD station readings (via OGIMET) and road headlines (Google News).
The scripts are in `scripts/backtest/`; anyone can re-run them.

| What | Before the fixes | Now |
|---|---|---|
| Overnight low, forecast a day ahead, Dec 2026 (144 station-days) | off by 2.4 °C on average | **1.7 °C** |
| Days a station reported snow that the app saw coming (62 days) | 42 | **47** (false alarms 7 → 13) |
| Days the news reported one of our roads closed (16) | 8 red, 3 caution, **5 shown clear** | **13 red, 2 caution, 1 clear** |
| Quiet days (no road news) with red at 08:00, all roads | 7% | 8% |

What changed, and why:

- **Per-town temperature corrections.** Every model was 4-6 °C too cold at Shimla and 4 °C too warm at night in Bhuntar's valley, the same way in both past winters. `backend/barf/calibration.json` holds each model's error at 6 stations; roads within 25 km and about the station's height are corrected (`scripts/backtest/calibrate.py` relearns it).
- **Wet snow counts as snow.** On 28 Dec 2024 Srinagar got 20 mm of snow that the models called rain at 1-2 °C. Rain on a road at 1 °C or colder now counts as snow.
- **"May still be snowed in".** The Jammu-Srinagar highway stayed shut 24-26 Jan 2026 after the snow had stopped. Ten cm or more of snow in the last 3 days is now a caution; 30 cm in 2 days is red for 2WD vehicles.
- **"Road likely closed" on NH-44.** The traffic police shut the Jammu-Srinagar highway to every vehicle after much less snow than other roads need: 10 cm in a day, 15 cm in two, 30 cm in three while it is cleared, or 60 mm of rain (landslides). That rule, kept in `routes/jammu-srinagar.json`, turned 3 of its closure days from caution to red and flagged none of its 165 quiet days.
- **The news reader is stricter.** 18 of 34 "closed" days were wrong: a gondola, ziplines, paragliding, a village closed for rituals, Rohtang Pass (the tunnel bypasses it), and the Srinagar-Leh highway, which closes at Zojila, beyond Sonamarg. Those are now ignored, or shown as "Highway closed further along" instead of closing our road. Travel guides and listicles ("best places to see snowfall") are skipped too.

Still weak: Manali → Keylong is red at 08:00 on about a third of quiet winter days, nearly all for black ice high up in Lahaul, where no station's readings are public to correct the forecast (the app nearly always finds a safe time later that morning). Snow and road numbers use each model's latest forecast for the hour, the best case; temperatures use the forecast made the day before.

## Run it on your laptop (no AWS account needed)

Requires Python 3.10+.

```bash
python scripts/dev_server.py
```

Open http://localhost:8000. Save a trip to have it watched, or play the **storm demo** (works offline).

The server checks watched trips in the background **only while it is running**. Trips are saved in `.data/store.json`. With the page open, new messages pop up on the page, and as browser notifications if you allow them. To get them on your phone, set up Telegram (below).

Run the tests:

```bash
cd backend && python -m unittest discover -s tests -v
```

## Telegram: messages on your phone

Messages go to Telegram as well as the page, so they reach you with the page closed. No public web address is needed: the server asks Telegram for new messages to the bot, so it works the same on a laptop and on AWS.

**1. Make a bot (once).** In Telegram, open **@BotFather**, send `/newbot`, and pick a name and a username ending in `bot`. BotFather replies with a token.

**2. Give the server the token.** Locally, copy `.env.example` to `.env` (git ignores it) and put the token after `TELEGRAM_BOT_TOKEN=`. Then restart `scripts/dev_server.py`; it prints `Telegram: on`. On AWS, enter it as the `TelegramBotToken` parameter in `sam deploy --guided`.

**3. Connect.** Save a trip, then tap **Connect Telegram** on the page. Scan the QR code with your phone (or open the link) and press **Start**. The page says "Telegram connected" within a few seconds. **Send a test** checks it.

In the chat, `/status` lists your watched trips and `/stop` disconnects (so does **Disconnect** on the page, or blocking the bot). The storm demo can send its 4 messages to your chat too, each labelled as made-up weather.

How it behaves:
- Each message is sent once. If Telegram is down, it is retried on every check for up to 3 hours.
- You only get messages from after you connected, never a backlog.
- The "we're watching" and "switched trip" notes stay on the page. Everything else goes to Telegram.
- Connect links work once and expire after 15 minutes. Group chats are ignored.
- Set `APP_URL` (in `.env`, or as a Lambda environment variable) to add an "Open Barf-o-Meter" link under each message.

Good to know:
- **One bot per running copy.** If the same token runs on your laptop and on AWS (or has a webhook set), Telegram only lets one of them read messages. The page then shows a warning. Make a second bot for testing.
- **What's stored:** your Telegram chat id and first name, next to your browser id. Disconnecting deletes them.
- **The token on AWS** is a NoEcho parameter, but Lambda shows environment variables to anyone with console access to the function. For a shared account, put it in Secrets Manager instead.
- The tests use a fake bot, so they never call Telegram: `backend/tests/test_telegram.py`.

## Deploy to AWS

One CloudFormation stack (`template.yaml`) creates everything the backend needs, billed per use; a hackathon demo stays within the free tier:

- a **DynamoDB** table for watched trips, advisories, reports and Telegram links,
- **Lambda** `ApiFunction` behind an **API Gateway** HTTP API, for the page,
- **Lambda** `WatchFunction`, run by **EventBridge** every 5 minutes, which checks watched trips and sends alerts.

The page itself goes on **Amplify Hosting**.

**1. Tools (once).** Install the AWS CLI v2 and the AWS SAM CLI. On Windows:

```powershell
winget install -e --id Amazon.AWSCLI
```

```powershell
winget install -e --id Amazon.SAM-CLI
```

**2. Sign in (once).** In the AWS console, create an IAM user for deploying (not the root account) with an access key, then run `aws configure` and enter the key, its secret and the region `ap-south-1` (Mumbai, closest to the roads).

**3. Deploy the backend.** The backend uses only Python's standard library (and boto3, which Lambda already has), so there is nothing to build and no Docker needed: `sam deploy` zips `backend/` as it is.

```powershell
sam deploy --guided
```

- Stack name `barf-o-meter`, region `ap-south-1`.
- `TelegramBotToken`: your bot's token, or leave it empty to turn Telegram off. `BedrockModelId`: a model or inference-profile ID enabled in that region, or empty to use the keyword parser.
- `AdminKey`: a long random secret. Adding or removing an official notice needs it (open the page with `#admin` at the end of the address). Left empty, nobody can add notices on AWS.
- `SiteOrigin`: your Amplify address; only that page may call the API from a browser.
- Answer **y** to letting SAM create IAM roles, **y** to "may not have authorization defined" (the API is public, like the page), and **y** to saving the answers. Later deploys are just `sam deploy`.
- Copy the `ApiUrl` it prints at the end.

**4. Put the page online.** Zip the page with your API address, then in the Amplify console choose *Create new app → Deploy without Git* and drop the zip in:

```powershell
python scripts/package_frontend.py https://YOUR-API-ID.execute-api.ap-south-1.amazonaws.com
```

It writes `dist/barf-o-meter-web.zip` and leaves `frontend/config.js` alone, so the local server keeps working.

**To remove everything:** `sam delete`, and delete the app in Amplify.

## Project structure

```
backend/barf/
  route.py        roads, trips between any two towns (joining roads), ~3 km stretches
  vehicles.py     vehicle types: snow / wind limits, speed, ice handling, tips
  news.py         automatic road status from news headlines (Google News RSS)
  weather.py      Open-Meteo forecast / archive: 3-model average, one batched request, cached per point and shared via DynamoDB
  samples.py      synthetic storm for offline demos
  hazards.py      the hazard rules and thresholds
  advisories.py   advisory parsing (Bedrock + keyword fallback), report fading
  assess.py       arrival times, ratings, best-departure search, warning cards, packing list
  watch.py        watched trips: what changed since you were told, and whether it's worth a message
  demo.py         the storm demo: made-up forecasts and headlines through the real alert logic
  telegram.py     Telegram: connecting a chat, answering /status and /stop, sending each alert once
  api.py          HTTP API (Lambda handler) and the timer entry point for the trip checker
  store.py        DynamoDB on AWS, JSON file locally
  routes/         32 roads with real shape, elevations and tunnels (built by scripts/build_route.py)
  towns.json      holiday spots (for "nearby places") and towns with hotels and fuel (for "where to wait")
  alternatives.py safer options: other roads, nearby places, where to wait
  calibration.json  each weather model's past temperature error at 6 stations (from scripts/backtest/)
backend/tests/    unit tests (test_watch.py: the alert rules; test_telegram.py: Telegram with a fake bot)
frontend/         web app (Leaflet map)
scripts/dev_server.py   local server, which also checks watched trips in the background
scripts/build_route.py  rebuilds a route's road shape (OSRM) and elevations (Open-Meteo)
scripts/package_frontend.py  zips the page for Amplify Hosting, pointed at your API
scripts/backtest/       three-winter check: download stations, forecasts and news; learn corrections; score
template.yaml     AWS SAM template
```

## Known limitations (honest list)
- **Only the first 6 roads were checked against past winters.** The other roads use the same rules, but their accuracy hasn't been measured, and their temperatures aren't corrected against nearby stations yet.
- **Winter-pass dates are typical, not announced.** Zojila, Manali-Leh, Mughal Road and Badrinath open and close on dates the authorities set each year. We use the usual months, and news of a closure or a reopening overrides them, but only when a headline reports it.
- **Drive times are typical winter times per road** (for example Jammu → Srinagar about 6 h 40 min), not live traffic. Trips follow the quickest road, so Shimla → Manali goes via Mandi, not over the Jalori Pass.
- **Phone messages need Telegram.** Without it, messages only show on the web page (a pop-up and, if allowed, a browser notification). SMS is not built yet.
- **Run locally, trips are only watched while the server is running** (and the laptop is awake). The page warns when a trip hasn't been checked for 90 minutes. Deployed to AWS, the checker runs around the clock.
- **No accounts.** Your trips are tied to a random id in this browser: clear the browser's storage and you lose them.
- **Free weather limits:** Open-Meteo's free tier is for non-commercial use and allows about 600 calls a minute and 10,000 a day, where every point of a request counts. To stay inside it, forecasts are fetched on an ~11 km grid in 300 m height bands (the models' own grids are 11-25 km), with each stretch's temperature corrected for its own height; the full 8 days are fetched once and reused for 90 minutes; and on AWS every server shares them through DynamoDB. If the service is still busy, the app shows the last forecast it has (up to 6 hours old) and says so, rather than nothing. A public launch would need Open-Meteo's paid plan.
- **The road shape is real, the hazard flags are not (yet).** All 32 roads follow OpenStreetMap, with road km and elevations from a terrain model (Copernicus 90 m for the first 6, NASA SRTM 30 m for the rest) and tunnels found automatically. Some towns that the highway bypasses (Chenani, Ramban, Anantnag) are placed at the nearest point on the highway. The `shaded` and `avalanche_prone` flags are **our own estimates**, not official data, and the app says so whenever it warns about avalanche conditions.
- **Road news is read from headlines, not official feeds.** It can miss a closure or misread a headline, so every item links to its article and expires after 24 hours. Google News may rate-limit busy servers; the app then keeps the last headlines it had.
- **Thresholds are starting points**, checked against three winters (see *How accurate is it?*), not a validated safety standard.
- **Mountain forecasts are coarse.** Model grids are kilometres wide, so valleys can differ. Averaging three models helps, but snowfall still comes from the models' coarse grids rather than the road's own height.
- **No official road-closure API exists**, so official notices are pasted in by hand by the team; news headlines fill the gap automatically.
- **One shared request limit.** API Gateway limits all visitors together (10 requests a second), so one busy bot could slow everyone down. A per-visitor limit needs CloudFront with AWS WAF in front, which costs extra.
- **The checker runs one trip at a time** for up to 4 minutes every 5 minutes, which is enough for hundreds of trips, not thousands. Beyond that it would hand trips to SQS for parallel workers.
- Times are treated as **Indian Standard Time**.

## Build plan
- [x] Route → stretches → per-stretch forecast at arrival time
- [x] Hazard rules: snow, black ice, visibility and whiteout, avalanche-favourable conditions, cold
- [x] Verdict with best-departure search
- [x] Advisory inbox (Bedrock + keyword fallback), traveller reports with fading
- [x] Web app with map, verdict card and stretch-by-stretch list
- [x] SAM template (Lambda, HTTP API, DynamoDB, Bedrock permission)
- [x] Real road geometry, distances and road elevations
- [x] 32 roads across North India, any from → to trip, 8 vehicle types
- [x] Safer options: other roads, safer times, nearby places, where to wait
- [x] Passes shut every winter (Zojila, Manali-Leh, Mughal Road, Badrinath)
- [x] Automatic road status from news headlines
- [x] Saved trips, re-checked every 30 minutes (EventBridge on AWS, a background thread locally)
- [x] Messages only when the answer changes: bad news at once, good news once it holds
- [x] Storm demo through the real alert logic
- [x] Messages to your phone on Telegram
- [ ] SMS for people without Telegram
- [ ] Backtest on more real past storm days
- [ ] Hindi messages via Bedrock

---

*Barf-o-Meter gives risk levels, not guarantees. Always follow official instructions from the police, district administration and Border Roads Organisation.*
