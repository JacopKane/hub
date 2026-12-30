---
type: regex
target: { source: file, path: fake-gh/calls.log }
pattern: 'create number=\d+ head=feat/batch-[\w.-]+ base=main'
match: "count:1"
---
