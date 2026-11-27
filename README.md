# cleanmsg

Αφαιρεί ένα κείμενο (π.χ. `"allagi mou"`) από τα commit messages ενός git repo
και, αν το ζητήσεις, κάνει force-push τα διορθωμένα commits στο GitHub.

```
fix login allagi mou   ->   fix login
allagi mou add tests   ->   add tests
```

## Χρήση

Μπες στον φάκελο του project και τρέξε:

```bash
cleanmsg "allagi mou"                        # μόνο προεπισκόπηση, δεν αλλάζει τίποτα
cleanmsg "allagi mou" --apply                # ξαναγράφει το τρέχον branch (τοπικά)
cleanmsg "allagi mou" --apply --push         # ξαναγράφει + force-push στο GitHub
cleanmsg "allagi mou" --all --apply --push   # όλα τα branches + tags
```

| Επιλογή | Τι κάνει |
|---|---|
| `--apply` | κάνει την αλλαγή (χωρίς αυτό είναι μόνο προεπισκόπηση) |
| `--push` | force-push (`--force-with-lease`) στο remote του branch |
| `--all` | όλα τα τοπικά branches και tags, όχι μόνο το τρέχον |
| `-i` | αγνοεί κεφαλαία/πεζά |
| `-C <path>` | τρέχει σε άλλο repo χωρίς να μπεις στον φάκελο |
| `-y` | δεν ρωτάει επιβεβαίωση |

## Τι να ξέρεις

- Αλλάζοντας ένα message αλλάζουν τα hashes αυτού και όλων των επόμενων commits,
  γι' αυτό χρειάζεται force-push.
- Αν μια γραμμή περιέχει μόνο το κείμενο, η γραμμή σβήνεται ολόκληρη.
  Αν ένα message θα έμενε άδειο, μένει όπως ήταν.
- Πριν από κάθε αλλαγή κρατιέται backup στο `refs/cleanmsg-backup/<ώρα>/<branch>`
  και το εργαλείο τυπώνει την εντολή αναίρεσης.
- Πρέπει να μην έχεις uncommitted αλλαγές.
- Protected branches στο GitHub μπορεί να μπλοκάρουν το force-push.

## Εγκατάσταση

```bash
ln -s "$PWD/cleanmsg.py" ~/.local/bin/cleanmsg
```

## Tests

```bash
python3 -m unittest -v test_cleanmsg
```
