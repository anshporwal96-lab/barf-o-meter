"""Vehicle profiles: the same road and weather mean different risks for different vehicles.

Every number here is a starting point to tune by backtesting, not a validated safety standard.
  speed_kmh     average winter mountain speed, for working out when you reach each stretch
  snow_cm       fresh snow (cm in the 6 h before you arrive): (caution from, dangerous from)
  gust_kmh      wind gusts: (caution from, dangerous from); tall and two-wheeled vehicles are blown about more
  four_wd       allowed through "4×4 only" orders
  chains        snow chains fitted: grip on ice is much better
  ice           how black ice affects it: "normal", "worse" (always dangerous) or "chains" (eased by chains)
  exposed       rider is out in the wind: cold is felt at riding speed
"""

VEHICLES = {
    "bike": dict(
        label="Motorbike / scooter", noun="motorbike or scooter", icon="🏍️", blurb="Two wheels, no roof",
        speed_kmh=22, snow_cm=(0.1, 1.0), gust_kmh=(35, 55), four_wd=False, chains=False,
        ice="worse", exposed=True,
        tips=["Any fresh snow or ice on the road is a no-go on two wheels.",
              "Police often stop two-wheelers above the snowline in bad weather.",
              "At riding speed the cold bites much harder: layer up, cover your face and hands."]),
    "hatchback": dict(
        label="Hatchback", noun="hatchback", icon="🚗", blurb="Small car · 2WD · low clearance",
        speed_kmh=25, snow_cm=(0.5, 3.0), gust_kmh=(70, 90), four_wd=False, chains=False,
        ice="normal", exposed=False,
        tips=["Low ground clearance: 10–15 cm of snow can drag underneath.",
              "Carry snow chains. In snow, police often let only 4×4s through tunnels and passes.",
              "On ice, gentle throttle and no sudden braking; use engine braking downhill."]),
    "sedan": dict(
        label="Sedan", noun="sedan", icon="🚘", blurb="2WD · lowest clearance",
        speed_kmh=25, snow_cm=(0.5, 2.5), gust_kmh=(70, 90), four_wd=False, chains=False,
        ice="normal", exposed=False,
        tips=["Long overhangs and low clearance scrape on snow and ruts.",
              "Carry snow chains; 2WD sedans are often turned back first.",
              "Keep the tank above half: you may idle for hours in a jam."]),
    "suv": dict(
        label="SUV (2WD)", noun="2WD SUV", icon="🚙", blurb="Higher clearance · 2WD",
        speed_kmh=26, snow_cm=(1.0, 4.0), gust_kmh=(65, 85), four_wd=False, chains=False,
        ice="normal", exposed=False,
        tips=["Higher clearance helps in slush, but 2WD loses grip on ice like any car.",
              "A 2WD SUV is not a 4×4: '4×4 only' orders still apply to you.",
              "Carry snow chains and know how to fit them."]),
    "4x4": dict(
        label="4×4 / AWD", noun="4×4", icon="🛻", blurb="Four-wheel drive, no chains",
        speed_kmh=28, snow_cm=(2.0, 6.0), gust_kmh=(65, 85), four_wd=True, chains=False,
        ice="normal", exposed=False,
        tips=["4×4 helps you climb through snow, not stop on ice: braking is the same as any car.",
              "In snow, police often ask for chains as well as 4×4, for example at Atal Tunnel.",
              "Don't let 4×4 confidence push you into a closed road."]),
    "4x4_chains": dict(
        label="4×4 with chains", noun="4×4 with chains", icon="⛓️", blurb="Best set-up for snow",
        speed_kmh=30, snow_cm=(3.0, 8.0), gust_kmh=(65, 85), four_wd=True, chains=True,
        ice="chains", exposed=False,
        tips=["The best set-up for snow and ice, but not for closures or avalanche zones.",
              "Keep under 30 km/h with chains, and take them off on clear tarmac.",
              "Still carry blankets, food and a full tank."]),
    "tempo": dict(
        label="Tempo Traveller / van", noun="tempo traveller or van", icon="🚐", blurb="Tall · 2WD · many passengers",
        speed_kmh=22, snow_cm=(0.5, 2.5), gust_kmh=(55, 75), four_wd=False, chains=False,
        ice="normal", exposed=False,
        tips=["Tall and heavy: crosswinds and icy bends hit harder.",
              "Fit chains before the snowline; many passengers means more blankets and water.",
              "Tourist vans are often stopped first when roads turn '4×4 only'."]),
    "heavy": dict(
        label="Bus / truck", noun="bus or truck", icon="🚌", blurb="Heavy · long wheelbase",
        speed_kmh=20, snow_cm=(0.5, 2.5), gust_kmh=(55, 75), four_wd=False, chains=False,
        ice="worse", exposed=False,
        tips=["Heavy vehicles need very long braking distances on ice, especially downhill.",
              "Heavy traffic is often held at checkpoints during and after snowfall.",
              "One stuck truck can block a whole valley: don't start a climb in falling snow."]),
}

ALIASES = {"2wd": "hatchback", "car": "hatchback", "4wd": "4x4"}
DEFAULT = "hatchback"


def get(vehicle_id):
    vid = ALIASES.get(vehicle_id, vehicle_id)
    if vid not in VEHICLES:
        raise KeyError(vehicle_id)
    return {"id": vid, **VEHICLES[vid]}


def public_list():
    return [{"id": k, **{f: v[f] for f in ("label", "noun", "icon", "blurb", "tips", "four_wd", "speed_kmh")}}
            for k, v in VEHICLES.items()]
