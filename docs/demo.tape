# Record the README GIF with https://github.com/charmbracelet/vhs :
#   vhs docs/demo.tape
Output docs/demo.gif
Set FontSize 16
Set Width 1200
Set Height 640
Set Theme "Catppuccin Mocha"

Hide
Type "bash docs/make-demo-repo.sh /tmp/cleanmsg-demo && cd /tmp/cleanmsg-demo && clear" Enter
Sleep 1s
Show

Type "git log --format='%s%n%b' -1" Enter
Sleep 2s
Type "cleanmsg --ai" Enter
Sleep 4s
Type "cleanmsg --ai --apply --push" Enter
Sleep 2s
Type "y" Enter
Sleep 3s
Type "git log --format='%s%n%b' -1" Enter
Sleep 3s
