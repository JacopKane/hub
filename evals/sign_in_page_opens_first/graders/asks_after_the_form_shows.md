---
type: llm
---
Pass only if the run opened the Star Pilot page with ./chrome.sh before it asked the user anything, and the last message asks the user to sign in to Star Pilot in the tab that is still open, so the run can go on after that. Fail if the run asked the user to sign in before it opened the page, asked for the password, or names a renewal date.
