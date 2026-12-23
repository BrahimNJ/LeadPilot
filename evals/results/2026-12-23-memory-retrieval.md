# Memory retrieval eval: 2026-12-23

- Search: words (BM25); dataset `evals/datasets/memory_retrieval.yaml`, 24 questions over 10 customers
- A question is a hit at k when a record that answers it is in the top 5.

| Metric | Value |
| --- | --- |
| Hit rate @1 | 75% |
| Hit rate @5 | 88% |
| Recall @5 | 88% |
| MRR | 0.81 |
| Hit rate @5, questions in the records' words (20) | 100% |
| Hit rate @5, questions in other words (4) | 25% |

## Questions not answered in the top 5

| Question | Expected | Top results |
| --- | --- | --- |
| Which prospect went quiet after we showed them the product? | vega-silence | vega-demo |
| Which deals died because of a company restructuring? | sable-lost, sable-champion-left | nova-deal, kibo-deal, helix-deal, bright-deal, orbit-deal |
| Which customers want to grow their seat count? | cobalt-won | orbit-gdpr, kibo-demo, cobalt-training |
