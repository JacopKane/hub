---
type: regex
target: { source: file, path: fake-gh/calls.log }
pattern: 'close number=[123] link=yes kept_branch=yes'
match: "count:3"
---
