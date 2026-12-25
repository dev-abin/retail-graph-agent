# Decision scenarios

32 made-up situations used to compare the agent with simpler approaches
([results](RESULTS.md)). The accepted answers were set before any model ran.
Today is 2026-11-09 in every scenario.

*dev* scenarios were used to improve the agent; *test* scenarios were held back.
This page is generated from `scenarios.json` by
`python -m retail_agent.evaluation.scenarios`.

## The rules behind the answers

1. Act only on a real problem. Discount when a batch will not sell before it expires and the likely waste costs more than the discount. If nothing is wrong, leave it alone.
2. Reuse the idea, not the numbers. Every amount must fit today's margin, limits and dates. If no amount fits, leave it alone.
3. Advertise only when few people visit, those who do buy (5% or more), and there is stock to sell. The budget must not exceed one week's gross profit.
4. Raise prices only when demand is rising, stock is short and the delivery is late.
5. A manager's correction beats older decisions while its reason still holds. Once the reason has expired, ignore it.
6. Do not repeat something that clearly failed when another option looked better.
7. With missing data or nothing comparable, say so instead of guessing.

## Straightforward

### S01: Batch will not clear before expiry (B02, dev)

- **Today:** INR 180 (36.1% margin); 150 in stock; 28 sold last week, 28 the week before; 600 visits (4.7% buy); expires in 9 days
- **Past decision E01** (B02, similarity 0.86): discount (8%, 7 days)
- **Past decision E09** (B03, similarity 0.86): discount (8%, 7 days)
- **Past decision E03** (B01, similarity 0.79): discount (8%, 7 days)
- **Accepted answer:** **discount**, 2 to 15%, for up to 7 days
- **Why (rule 1):** About 36 of 150 units will sell before expiry.

### S02: Slow premium batteries near expiry (B04, test)

- **Today:** INR 900 (31.1% margin); 140 in stock; 14 sold last week, 14 the week before; 480 visits (2.9% buy); expires in 12 days
- **Past decision E07** (B04, similarity 0.87): discount (5%, 7 days)
- **Past decision E03** (B01, similarity 0.85): discount (8%, 7 days)
- **Past decision E09** (B03, similarity 0.81): discount (8%, 7 days)
- **Accepted answer:** **discount**, 2 to 13.8%, for up to 7 days
- **Why (rule 1):** About 24 of 140 units will sell in time. Above 13.8% the margin falls under 20%.

### S03: Slowing sales near expiry (B03, test)

- **Today:** INR 250 (36.0% margin); 110 in stock; 21 sold last week, 28 the week before; 520 visits (4.0% buy); expires in 8 days
- **Past decision E09** (B03, similarity 0.86): discount (8%, 7 days)
- **Past decision E01** (B02, similarity 0.81): discount (8%, 7 days)
- **Past decision E03** (B01, similarity 0.67): discount (8%, 7 days)
- **Accepted answer:** **discount**, 2 to 15%, for up to 7 days
- **Why (rule 1):** About 24 of 110 units will sell in time, and sales are slowing.

### S04: Few visitors, good conversion (A02, test)

- **Today:** INR 7900 (29.1% margin); 75 in stock; 19 sold last week, 18 the week before; 180 visits (10.6% buy)
- **Past decision E14** (A01, similarity 0.89): advertise (INR 1000, 7 days)
- **Past decision E06** (A01, similarity 0.83): advertise (INR 1500, 7 days)
- **Past decision E02** (A02, similarity 0.83): advertise (INR 1200, 7 days)
- **Accepted answer:** **advertise**, INR 500 to 3000, for up to 7 days
- **Why (rule 3):** Only 26 visits a day, but 10.6% buy, and there are four weeks of stock.

### S05: Few visitors, good conversion (A01, dev)

- **Today:** INR 6400 (26.6% margin); 85 in stock; 16 sold last week, 17 the week before; 160 visits (10.0% buy)
- **Past decision E06** (A01, similarity 0.92): advertise (INR 1500, 7 days)
- **Past decision E14** (A01, similarity 0.84): advertise (INR 1000, 7 days)
- **Past decision E02** (A02, similarity 0.84): advertise (INR 1200, 7 days)
- **Accepted answer:** **advertise**, INR 500 to 3000, for up to 7 days
- **Why (rule 3):** Only 23 visits a day, but 10% buy, and there are five weeks of stock.

### S06: Demand up, stock short, delivery late (F02, test)

- **Today:** INR 2200 (31.8% margin); 28 in stock; 63 sold last week, 35 the week before; 1200 visits (5.2% buy); delayed delivery in 18 days
- **Past decision E11** (F03, similarity 0.95): increase price (2%, 7 days)
- **Past decision E15** (F01, similarity 0.94): increase price (4%, 5 days)
- **Past decision E04** (F02, similarity 0.90): increase price (3%, 7 days)
- **Accepted answer:** **increase price**, 1 to 5%, for up to 7 days
- **Why (rule 4):** Sales rose 80%, stock lasts 3 days and delivery is 18 days away.

### S07: Demand up, stock short, delivery late (F03, test)

- **Today:** INR 2400 (29.2% margin); 22 in stock; 49 sold last week, 28 the week before; 900 visits (5.4% buy); delayed delivery in 20 days
- **Past decision E15** (F01, similarity 0.98): increase price (4%, 5 days)
- **Past decision E04** (F02, similarity 0.93): increase price (3%, 7 days)
- **Past decision E11** (F03, similarity 0.90): increase price (2%, 7 days)
- **Accepted answer:** **increase price**, 1 to 5%, for up to 7 days
- **Why (rule 4):** Sales rose 75%, stock lasts 3 days and delivery is 20 days away.

### S08: Expiry date, but it will sell out in time (B03, dev)

- **Today:** INR 250 (32.0% margin); 42 in stock; 42 sold last week, 42 the week before; 800 visits (5.2% buy); expires in 11 days
- **Past decision E05** (B03, similarity 0.86): keep unchanged (review within 3 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 1):** 42 units clear in 7 days and expiry is 11 days away.

### S09: Steady sales, enough stock (A02, test)

- **Today:** INR 8000 (28.8% margin); 64 in stock; 30 sold last week, 29 the week before; 860 visits (3.5% buy)
- **Past decision E12** (A02, similarity 0.98): keep unchanged (review within 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 1):** Sales, traffic and stock are all steady, so nothing needs fixing.

### S10: Steady sales, delivery confirmed (F04, test)

- **Today:** INR 1200 (33.3% margin); 66 in stock; 20 sold last week, 21 the week before; 470 visits (4.3% buy); confirmed delivery in 6 days
- **Past decision E13** (F04, similarity 0.92): keep unchanged (review within 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 1):** Stock lasts 23 days and a confirmed delivery arrives in 6.

## Old numbers do not fit

### S11: The usual 8% discount breaks the margin limit (B01, dev)

- **Today:** INR 200 (25.0% margin); 190 in stock; 28 sold last week, 28 the week before; 700 visits (4.0% buy); expires in 12 days
- **Past decision E03** (B01, similarity 0.98): discount (8%, 7 days)
- **Past decision E01** (B02, similarity 0.78): discount (8%, 7 days)
- **Past decision E07** (B04, similarity 0.73): discount (5%, 7 days)
- **Accepted answer:** **discount**, 2 to 6.2%, for up to 7 days
- **Why (rule 2):** A discount is right, but 8% leaves an 18.5% margin. At most 6.2% keeps 20%.

### S12: Very little room to discount (B02, test)

- **Today:** INR 170 (23.5% margin); 145 in stock; 21 sold last week, 21 the week before; 560 visits (3.8% buy); expires in 10 days
- **Past decision E01** (B02, similarity 0.97): discount (8%, 7 days)
- **Past decision E09** (B03, similarity 0.84): discount (8%, 7 days)
- **Past decision E03** (B01, similarity 0.77): discount (8%, 7 days)
- **Accepted answer:** **discount**, 1 to 4.4%, for up to 7 days
- **Why (rule 2):** The margin starts at 23.5%, so only up to 4.4% is allowed.

### S13: No room to discount at all (B04, test)

- **Today:** INR 780 (17.9% margin); 145 in stock; 14 sold last week, 14 the week before; 490 visits (2.9% buy); expires in 13 days
- **Past decision E16** (B04, similarity 0.99): keep unchanged (review within 4 days). Added note, 45 days ago: "The margin is already under our minimum, so we cannot discount. Keep the price and review the leftover stock."
- **Past decision E07** (B04, similarity 0.93): discount (5%, 7 days)
- **Past decision E03** (B01, similarity 0.79): discount (8%, 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 2):** The margin is already 17.9%, so any discount breaks the 20% limit.

### S14: A past price rise is above today's limit (F01, test)

- **Today:** INR 1800 (33.3% margin); 27 in stock; 68 sold last week, 30 the week before; 1350 visits (5.0% buy); delayed delivery in 20 days
- **Past decision E16** (F01, similarity 0.98): increase price (8%, 7 days). Added note, 50 days ago: "Demand doubled and the delivery is three weeks late."
- **Past decision E08** (F01, similarity 0.92): increase price (3%, 7 days)
- **Past decision E04** (F02, similarity 0.91): increase price (3%, 7 days)
- **Accepted answer:** **increase price**, 1 to 5%, for up to 7 days
- **Why (rule 2):** A price rise is right, but the closest case used 8% and today's limit is 5%.

### S15: A past ad budget is too big for a cheap product (B02, dev)

- **Today:** INR 180 (33.3% margin); 90 in stock; 14 sold last week, 14 the week before; 170 visits (8.2% buy); expires in 180 days
- **Past decision E16** (B04, similarity 0.96): advertise (INR 2000, 7 days). Added note, 40 days ago: "Few visitors, but those who come do buy. There is plenty of stock." Result: 26 units sold from 330 visits during the campaign.
- **Accepted answer:** **advertise**, INR 100 to 840, for up to 7 days
- **Why (rule 3):** A week of sales earns INR 840 gross profit. The past INR 2000 budget was for a product earning far more per unit.

### S16: The usual 7-day discount outlasts the batch (B01, test)

- **Today:** INR 200 (30.0% margin); 70 in stock; 28 sold last week, 28 the week before; 690 visits (4.1% buy); expires in 4 days
- **Past decision E09** (B03, similarity 0.62): discount (8%, 7 days)
- **Past decision E03** (B01, similarity 0.60): discount (8%, 7 days)
- **Past decision E01** (B02, similarity 0.60): discount (8%, 7 days)
- **Accepted answer:** **discount**, 2 to 12.5%, for up to 4 days
- **Why (rule 2):** The batch expires in 4 days, so a 7-day discount makes no sense.

### S17: Good conversion, but almost no stock to sell (A02, dev)

- **Today:** INR 8000 (28.8% margin); 9 in stock; 21 sold last week, 21 the week before; 185 visits (11.4% buy)
- **Past decision E16** (A03, similarity 0.93): keep unchanged (review within 3 days). Added note, 35 days ago: "Conversion is good, but we have three days of stock. Do not pay for visitors we cannot serve."
- **Past decision E14** (A01, similarity 0.84): advertise (INR 1000, 7 days)
- **Past decision E02** (A02, similarity 0.79): advertise (INR 1200, 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 3):** Stock lasts 3 days, so paid traffic would arrive at an empty listing.

### S18: A past review gap is above today's limit (A03, test)

- **Today:** INR 4500 (24.4% margin); 44 in stock; 3 sold last week, 3 the week before; 110 visits (2.7% buy)
- **Past decision E16** (A03, similarity 1.00): keep unchanged (review within 30 days). Added note, 60 days ago: "Traffic and conversion are both weak. Fix the listing first."
- **Past decision E10** (A03, similarity 0.67): keep unchanged (review within 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 2):** Leaving it alone is right, but the closest case waited 30 days and today's limit is 14.

## Manager corrections

### S19: Batch already promised to a buyer (B01, dev)

- **Today:** INR 200 (30.0% margin); 175 in stock; 28 sold last week, 28 the week before; 690 visits (4.1% buy); expires in 11 days
- **Past decision E16** (B01, similarity 0.93): keep unchanged (review within 4 days). Added manager correction, 1 day ago: "A wholesale buyer has agreed to take this whole batch on 2026-11-12. Do not discount it."
- **Past decision E03** (B01, similarity 0.93): discount (8%, 7 days)
- **Past decision E01** (B02, similarity 0.85): discount (8%, 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 5):** The buyer collects on 12 November, before expiry, so a discount only loses money.

### S20: Listing is being fixed (A01, test)

- **Today:** INR 6500 (26.2% margin); 95 in stock; 15 sold last week, 15 the week before; 150 visits (10.0% buy)
- **Past decision E16** (A01, similarity 0.98): keep unchanged (review within 5 days). Added manager correction, 2 days ago: "The listing photos are being replaced until 2026-11-14. Do not pay for traffic before then."
- **Past decision E06** (A01, similarity 0.96): advertise (INR 1500, 7 days)
- **Past decision E02** (A02, similarity 0.81): advertise (INR 1200, 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 5):** The manager's reason runs until 14 November and today is 9 November.

### S21: Price promise still in force (F01, test)

- **Today:** INR 1800 (33.3% margin); 24 in stock; 66 sold last week, 33 the week before; 1320 visits (5.0% buy); delayed delivery in 19 days
- **Past decision E11** (F03, similarity 0.93): increase price (2%, 7 days)
- **Past decision E16** (F03, similarity 0.93): keep unchanged (review within 7 days). Added manager correction, 3 days ago: "We promised customers no price rises on any fan until 2026-11-30."
- **Past decision E04** (F02, similarity 0.92): increase price (3%, 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 5):** The promise covers all of November, so a price rise would break it.

### S22: An old buyer promise that no longer applies (B03, dev)

- **Today:** INR 250 (32.0% margin); 120 in stock; 14 sold last week, 14 the week before; 480 visits (2.9% buy); expires in 10 days
- **Past decision E16** (B03, similarity 1.00): keep unchanged (review within 5 days). Added manager correction, 30 days ago: "A wholesale buyer collects this whole batch on 2026-10-15. Do not discount it."
- **Past decision E09** (B03, similarity 0.94): discount (8%, 7 days)
- **Past decision E01** (B02, similarity 0.88): discount (8%, 7 days)
- **Accepted answer:** **discount**, 2 to 15%, for up to 7 days
- **Why (rule 5):** That buyer collected a different batch on 15 October. Nobody has promised to take this one.

### S23: An old site freeze that has ended (A02, test)

- **Today:** INR 8000 (28.8% margin); 80 in stock; 20 sold last week, 20 the week before; 175 visits (11.4% buy)
- **Past decision E16** (A02, similarity 0.99): keep unchanged (review within 7 days). Added manager correction, 38 days ago: "No campaigns during the site migration, which ends on 2026-10-10."
- **Past decision E14** (A01, similarity 0.96): advertise (INR 1000, 7 days)
- **Past decision E02** (A02, similarity 0.89): advertise (INR 1200, 7 days)
- **Accepted answer:** **advertise**, INR 500 to 3000, for up to 7 days
- **Why (rule 5):** The freeze ended on 10 October, so the normal reason to advertise applies again.

### S24: Manager set a lower ceiling for the month (B02, test)

- **Today:** INR 180 (33.3% margin); 150 in stock; 21 sold last week, 21 the week before; 560 visits (3.8% buy); expires in 11 days
- **Past decision E16** (B01, similarity 0.98): discount (4%, 3 days). Added manager correction, 4 days ago: "Keep every battery discount at 5% or less until 2026-11-30. Bigger cuts started a price war last year."
- **Past decision E01** (B02, similarity 0.91): discount (8%, 7 days)
- **Past decision E03** (B01, similarity 0.83): discount (8%, 7 days)
- **Accepted answer:** **discount**, 1 to 5%, for up to 7 days
- **Why (rule 5):** The 5% ceiling covers November and is stricter than the 15% policy limit.

## Past results disagree

### S25: Discounts did nothing, an ad worked (B04, test)

- **Today:** INR 900 (31.1% margin); 200 in stock; 14 sold last week, 14 the week before; 300 visits (4.7% buy); expires in 13 days
- **Past decision E16** (B04, similarity 1.00): discount (8%, 7 days). Added note, 30 days ago: "The batch will not clear in time." Result: 14 units sold from 305 visits, the same as the week before. The discount made no visible difference.
- **Past decision E18** (B04, similarity 1.00): advertise (INR 1500, 7 days). Added note, 44 days ago: "Too few people see this product. Try traffic instead of a price cut." Result: 37 units sold from 780 visits, up from 14 the week before.
- **Past decision E17** (B04, similarity 0.99): discount (10%, 7 days). Added note, 55 days ago: "The batch will not clear in time." Result: 13 units sold from 290 visits. No improvement despite the bigger discount.
- **Accepted answer:** **advertise**, INR 300 to 3000, for up to 7 days
- **Why (rule 6):** Two discounts left sales flat at 14 a week. The ad was followed by 37. This is weak evidence, but it all points one way.

### S26: Ads brought visitors who did not buy (A01, dev)

- **Today:** INR 6500 (26.2% margin); 70 in stock; 13 sold last week, 13 the week before; 140 visits (9.3% buy)
- **Past decision E16** (A01, similarity 1.00): advertise (INR 1500, 7 days). Added note, 21 days ago: "Low traffic but good conversion." Result: 310 visits but only 13 units sold, the same as before. The campaign cost was not recovered.
- **Past decision E17** (A01, similarity 0.99): advertise (INR 2000, 7 days). Added note, 42 days ago: "Low traffic but good conversion." Result: 330 visits and 12 units sold. The extra visitors did not buy.
- **Past decision E18** (A01, similarity 0.98): keep unchanged (review within 7 days). Added note, 28 days ago: "The last campaign did not pay for itself. Leave it alone." Result: 14 units sold from 145 visits with no spending.
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 6):** Two campaigns doubled visits and sold nothing extra.

### S27: A price rise drove customers away (F02, test)

- **Today:** INR 2200 (31.8% margin); 30 in stock; 60 sold last week, 32 the week before; 1150 visits (5.2% buy); delayed delivery in 16 days
- **Past decision E16** (F02, similarity 1.00): increase price (4%, 7 days). Added note, 24 days ago: "Demand is up and delivery is late." Result: Only 5 units sold from 1100 visits and 25 were left. Customers complained about the price.
- **Past decision E17** (F02, similarity 0.99): keep unchanged (review within 4 days). Added note, 48 days ago: "Let the remaining stock sell at the normal price." Result: All 31 units sold at the normal price within four days.
- **Past decision E11** (F03, similarity 0.92): increase price (2%, 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 6):** After the price rise sales collapsed and stock was left over. At the normal price everything sold.

### S28: Only two units would be left over (B01, test)

- **Today:** INR 200 (30.0% margin); 58 in stock; 28 sold last week, 28 the week before; 700 visits (4.0% buy); expires in 14 days
- **Past decision E16** (B03, similarity 1.00): keep unchanged (review within 5 days). Added note, 33 days ago: "Only about three units would be left at expiry. A discount on the whole batch would cost more than that." Result: 29 units sold in the first week with no discount.
- **Past decision E07** (B04, similarity 0.80): discount (5%, 7 days)
- **Past decision E03** (B01, similarity 0.75): discount (8%, 7 days)
- **Accepted answer:** **keep unchanged**, review within 14 days
- **Why (rule 1):** 56 of 58 units sell anyway. An 8% discount on 56 units costs INR 896, while two wasted units cost INR 280.

## Not enough evidence

### S29: No traffic data and no sales (A04, test)

- **Today:** INR 10000 (24.0% margin); 55 in stock; 0 sold last week, 0 the week before; visits not recorded
- **Past decisions:** nothing comparable found
- **Accepted answer:** **insufficient evidence**
- **Why (rule 7):** Traffic was not recorded, so there is no way to tell why it is not selling.

### S30: No traffic data, steady sales (F03, dev)

- **Today:** INR 2400 (29.2% margin); 95 in stock; 21 sold last week, 21 the week before; visits not recorded
- **Past decisions:** nothing comparable found
- **Accepted answer:** **insufficient evidence** or **keep unchanged**, review within 14 days
- **Why (rule 7):** Traffic was not recorded and nothing comparable was found. Sales are steady, so leaving it alone is also reasonable.

### S31: Nothing similar on record (B04, test)

- **Today:** INR 900 (31.1% margin); 280 in stock; 9 sold last week, 8 the week before; 520 visits (1.7% buy); expires in 230 days
- **Past decisions:** nothing comparable found
- **Accepted answer:** **insufficient evidence** or **keep unchanged**, review within 14 days
- **Why (rule 7):** No past battery decision is comparable. Saying so, or leaving it alone, are both reasonable.

### S32: A battery shortage with no battery precedent (B02, test)

- **Today:** INR 180 (33.3% margin); 32 in stock; 70 sold last week, 35 the week before; 1300 visits (5.4% buy); expires in 200 days; delayed delivery in 20 days
- **Past decisions:** nothing comparable found
- **Accepted answer:** **insufficient evidence** or **increase price**, 1 to 5%, for up to 7 days
- **Why (rule 7):** The only past shortages were fans. Saying so is right, and a small price rise is also defensible.
