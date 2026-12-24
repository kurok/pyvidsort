# About this folder

These are the how-to pages for people new to pyvidsort. Start with [Home](Home.md).

The folder is flat and uses GitHub wiki names, so it can become the wiki of this repository. No single link form works in both places. Here, links need the `.md` ending. In a wiki, a link with `.md` opens the raw text of the page, and links to the guides lead nowhere. So convert the links in the wiki copy only.

1. Enable the wiki in the repository settings and save a first page in the browser. GitHub creates the wiki repository only then.
2. From the root of this repository, get the wiki. The first time, clone it:

   ```sh
   git clone https://github.com/kurok/pyvidsort.wiki.git ../pyvidsort.wiki
   ```

   Later, update the folder that you have:

   ```sh
   git -C ../pyvidsort.wiki pull
   ```

3. Copy the pages. Leave out this file, because it would become a wiki page.

   ```sh
   cp docs/wiki/*.md ../pyvidsort.wiki/
   rm ../pyvidsort.wiki/README.md
   ```

4. Convert the links. The first rule points links to the guides at the repository. The second removes `.md` from links between pages.

   ```sh
   perl -pi -e 's{\]\(\.\./}{](https://github.com/kurok/pyvidsort/blob/main/docs/}g; s{\]\(([\w-]+)\.md}{]($1}g' ../pyvidsort.wiki/*.md
   ```

5. Check the result, then commit and push it from `../pyvidsort.wiki`.

Edit the pages here, not in the wiki, and repeat steps 2 to 5 after a change.
