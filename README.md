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

1. **Enter your trip:** route, departure time, vehicle (2WD or 4×4).
2. **It splits the route into ~3 km stretches** and works out *when you'll reach each one*.
3. **For each stretch, at that hour**, it checks:
   - ❄️ **Fresh snow on the road:** forecast snowfall plus freezing level vs road altitude, with thresholds that depend on your vehicle
   - 🧊 **Black ice:** a wet road (melt, rain or near-saturated air) followed by a freeze, worse on shaded stretches
   - 🌫️ **Visibility and whiteout:** low visibility, snow with strong gusts
   - 🏔️ **Avalanche-favourable conditions:** heavy fresh snow or rain on snow, *only on avalanche-prone stretches*
   - 🥶 **Severe cold:** wind chill, in case you get stuck
   - 📢 **Official advisories:** closures and "4×4 only" orders, which **override the forecast**
   - 🚗 **Traveller reports:** fade with age (half-life 3 hours)
4. **One clear verdict:** 🟢 *Go* · ⏳ *Don't leave at 07:00, leave at 13:00* · ⛔ *Don't go*. It searches the next 24 hours for the earliest safe departure.

### The hard part
Deciding **which warnings actually apply to your route and time**, when:
- official advisories are free text ("closed beyond Solang Nala") and must become real road stretches,
- updates lag by hours and traveller reports contradict each other,
- and the answer depends on your vehicle.

Our approach: advisories are converted to km ranges on the route (Amazon Bedrock, with a keyword fallback), official information always wins, traveller reports lose weight over time, and every hazard says *why* it was raised.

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

Planned: **EventBridge** (scheduled re-checks of saved trips) and **SNS** (alerts when your route turns red), plus **Location Service** for real road geometry.

## Weather data modes

| Mode | What it uses | When to use |
|---|---|---|
| **Live forecast** | Open-Meteo forecast, including the last 3 days for look-back rules | Real trips |
| **Replay a past day** | Open-Meteo historical archive | Backtesting: replay a day when roads really closed |
| **Sample storm** | A **synthetic** storm built into the code, clearly labelled in the UI | Offline demos and tests |

All weather for the whole route is fetched in **one request** to keep within Open-Meteo's free daily limits.

## Run it on your laptop (no AWS account needed)

Requires Python 3.10+.

```bash
python scripts/dev_server.py
```

Open http://localhost:8000. Choose **Sample storm** to try it offline, or **Live forecast** for real data.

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
  route.py        route → ~3 km stretches
  weather.py      Open-Meteo forecast / archive, one batched request
  samples.py      synthetic storm for offline demos
  hazards.py      the hazard rules and thresholds
  advisories.py   advisory parsing (Bedrock + keyword fallback), report fading
  assess.py       arrival times, ratings, best-departure search
  api.py          HTTP API (Lambda handler)
  store.py        DynamoDB on AWS, JSON file locally
  routes/         route data (Manali → Keylong demo)
backend/tests/    unit tests
frontend/         web app (Leaflet map)
scripts/dev_server.py   local server
template.yaml     AWS SAM template
```

## Known limitations (honest list)
- **Demo route data is approximate.** Waypoint coordinates and distances for Manali → Keylong are rough, and the map draws straight lines between them. The `shaded` and `avalanche_prone` flags are **demo assumptions**, not official data.
- **Thresholds are starting points**, to be tuned by backtesting real storm days, not a validated safety standard.
- **Mountain forecasts are coarse.** Model grids are kilometres wide, so valleys can differ.
- **No official road-closure API exists**, so advisories are pasted in.
- Times are treated as **Indian Standard Time**.

## Build plan
- [x] Route → stretches → per-stretch forecast at arrival time
- [x] Hazard rules: snow, black ice, visibility and whiteout, avalanche-favourable conditions, cold
- [x] Verdict with best-departure search
- [x] Advisory inbox (Bedrock + keyword fallback), traveller reports with fading
- [x] Web app with map, verdict card and stretch-by-stretch list
- [x] SAM template (Lambda, HTTP API, DynamoDB, Bedrock permission)
- [ ] Real road geometry and distances
- [ ] Backtest on a real past storm day
- [ ] Hindi verdicts via Bedrock
- [ ] Saved trips with EventBridge re-checks and SNS alerts

---

*Barf-o-Meter gives risk levels, not guarantees. Always follow official instructions from the police, district administration and Border Roads Organisation.*
