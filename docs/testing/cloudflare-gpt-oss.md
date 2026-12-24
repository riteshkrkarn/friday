# GPT-OSS 120B on Groq and Cloudflare

On 24 December 2026 we compared the same model on both hosts. Groq finished first on every paired pilot request. Friday keeps Groq first for interactive chat. Background work and Groq rate limits can use Cloudflare GPT-OSS 120B. These results apply to that model alone.

The trials used fictional records in standalone API clients. No live search, email, job application or calendar action was performed. Each host had one attempt per case. Scores reflect factual review, including whether the output used only the supplied evidence.

| Trial | Measure | Groq | Cloudflare |
| --- | --- | ---: | ---: |
| Pilot | Correct tasks | 9/10 | 9/10 |
| Pilot | Median completion | 0.461 s | 3.235 s |
| Long conversations | Both turns correct | 7/10 | 7/10 |
| Long conversations | Median first visible text, 19 replies each | 0.44 s | 2.14 s |
| Multi-step work | Two correct lookups and final answer | 2/10 | 5/10 |
| Targeted replay | Structured answers with prior evidence | 7/7 | 7/7 |
| Targeted replay | Grounded outreach drafts | 0/2 | 1/2 |
| Targeted replay | Long calendar follow-up | 1/1 | 1/1 |
| Targeted replay | Median final generation, nine workflows each | 1.01 s | 5.66 s |

Five Groq workflows originally ended in tool errors. For the targeted replay we kept the synthetic lookup history, removed callable tools during final generation, requested high reasoning effort and allowed 3,072 output tokens. Both hosts returned answers for all ten replays. We could not verify the actual effort used or isolate which change helped. With earlier lookup failures counted, the estimated end-to-end result would be 7/10 on both hosts. Drafts still need human review.

The three trials consumed **3,260.20 reported Cloudflare Neurons** in total. This covers these trials alone. The local comparison reports in `results/` include request-level records and are excluded from version control.
