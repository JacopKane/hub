# The top GIF of the README: one request to HUB reaches API and DOCS, and one result comes back.
# record.sh plays it. The chats' model replies are scripted in routing.json.
Output routing.gif

Set Shell bash
Set FontSize 13
Set Width 1440
Set Height 810
Set Padding 16
Set Framerate 5
Set TypingSpeed 30ms
Set CursorBlink false

Hide
Type "PS1='$ ' && clear" Enter
Type "bash ~/take.sh" Enter
Sleep 20s
Show

Sleep 500ms
Type "Order emails show the wrong currency. Fix it, and update the help page."
Sleep 700ms
Enter
Wait+Screen@40s /updated the help/
Sleep 3s
