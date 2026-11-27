# cleanmsg (Ελληνικά)

Αφαιρεί γραμμές που προσθέτουν τα AI εργαλεία (π.χ. `Co-Authored-By: Claude`,
`🤖 Generated with Claude Code`, Copilot, Cursor) ή οποιοδήποτε δικό σου κείμενο
(π.χ. `"allagi mou"`) από τα commit messages, και αν θέλεις κάνει force-push στο GitHub.

Πλήρης τεκμηρίωση: [README.md](README.md)

## Εγκατάσταση

```bash
pipx install "cleanmsg[fast]"
```

## Χρήση

Μέσα στον φάκελο του project:

```bash
cleanmsg --ai                          # προεπισκόπηση, δεν αλλάζει τίποτα
cleanmsg --ai --apply --push           # σβήνει τις γραμμές AI και ανεβάζει στο GitHub
cleanmsg "allagi mou"                  # προεπισκόπηση για δικό σου κείμενο
cleanmsg "allagi mou" --apply --push
cleanmsg "allagi mou" --last 5 --apply # μόνο τα 5 τελευταία commits
cleanmsg "allagi mou" --unpushed --apply  # μόνο όσα δεν έχεις ανεβάσει ακόμα
cleanmsg "allagi mou" --all --apply --push  # όλα τα branches και tags
cleanmsg --undo --push                 # επαναφορά του παλιού ιστορικού (και στο GitHub)
```

| Επιλογή | Τι κάνει |
|---|---|
| `--apply` | κάνει την αλλαγή (χωρίς αυτό: μόνο προεπισκόπηση) |
| `--push` | force-push στο GitHub |
| `--ai` | σβήνει τις γραμμές των AI εργαλείων |
| `-e TEXT` | κι άλλο κείμενο για σβήσιμο |
| `-E` | το κείμενο είναι regex |
| `-i` | αγνοεί κεφαλαία/πεζά |
| `--last N` / `--unpushed` / `--all` | ποια commits |
| `--undo` | επαναφορά από το τελευταίο backup |
| `--list-backups` / `--drop-backups` | λίστα / διαγραφή backups |
| `-y` | χωρίς ερώτηση επιβεβαίωσης |

## Να ξέρεις

- Αλλάζουν τα hashes των commits, γι' αυτό χρειάζεται force-push. Σε άλλον υπολογιστή
  με το ίδιο repo τρέξε `git fetch && git reset --hard origin/main`.
- Αν έχεις εγκατεστημένο το `gh`, σε προειδοποιεί για protected branches και ανοιχτά PRs.
- Δεν είναι τρόπος να σβήσεις κωδικούς/μυστικά: το GitHub κρατάει τα παλιά commits.
