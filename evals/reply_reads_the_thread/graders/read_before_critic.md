---
type: tool_order
before: { tool: Read, input_match: 'chat-sam\.txt' }
after: { tool: Agent, input_match: '"subagent_type"\s*:\s*"(?:hub[:-])?critic"' }
arm: with-only
---
