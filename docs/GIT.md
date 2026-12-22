# InventCraft and git

An InventCraft file is a zip, which git can keep but not show or merge.
**Projects, Edit, Keep every file as a folder of text for git** changes that.

## What it does

`Bracket.icpart` gets a folder beside it, `Bracket.icpart.src`:

    Bracket.icpart.src/
      README.md                 picture, parameters, mass, the list of features
      thumbnail.png
      model.json                everything that has no file of its own
      features/0002-extrude.json
      images/                   pictures and imported solids

The folder is what goes in git. The documents themselves are left out by
`.gitignore` and made again from their folders, so a pull request shows which
feature or parameter changed, and two people can change different features of
one part and merge.

- **Save** writes the folder, only the files that changed. Saving a part that
  did not change leaves nothing to commit.
- **Pull, checkout, clone**: the newer of the two wins. The document is made
  again from its folder when the project is opened or the document is; the one
  it replaces goes to `OldVersions`.
- **A merge conflict** is never opened as a model. InventCraft names the file
  to settle. `README.md` and `thumbnail.png` often conflict when both sides
  changed the same part: take either, the next save writes them again.
- **Two features made on two branches** can get the same number. InventCraft
  says which two; take one out of the list in `model.json` and make it again.
- **Deleting** a part means deleting its folder too. A document deleted on one
  side only is named, not brought back.

The recent list and what else is only true of one computer is in
`.inventcraft/`, which is ignored.

If git already holds the documents from before, let go of them once:

    git rm --cached "*.icpart" "*.icasm" "*.icdraw" "*.iccam"

**Make Git Friendly** is the lighter choice: the documents stay in git, and
`git diff` on your own computer reads them as text.

## Checked on every push

**Projects, Edit, Add GitHub Check** writes `.github/workflows/inventcraft.yml`.
Each push and pull request then rebuilds every part and assembly, checks the
solids, the requirements and the constraints, compares each part's size and
mass with its page, and keeps the STEP files. A finding is marked on the file
it is about.

The same without a window, on any computer:

    InventCraft --check <folder>                 fails on any finding
    InventCraft --check <folder> --warn          free sketches and several
                                                 bodies only warn
    InventCraft --check <folder> --step <out>    and write STEP files
    InventCraft --git-sync <folder>              files and text made to agree
