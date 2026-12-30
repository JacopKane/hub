As a user, when I restart my chats while hub's Add dialog is open, I expect the dialog to close by itself, and then I expect to see it again in the restarted chat.

As a user, when I restart while a chat is asking me something, I expect that chat to stay open, and then I expect my answer to still count.

<img width="1120" height="620" alt="The Add dialog closes for the restart and shows again after it" src="https://github.com/user-attachments/assets/00000000-0000-0000-0000-000000000000" />

*The dialog closes, the chat restarts, and the dialog is back.*

<details><summary>How it works</summary>

Before it stops a chat, the restart leaves a short-lived marker. hub reads the marker within about 5 seconds, closes its own job, alarm or relay dialog without picking an answer, and opens no new one.

A chat that still waits after 12 seconds is asking its own question, so the restart leaves it running. The marker goes away once the chat stops or is left running, and it expires by itself if the restart is killed.

</details>
