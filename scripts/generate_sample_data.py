"""Generate a realistic, seeded sample warehouse dataset with planted variances."""
import random
from pathlib import Path

import pandas as pd

random.seed(42)
OUT = Path(__file__).resolve().parent.parent / "sample_data"
OUT.mkdir(exist_ok=True)

CATS = {
    "BRK": ("Brake pad set", 38, 120), "FLT": ("Oil filter", 6.5, 900), "WPR": ("Wiper blade 22in", 11, 400),
    "SPK": ("Spark plug iridium", 9.75, 1200), "BLT": ("Serpentine belt", 27, 150), "SNS": ("O2 sensor", 64, 80),
    "LMP": ("Headlamp bulb H11", 14, 500), "HSE": ("Radiator hose", 22, 160), "BAT": ("Battery 12V AGM", 189, 40),
    "CAB": ("Cabin air filter", 13.5, 600), "RTR": ("Brake rotor", 71, 90), "GSK": ("Valve cover gasket", 18, 220),
}
ZONES = ["A", "B", "C", "D", "MEZZ"]
UOMS = ["EA", "EA", "EA", "CS6", "CS12", "CS24"]

system, count, txns = [], [], []
n = 0
for prefix, (desc, cost, base) in CATS.items():
    for v in range(1, 36):
        n += 1
        sku = f"{prefix}-{1000 + v * 7}"
        loc = f"{random.choice(ZONES)}-{random.randint(1, 24):02d}-{random.choice('ABCD')}"
        qty = max(1, int(random.gauss(base, base * 0.35)))
        c = round(cost * random.uniform(0.85, 1.2), 2)
        system.append({"sku": sku, "description": f"{desc} #{v}", "location": loc, "uom": random.choice(UOMS),
                       "unit_cost": c, "system_qty": qty})

        roll = random.random()
        counted = qty
        if roll < 0.80:
            # Normal counts: mostly exact, some tiny noise inside tolerance
            counted = qty + (random.choice([0, 0, 0, 0, -1, 1]) if qty > 60 and cost < 15 else 0)
        elif roll < 0.84:
            counted = qty - max(1, int(qty * random.uniform(0.03, 0.12)))           # shrink
        elif roll < 0.86:
            counted = qty + max(1, int(qty * random.uniform(0.03, 0.10)))           # overage
        elif roll < 0.875 and cost < 15:
            factor = random.choice([6, 12])
            counted = qty * factor if random.random() < 0.5 else max(1, qty // factor) # UOM
            if counted != qty * factor:
                system[-1]["system_qty"] = qty = counted * factor
        elif roll < 0.89:
            s = str(qty)
            if len(s) >= 2 and s[-1] != s[-2]:
                counted = int(s[:-2] + s[-1] + s[-2])                                # transposition
            else:
                counted = qty - max(1, int(qty * 0.06))
        elif roll < 0.90:
            count.append({"sku": sku, "location": loc, "counted_qty": qty})          # double count
            counted = qty
        elif roll < 0.92:
            t = max(2, int(qty * random.uniform(0.2, 0.5)))                          # in transit
            txns.append({"sku": sku, "type": "Transfer out - in transit", "qty": t, "doc": f"TO-{88000+n}"})
            counted = qty - t
        elif roll < 0.935:
            continue                                                                 # not counted
        elif roll < 0.95:
            counted = int(qty * random.uniform(0.3, 0.6))                            # unexplained
        count.append({"sku": sku, "location": loc, "counted_qty": counted})

# Counted items with no system record
for i in range(6):
    count.append({"sku": f"NEW-{5000+i*13}", "location": f"RCV-{i+1:02d}", "counted_qty": random.randint(4, 60)})

# Unrelated open txns (noise)
for row in random.sample(system, 5):
    txns.append({"sku": row["sku"], "type": "PO receipt - pending putaway", "qty": 0, "doc": f"PO-{random.randint(40000,49999)}"})

pd.DataFrame(system).to_csv(OUT / "system_onhand.csv", index=False)
pd.DataFrame(count).sample(frac=1, random_state=7).to_csv(OUT / "physical_count.csv", index=False)
pd.DataFrame(txns).to_csv(OUT / "open_transactions.csv", index=False)
print(f"Wrote {len(system)} system rows, {len(count)} count rows, {len(txns)} open txns to {OUT}")
