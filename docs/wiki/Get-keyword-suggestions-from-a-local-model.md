# Get keyword suggestions from a local model

**Your situation.** You have many clips without keywords. A program that recognizes pictures already runs on your computer, and you want it to propose words such as "boat" or "coast". You decide which words are saved.

**This is optional and experimental.** pyvidsort works without a model, and tagging by hand is the recommended way for most computers. Nobody has shown yet that suggestions save time. The model can propose wrong words.

> The model run in step 3 was not carried out for this page. Its description comes from the code. The preview and steps 4 to 6 were run with generated clips and invented suggestions.

## What you need

- A Gemma model that is **already installed** and can read pictures: either in Ollama, or Gemma 4 for MLX on a Mac with Apple silicon. The tool never downloads a model. Ollama was tested only with simulated replies, never with a real model. The guide helps you to [choose a model program](../guide/local-tags.md#choose-a-model-program).
- FFmpeg.
- A connected drive that you scanned with `--profile light`. Clips in camera folders such as `DCIM`, raw formats and clips with sidecar files are [left out](../guide/local-tags.md#check-eligibility).

The model runs on your computer. The tool does not send pictures to an online service.

## 1. Mark the clips

The model only sees clips with the decision Keep. Such clips never count as copies to remove, and with one other copy nothing is left to count. So do [Free space on a USB drive](Free-space-on-a-USB-drive.md) first if you also want to remove copies. Watch the clips, then mark them:

```sh
pyvidsort find --volume SHOOT --search Camera
pyvidsort decide CLIP_ID --keep
```

## 2. Preview

```sh
pyvidsort suggest-tags --volume SHOOT --model gemma3:4b --limit 5 --frames 2 --preview
```

`gemma3:4b` is the name of the model in Ollama. Replace it with the name of yours. For Gemma 4 with MLX, use `--model gemma4-fast --max-mib 8192`. Read these lines of the answer:

```text
"selected": 3,
"analyzed": 0,
"skipped": "Ollama is unavailable, because the command ollama was not found. No download attempted. Install Ollama from https://ollama.com/download. Then install a model with: ollama pull MODEL",
```

`selected` is the number of clips. **If there is a `skipped` line, the model will not run, and the line says why.** The command also prints the reason as a message. It ends with status 1 if the model cannot run, and with status 0 if no clip fits. If the model is ready, the answer has `"fits": true` instead.

## 3. Ask for suggestions

Start with a few clips, because the model uses much memory. Close other large programs first.

```sh
pyvidsort suggest-tags --volume SHOOT --model gemma3:4b --limit 5 --frames 2 --apply
```

The run stops after 120 seconds unless you change `--max-seconds`. `"proposed": 5` means that five words wait for your answer. Your own keywords have not changed.

## 4. Check the suggestions

The easiest way is the library page, because you see the picture next to the word:

```sh
pyvidsort web --volume SHOOT --library
```

Open the whole private link in [Chrome or Chromium](../guide/getting-started.md#which-browser-to-use) on the same computer. Choose **Pending suggestions**. Select a clip. Under **Suggested keywords**, look at the moments that the model saw. Then choose **Accept**, **Rename** or **Dismiss** for each word. Press Ctrl-C in the terminal to stop the page.

In the terminal, list the suggestions first:

```sh
pyvidsort suggestions list --volume SHOOT
```

```text
"id": "cc6073065ea50620e7a275f3",
"label": "boat",
"category": "subjects",
…
"path": "Camera/clip.mp4"
```

Then answer with the `id` of the suggestion:

```sh
pyvidsort suggestions accept SUGGESTION_ID --apply
pyvidsort suggestions rename SUGGESTION_ID --as "sailing boat" --apply
pyvidsort suggestions dismiss SUGGESTION_ID --apply
```

Only accepted and renamed words become keywords.

## 5. See where a keyword came from

```sh
pyvidsort find --volume SHOOT --choice keep --origins
```

```text
'boat' · confirmed suggestion · revision 2
```

## 6. Undo

Each answer has a batch ID. Take it back with:

```sh
pyvidsort suggestions undo BATCH_ID --preview
pyvidsort suggestions undo BATCH_ID --apply
```

To see what a removal of all waiting suggestions would do, use `pyvidsort suggestions clear --volume SHOOT --preview`. No video file changes on this page.

## If it looks different

- **`"selected": 0`**: no clip fits, for example because no connected clip is marked Keep under this name. The message says what to do. Nothing failed, so the exit status is 0.
- **`skipped` mentions memory or the model does not fit**: the default limit is 6144 MiB. The line says how much the model needs. Raise `--max-mib` only if your computer has that much free memory. Close other large programs first.
- **`Incomplete or unsupported local MLX Gemma 4 vision bundle.`**: the model folder for MLX is missing or not complete. See [Gemma 4 with MLX](../guide/local-tags.md#gemma-4-with-mlx).
- **`"proposed": 0`**: the model had no usable word for these pictures. Add keywords by hand.

## What the tool does not do

It does not listen to sound, recognize people by name or read what is said. It looks at one to three still pictures per clip and chooses from a fixed list of English words. More about [privacy](../guide/local-tags.md#privacy) is in the guide. It never saves a word without your answer, and it never uses a suggestion to decide what can be deleted.
