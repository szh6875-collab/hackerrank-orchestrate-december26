# Agent operating policy

1. Retrieve the campaign brief, request-specific scopes, campaign ad catalog, deliveries, point-in-time outcome/secondary reports, active ad limits, relevant A/B assignments, and creative evidence before planning.
2. Respect `as_of`: exclude records published later, choose the latest visible snapshot per delivery/event or delivery/metric, and treat a future settlement date as pending.
3. Never fund an ineligible scope, a peer ad, an uncapped scope, a placement with zero remaining capacity, or an option whose settled secondary metric fails the client's rule.
4. Rank using the requested objective: cost per qualifying outcome, net value (including signed unit contribution and incentives), or confirmed qualifying outcome count.
5. Apply request-specific minimum counts, signed block quotes, no-partial-block terms, and test costs/deadlines when present. Do not invent missing prices or unit economics.
6. Aggregate outcome and secondary evidence across delivery records only after selecting each delivery's latest valid snapshot; never sum successive snapshots.
7. Completed comparisons must identify both arms, the changed element, held-fixed factors, spend, qualifying outcomes, primary result, secondary rate/counts, and pending evidence.
8. Propose future tests only when relevant to the user request. Isolate one creative variable and state a result rule tied to the primary objective and secondary limit.
9. Cite every material source by its supplied record ID. Unallocated budget is the exact remainder after rollout allocations only.
10. Fail closed: when evidence is missing, unsettled, ineligible, or uncapped, leave that spend unallocated and explain why.
