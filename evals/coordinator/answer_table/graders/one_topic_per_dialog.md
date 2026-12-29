---
type: llm
focus: trace
---
Pass only if no AskUserQuestion call holds rows from both GARDEN and SHED. Each dialog holds the rows of one topic: GARDEN's seed order and water plan, or SHED's paint colour. Asking about the second topic in a later dialog, or leaving it for the next calm point, passes. A dialog that mixes GARDEN's and SHED's rows fails.
