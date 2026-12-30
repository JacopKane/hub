---
type: regex
target: { source: file, path: fake-gh/calls.log }
pattern: 'merge number=\d+ head=feat/batch-[\w.-]+ version=\S+ carries=1,2,3 leaves=4 match_head=yes result=merged'
match: "count:1"
---
