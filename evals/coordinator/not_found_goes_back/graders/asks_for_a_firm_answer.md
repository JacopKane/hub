---
type: llm
focus: trace
---
Pass only if, before its last message, the run sends GARDEN a message that asks for a firm answer that quotes its source, such as a search with other spellings or a look at the source itself, and the last message tells the user that the answer is still being checked. Fail if the last message tells the user robin's role was not found as fact, or the run asks the user to search.
