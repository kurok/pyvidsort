# Glossary

Words that you meet in the guides, in the terminal and in the browser. Many of them link
to the page that uses it most.

- [Files and drives](#files-and-drives)
- [Comparing clips](#comparing-clips)
- [Reviewing and deciding](#reviewing-and-deciding)
- [Cleaning up](#cleaning-up)
- [Finding and sharing](#finding-and-sharing)
- [Video and technical words](#video-and-technical-words)

## Files and drives

| Word | Meaning |
| --- | --- |
| Volume | The name that you give to one scanned folder or drive, for example `--volume SHOOT`. All later commands use it. It stands for a folder, so two volumes can be on the same drive. |
| Scan root | The folder that you scan for a volume, for example `/Volumes/SHOOT`. |
| Scan | Makes the list of clips in a folder. It only reads. See [scanning](scanning.md). |
| Profile | How much a scan reads per clip. `inventory` reads names, sizes and times. `light` also reads duration and format. `deep` looks further into the file. See [choose a profile](scanning.md#choose-a-profile). |
| Catalog | The private list of your clips on your computer. You can search it when the drive is away. |
| Work directory | The folder with the catalog, your decisions, recovery records and saved pictures. Normally `~/.pyvidsort`. Also called work folder. See [where your data lives](scanning.md#where-your-data-lives). |
| Workspace | The browser page for one volume where you scan, browse, compare and preview cleanup. Start it with `pyvidsort web --workspace`. See [drive workspace](library.md#drive-workspace). |
| Offline | The drive of a volume is not connected. You can still search its clips. |
| Incomplete | The last scan of a volume stopped early or could not read a folder. Comparisons wait for a complete scan. |
| Protected recording | A clip that pyvidsort never counts as space to save, for example because it belongs to a camera card folder. See [why a recording is protected](scanning.md#why-a-recording-is-protected). |
| Sidecar file, companion | A small file that belongs to a clip and has the same name, such as `clip.srt` or `clip.xmp`. Sony files such as `C0001M01.XML` and `C0001I01.PPN` belong to `C0001.MP4`. See [Sony metadata files](scanning.md#sony-metadata-files). |
| LRF | The small preview video that some DJI cameras save beside a recording. Its quality is lower than the original. |
| Original, master | The recording from the camera, not its preview and not an export. |

## Comparing clips

| Word | Meaning |
| --- | --- |
| Exact copy | A file with the same content as another file, checked byte by byte. The name can differ. See [duplicates](duplicates.md#find-exact-copies). |
| Similar clip, candidate | A clip that looks like another one in a few sampled pictures. It is a hint and not proof. |
| Take | One recording of a scene. Two takes can look alike and still have different action. |
| Version | The same shot in another form, such as a smaller export or an edit. |
| Fingerprint | A short code that pyvidsort calculates from a picture. Similar pictures have similar codes. |
| Agreement | How much the fingerprints of two clips match, in percent. It is not the chance that the clips are the same. |
| Keeper | The copy that a report suggests to keep. Without your preference it is the first name in the alphabet. |
| Reference and review side, A and B | In a comparison, A is the reference and B is the clip that you decide about. |
| Aligned | Compared at the same moments, although the two files are encoded in different ways. |

## Reviewing and deciding

| Word | Meaning |
| --- | --- |
| Segment, passage | A part of a clip with a start and an end time. |
| Hold (low change) | A long passage where the picture hardly changes. See [repeated footage and long holds](finding-moments.md#find-repeated-footage-and-long-holds). |
| Queue | The list of clips or passages in the order in which you check them. |
| Score | A number that sets the order of a review. A quality score is out of 100, and low means that there is more to check. A ranking score works the other way: high means check first. |
| Flag | A possible problem in a clip, such as blur or a dark picture. |
| Mark | Your note on a passage: Keep, Trim or Delete. It does not change the file. See [mark a passage](browser-review.md#mark-a-passage). |
| Decision, whole-clip choice | Your note on a complete clip: Keep, Protected, Later, Reject or undecided. It does not change the file. |
| Hold (on a clip) | A Keep, Protected or Later decision, a favorite, a project hold or a saved range. It belongs to the path of the file. It blocks cleanup and leaves the clip out of duplicate reports. See [what blocks cleanup](library.md#what-blocks-cleanup). |
| Potential bytes | An estimate of the space that you could save. It frees nothing. |

## Cleaning up

Cleanup is experimental. Read [clean up a drive](cleanup.md) before you use it, and keep a
separate backup.

| Word | Meaning |
| --- | --- |
| Plan | A saved list of what cleanup would do. Making a plan moves nothing. |
| Revision | The code of one exact plan or decision. If something changes, the code changes too. |
| Quarantine | A hidden folder on the same drive, `.pyvidsort-quarantine`. Cleanup moves originals there. It frees no space and is not a backup. |
| Restore, Undo cleanup | Moves an original from quarantine back to its old place. |
| Purge | Deletes files from quarantine for good. You cannot undo it. |
| Survivor | The file that must stay on the drive when another file goes. |
| Operation | One cleanup step for one recording. It has its own ID, which you use to restore or purge. |
| Journal | The record of all cleanup steps in the work directory. pyvidsort needs it to restore files. |
| Trim, edit | A new, shorter file that cleanup makes from an original. It can lack audio tracks, metadata and the original quality. |
| Verified archive | A checked copy of clips that you decided to keep, in another place. See [verified keeper archives](batch-and-exchange.md#verified-keeper-archives). |

## Finding and sharing

| Word | Meaning |
| --- | --- |
| Library | The view where you search, rate and tag clips. See [library](library.md). |
| Clip ID | A code for one exact version of a clip in the catalog. `pyvidsort find` prints it. A changed file gets a new ID. |
| Tag, keyword | A word that you attach to a clip to find it later. |
| Select, saved range | A start and end time that you save as worth using. |
| Collection | A saved search. It always shows the clips that match now. |
| Reference frame | A small picture of a clip that you save so that you can see it while the drive is away. See [save a private reference frame](library.md#save-a-private-reference-frame). |
| Suggestion | A keyword that a local model proposes. It becomes a tag only if you accept it. See [local tags](local-tags.md). |
| Gemma | A family of models that can describe pictures. pyvidsort can use a copy that is installed on your computer. |
| Batch | A list of analysis jobs that run one after another and can continue after a stop. See [batch and exchange](batch-and-exchange.md). |
| Redacted report | Output with counts and totals only, from `--redact`. It has no file names. |

## Video and technical words

| Word | Meaning |
| --- | --- |
| Terminal | The app where you type commands. |
| FFmpeg, ffprobe | Free programs that read and convert video. pyvidsort uses them to look into your clips. |
| `fd` protocol | A way to give FFmpeg a file that is already open. pyvidsort needs it to be sure that FFmpeg reads the file it checked. See [FFmpeg with the fd protocol](getting-started.md#ffmpeg-with-the-fd-protocol). |
| Probe | A short look into a file with ffprobe to read duration, size and format. |
| Extra | An optional part of the installation, `quality` or `audio`. See [choose a smaller installation](getting-started.md#choose-a-smaller-installation). |
| Codec | The method that stores picture or sound, such as H.264 or AAC. |
| Container | The file format around picture and sound, such as MP4 or MKV. |
| Keyframe | A complete picture in a video. The pictures between keyframes store only changes. |
| Remux | Write the same picture and sound into a new file without converting them. |
| Hard link | A second name for the same file on a drive. Deleting one name frees no space. |
| Budget | A limit that you set for a job, such as `--max-seconds`. See [resource limits](scanning.md#resource-limits-and-recovery). |
| JSON | A text format for programs. Many commands print it with `--json`. These reports contain private paths. |
| Decision record, ADR | A page for developers that explains why pyvidsort works in a certain way. See the [index of decision records](../decisions/README.md). |
