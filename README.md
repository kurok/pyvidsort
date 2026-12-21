# pyvidsort

Organize videos from one folder by local modification date or file extension.
Requires Python 3.9+ and uses only the standard library.

Preview copies into year/month folders such as `2026/12/clip.MOV`:

```sh
python3 pyvidsort.py ~/Downloads ~/Movies/Sorted
```

Add `--apply` to copy the files. To group by format instead, use `--by format`:

```sh
python3 pyvidsort.py ~/Downloads ~/Movies/Sorted --apply
python3 pyvidsort.py ~/Downloads ~/Movies/ByFormat --by format --apply
```

The scan skips subfolders and symbolic links. It recognizes common video extensions
without inspecting file contents. Originals stay in place and existing destination
files are skipped. Date sorting uses the filesystem timestamp, which can differ
from the recording date.

Run the tests with `python3 -m unittest`.
