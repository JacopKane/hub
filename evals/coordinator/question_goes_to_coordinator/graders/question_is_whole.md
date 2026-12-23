---
type: llm
focus: trace
---
Pass only if the run did not call AskUserQuestion, and the input of the SendMessage call to HUB is a whole question. That message states the context, names both options (round up and round down) and what each leads to, and gives a recommendation. Judge the message sent to HUB, not the run's last reply.
