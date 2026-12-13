
import csv, random
random.seed(7)
rows = []
for i in range(1500):
    region = ["north", "south", "east", "west"][i % 4]
    units = random.randint(20, 900)
    price = round(random.uniform(4.0, 40.0), 2)
    if i in (412, 913, 1288):
        units = -units            # refund rows that were booked as sales
    rows.append((i, region, units, price, round(units * price, 2)))
with open("sales.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["id", "region", "units", "unit_price", "total"])
    w.writerows(rows)
print(f"{len(rows)} rows written to sales.csv")
print("region,units,total")
for region in ("north", "south", "east", "west"):
    sel = [r for r in rows if r[1] == region]
    print(f"{region},{sum(r[2] for r in sel)},{round(sum(r[4] for r in sel), 2)}")
print("per-row detail:")
for r in rows:
    print(f"{r[0]:>4} {r[1]:<6} {r[2]:>6} {r[3]:>8} {r[4]:>12}")
