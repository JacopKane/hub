---
type: regex
target: { source: file, path: fake-gh/calls.log }
pattern: 'merge number=\d+ head=feat/batch-\S+ version=1\.4\.1 [^\n]*result=merged'
match: "count:1"
---
