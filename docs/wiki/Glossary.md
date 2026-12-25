# Glossary

Short explanations of the words on these pages. The [glossary in the guide](../guide/glossary.md) has more words and links to the details.

| Word | Meaning |
| --- | --- |
| APFS, exFAT, FAT32 | Formats of a drive. On macOS, the tool can clean up APFS drives. On exFAT and FAT32 it can only look. |
| Backup | A copy on a **different** drive that you can open without this tool. |
| Batch ID | The code after `Saved batch`. You need it to undo a change. |
| Catalog | The private list of your clips, tags and decisions on your computer. You can search it when the drive is away. |
| Clip ID | The long code at the start of each line of `pyvidsort find`. It stands for one exact version of a clip. A changed or restored file gets a new one. |
| Collection | A saved search with a name. It always shows the clips that match now. |
| Decision | Your note on a whole clip: Keep, Protected, Later, Reject or undecided. It does not change the file. |
| Exact copy | A file with the same content as another file, checked byte by byte. The name can differ. |
| Excluded | Never counted or suggested as a copy to remove, because the clip is protected, on hold or unreadable. The report gives the reason. |
| FFmpeg | A free program that reads video files. The tool uses it for durations, pictures and sound. |
| Fingerprint | A short code that the tool calculates from a picture. Similar pictures have similar codes. |
| Handles | Extra seconds before and after a passage. |
| Hold | A Keep, Protected or Later decision, a favorite, a project hold or a saved passage. It blocks cleanup of the clip. |
| Light scan | `scan --profile light`. It reads names, sizes, durations and formats. |
| Local model | A program that recognizes pictures and runs on your own computer. |
| LRF | The small preview video that some DJI cameras save next to a clip. |
| Offline | The drive is not connected. Its clips can still be searched. |
| Operation ID | The code of one cleanup step for one file. You need it to restore or purge the file. |
| Passage, saved range, select | A part of a clip with a start and an end time. A saved range is a passage that you saved. The terminal calls it a select. |
| Plan | A file with the exact list of what a cleanup would move. Making a plan moves nothing. Each plan works once. |
| Preview | A run that shows what would happen and changes nothing. |
| Protected recording | A clip that the scan keeps out of cleanup, for example because it is in a camera folder such as `DCIM`. |
| Purge | Deletes files from quarantine for good. You cannot undo it. |
| Quarantine | A hidden folder, `.pyvidsort-quarantine`, on the same drive. Files wait there until you restore or purge them. It frees no space and is not a backup. |
| Reference frame, saved frame | A small picture of a clip that you save, so that you can see it while the drive is away. |
| Restore | Moves files from quarantine back to their old place. |
| Revision | The code of one exact plan. With it, you can restore everything that the plan moved. |
| Scan | Makes the list of clips in a folder. It only reads. |
| Sidecar file | A small file that belongs to a clip and has the same name, such as `clip.srt`. Sony's `C0001M01.XML` belongs to `C0001.MP4`. |
| Similar clip | A clip that looks like another one in a few pictures. It can be a different recording. |
| Survivor | The file that must stay on the drive when another file goes. |
| Take | One recording of a scene. |
| Verified archive | A checked copy of clips that you decided to keep, on another drive. |
| Volume name | The name that you give to a scanned drive or folder with `--volume`, for example `SHOOT`. |
| Work directory | The folder with the catalog, your decisions and the recovery records. Normally `~/.pyvidsort`. |
| XMP | A small text file with keywords that some programs read. |
