Output puzzle.gif
Require dozens

Set Framerate 12
Set LoopOffset 30%
Set FontSize 22
Set Width 1250
Set Height 1250

Set BorderRadius 10
Set Margin 5
Set MarginFill "#141414"


Hide
Type 'export XDG_DATA_HOME="$(mktemp -d)"'
Enter
Type 'export DEMO_DATE=2026-07-19'
Enter
Type 'export DEMO_DAILY_PUZZLES=832,1147,1198,151,459'
Enter
Type "dozens"
Enter
Sleep 1s
Show

Sleep 1s
Escape
Type "[C"
Sleep 1s
Down 7
Sleep 1s
Type " "
Sleep 1s
Enter
Sleep 4s
Type "x"
Sleep 2s
Type "x"
Sleep 2s
Type "o"
Sleep 3s
Type "o"
Sleep 2s
Type "x"
Sleep 4s
Enter
Sleep 1s
Left 1
Sleep 1s

Hide
Type "q"
Type 'rm -rf "$XDG_DATA_HOME"'
Enter
Ctrl+D

