# ❄️ Barf-o-Meter

**Know the snow before you go.** Hazard alerts for *your* trip through snow country in the Indian Himalayas.

> Built for **Winter Hacks** (WeMakeDevs × AWS Builder Center, Bharat Builds Tour).

![Barf-o-Meter screenshot](docs/screenshot.png)

---

## The problem

Every winter, snow shuts mountain roads in Himachal Pradesh and Jammu & Kashmir, and people get trapped:

- Snowfall has closed [over 1,250 roads in Himachal](https://curlytales.com/india/trending/heavy-snowfall-shuts-roads-in-himachal-pradesh-flight-services-disrupted-in-kashmir/amp/) at once.
- [Over 1,000 vehicles were stuck near Manali](https://www.tribuneindia.com/news/himachal/over-1000-vehicles-stuck-amid-heavy-snowfall-in-himachals-manali) and around 700 tourists had to be rescued. Most were in cars not equipped for snow.
- Police [turned back 250 vehicles at Atal Tunnel](https://www.tribuneindia.com/news/himachal/250-tourist-vehicles-sent-back-from-atal-tunnel-after-snow-192950), allowing only 4×4s with permission.
- About [6,000 tourists were evacuated overnight](https://newsonair.gov.in/snowfall-disrupts-normal-life-in-lahaul-spiti-himachal-pradesh) near Atal Tunnel.

Information exists, but it's scattered: weather forecasts, police and PWD notices, news, and word of mouth. Alert apps work at district level. **Nobody answers the traveller's actual question:**

> *"Is my route safe right now, for my vehicle, and if not, when should I leave?"*

That matters most for people who **have to** travel: a Lahaul resident taking a parent to hospital in Kullu, a student going down for exams, a supply driver, a family heading home.

## What Barf-o-Meter does

1. **Enter your trip:** from and to (39 towns on 6 mountain roads in Himachal and J&K), departure time, and one of 8 vehicle types.
   Trips can run in either direction and join roads, e.g. Kullu → Sissu or Jammu → Gulmarg.
2. **It splits the route into ~3 km stretches** and works out *when you'll reach each one*.
3. **For each stretch, at that hour**, it checks:
   - ❄️ **Fresh snow on the road:** forecast snowfall plus freezing level vs road altitude, with thresholds that depend on your vehicle
   - 🧊 **Black ice:** a wet road (melt, rain or near-saturated air) followed by a freeze, worse on shaded stretches
   - 🌫️ **Visibility and whiteout:** low visibility, snow with strong gusts
   - 🏔️ **Avalanche-favourable conditions:** heavy fresh snow or rain on snow, *only on avalanche-prone stretches*
   - 🥶 **Severe cold:** wind chill, in case you get stuck
   - 💨 **Strong crosswinds:** for tall vans, buses, trucks and two-wheelers
   - 📢 **Official advisories:** closures and "4×4 only" orders, which **override the forecast**
   - 📰 **Road news, automatically:** recent headlines about each road are read and placed on the route (closed / 4×4 only / reopened / caution); the newest wins and they expire after 24 hours
   - 🚗 **Traveller reports:** fade with age (half-life 3 hours)
4. **One clear verdict:** 🟢 *Go* · ⏳ *Don't leave at 07:00, leave at 13:00* · ⛔ *Don't go*. It searches the next 24 hours for the earliest safe departure,
   and shows every departure hour as a colour strip, a few plain-language warning cards (what, where, when you're there, what to do), and a packing list.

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
- and the answer depends on your vehicle.

Our approach: advisories and news headlines are converted to km ranges on every road they mention (Amazon Bedrock, with a keyword fallback), so they land in the right place on any trip in either direction. Official notices always win, news is newest-wins and expires after a day, traveller reports lose weight over time, and every hazard says *why* it was raised.

### What we never claim
- ❌ "Predicts avalanches" → ✅ flags **avalanche-favourable conditions** and tells you to follow official warnings.
- ❌ "Guaranteed safe" → ✅ **risk levels**, with the data source shown on every result.
- We don't forecast weather ourselves. We apply well-known physical rules to professional model forecasts ([Open-Meteo](https://open-meteo.com/)).

## Architecture

```mermaid
flowchart LR
  U[Traveller's browser<br/>Amplify Hosting] -->|HTTPS| G[API Gateway<br/>HTTP API]
  G --> L[AWS Lambda<br/>Python risk engine]
  L -->|hourly forecast & history| W[(Open-Meteo)]
  L -->|read advisories| B[Amazon Bedrock]
  L <--> D[(DynamoDB<br/>advisories & reports)]
```

| AWS service | Job |
|---|---|
| **Lambda** | Splits the route, fetches weather, applies the hazard rules, finds the best departure time |
| **API Gateway (HTTP API)** | Public API for the web app |
| **DynamoDB** | Stores official advisories and traveller reports |
| **Amazon Bedrock** | Turns free-text advisories into structured closures on the route |
| **Amplify Hosting** | Hosts the web app |

Planned: **EventBridge** (scheduled re-checks of saved trips) and **SNS** (alerts when your route turns red), plus **Location Service** for routes beyond the built-in one.

## Weather data modes

| Mode | What it uses | When to use |
|---|---|---|
| **Live forecast** | Average of three models (ECMWF, GFS, ICON) via Open-Meteo, including the last 3 days for look-back rules | Real trips |
| **Replay a past day** | Open-Meteo historical archive | Backtesting: replay a day when roads really closed |
| **Sample storm** | A **synthetic** storm built into the code, clearly labelled in the UI | Offline demos and tests |

All weather for the whole route is fetched in **one request** and cached for 20 minutes, to keep within Open-Meteo's free daily limits. Each stretch sends its **road elevation**, so the forecast is for the road, not for the model's average terrain around it.

**Why three models?** In Dec 2026 we compared live results with minimum temperatures that IMD measured (as reported in the news). Open-Meteo's single default model ran 3–8 °C too cold in these valleys (Srinagar −8.4 °C forecast vs about 0 °C measured); the average of ECMWF, GFS and ICON was within about 2 °C. Every weather warning is also checked against each model on its own: a red that only one model supports is shown as a caution and marked **"models disagree"**, instead of a firm red.

## Run it on your laptop (no AWS account needed)

Requires Python 3.10+.

```bash
python scripts/dev_server.py
```

Open http://localhost:8000. Choose **Sample storm** to try it offline, or **Live forecast** for real data and live road news.

Run the tests:

```bash
cd backend && python -m unittest discover -s tests -v
```

## Deploy to AWS

Requires the [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html) and configured AWS credentials.

```bash
sam build
```

```bash
sam deploy --guided
```

- Choose a region (for example `ap-south-1`, Mumbai). For `BedrockModelId`, paste a model or inference-profile ID you have access to in that region, or leave it empty to use the keyword parser.
- Copy the `ApiUrl` output into `frontend/config.js` as `window.BARF_API`.
- Host the `frontend/` folder with **Amplify Hosting** (manual deploy or connect this repo).

## Project structure

```
backend/barf/
  route.py        roads, trips between any two towns (joining roads), ~3 km stretches
  vehicles.py     vehicle types: snow / wind limits, speed, ice handling, tips
  news.py         automatic road status from news headlines (Google News RSS)
  weather.py      Open-Meteo forecast / archive: 3-model average, one batched, cached request
  samples.py      synthetic storm for offline demos
  hazards.py      the hazard rules and thresholds
  advisories.py   advisory parsing (Bedrock + keyword fallback), report fading
  assess.py       arrival times, ratings, best-departure search, warning cards, packing list
  api.py          HTTP API (Lambda handler)
  store.py        DynamoDB on AWS, JSON file locally
  routes/         6 roads with real shape, elevations and tunnels (built by scripts/build_route.py)
backend/tests/    unit tests
frontend/         web app (Leaflet map)
scripts/dev_server.py   local server
scripts/build_route.py  rebuilds a route's road shape (OSRM) and elevations (Open-Meteo)
template.yaml     AWS SAM template
```

## Known limitations (honest list)
- **The road shape is real, the hazard flags are not (yet).** All 6 roads follow OpenStreetMap, with road km and elevations from a 90 m terrain model and tunnels found automatically. Some towns that the highway bypasses (Chenani, Ramban, Anantnag) are placed at the nearest point on the highway. The `shaded` and `avalanche_prone` flags are **demo assumptions**, not official data.
- **Road news is read from headlines, not official feeds.** It can miss a closure or misread a headline, so every item links to its article and expires after 24 hours. Google News may rate-limit busy servers; the app then keeps the last headlines it had.
- **Thresholds are starting points**, to be tuned by backtesting real storm days, not a validated safety standard.
- **Mountain forecasts are coarse.** Model grids are kilometres wide, so valleys can differ. Averaging three models helps, but snowfall still comes from the models' coarse grids rather than the road's own height.
- **No official road-closure API exists**, so official notices are pasted in by hand; news headlines fill the gap automatically.
- Times are treated as **Indian Standard Time**.

## Build plan
- [x] Route → stretches → per-stretch forecast at arrival time
- [x] Hazard rules: snow, black ice, visibility and whiteout, avalanche-favourable conditions, cold
- [x] Verdict with best-departure search
- [x] Advisory inbox (Bedrock + keyword fallback), traveller reports with fading
- [x] Web app with map, verdict card and stretch-by-stretch list
- [x] SAM template (Lambda, HTTP API, DynamoDB, Bedrock permission)
- [x] Real road geometry, distances and road elevations
- [x] 6 roads, any from → to trip, 8 vehicle types
- [x] Automatic road status from news headlines
- [ ] Backtest on a real past storm day
- [ ] Hindi verdicts via Bedrock
- [ ] Saved trips with EventBridge re-checks and SNS alerts

---

*Barf-o-Meter gives risk levels, not guarantees. Always follow official instructions from the police, district administration and Border Roads Organisation.*
