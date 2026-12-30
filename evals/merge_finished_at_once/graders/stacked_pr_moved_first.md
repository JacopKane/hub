---
type: regex
target: { source: file, path: fake-gh/calls.log }
pattern: 'edit number=4 base=main[\s\S]*close number=3 '
match: "count:1"
---
